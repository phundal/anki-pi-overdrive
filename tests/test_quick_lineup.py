"""Sensor-level checks for saved maps, quick staging and the handoff to racing."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

from overdrive import protocol as w
from overdrive.console import Console
from overdrive.discovery import Vehicle
from overdrive.drive import Drive
from overdrive.replay import reconstruct
from overdrive.saved_track import TrackStore, encode
from overdrive.track import Circuit, Navigator, QuickLineup, Section, wheel_kind
from tests import confirm_map
from tests.test_mapping import SIX, EIGHT, make_map, sequence, run
from tests.test_race import code, boundary


class LocatorTests(unittest.TestCase):
    def test_guardian_four_cm_difference_only_on_a_verified_matching_curve(self):
        wheels = (37, 41)
        corner = Section(17, "L")
        self.assertEqual(wheel_kind(wheels, expected=corner, optical=(17, False)), "L")
        for expected, optical in ((None, (17, False)), (corner, None), (corner, (17, True)),
                                  (corner, (18, False)), (Section(17, "R"), (17, False)),
                                  (Section(40, "S"), (40, False))):
            with self.assertRaises(ValueError):
                wheel_kind(wheels, expected=expected, optical=optical)
        packet = w.packet(0x29, bytes(14) + bytes(wheels))
        packets = [(0, code(33)), (.3, boundary(33)), (.6, code(17)), (.9, packet)]
        self.assertFalse(run(Navigator(make_map()), packets))
        with self.assertRaises(ValueError):
            run(Navigator(), packets)
        self.assertFalse(run(QuickLineup(make_map()), [(.1, boundary(33))] + packets[2:]))

    def test_every_starting_section_on_an_oval_with_repeated_ids(self):
        for route in (SIX, EIGHT):
            for i, piece in enumerate(route):
                with self.subTest(route=route, start=i):
                    nav = QuickLineup(make_map(route))
                    data = [(0, code(33))] if piece == 33 else sequence(route[i:])
                    hits = run(nav, data)
                    self.assertEqual(len(hits), 1)
                    self.assertTrue(nav.park)
                    self.assertEqual(hits[0].evidence, "already at line" if not i else "grid stop")

    def test_ambiguous_tile_has_no_marker_until_the_route_is_known(self):
        nav = QuickLineup(make_map())
        t = w.Telemetry()
        t.feed(code(18), 1)
        nav.position(t)
        self.assertEqual(nav.candidates, {2, 4})
        self.assertIsNone(nav.marker(t, 1))
        self.assertEqual(nav.speed, 180)
        t.feed(boundary(18), 1.2)
        nav.transition(t)
        t.feed(code(20), 1.5)
        nav.position(t)
        self.assertEqual(nav.index, 5)
        self.assertEqual(nav.speed, 500)
        t.feed(boundary(20), 1.8)
        nav.transition(t)
        self.assertEqual(nav.speed, 180)
        self.assertEqual(nav.expected.piece, 34)

    def test_partial_approach_requires_optics_and_a_straight_exit(self):
        short = w.packet(0x29, bytes(14) + bytes((11, 9)))
        self.assertEqual(len(run(QuickLineup(make_map()), [(0, code(34)), (.5, short)])), 1)
        self.assertFalse(run(QuickLineup(make_map()), [(.5, short)]))
        for data in ([(0,code(34)), (.2,boundary(18))],
                     [(0,code(34)), (2.1,boundary(34))],
                     [(0,code(34, flags=0x20))],
                     [(0,code(34, flags=0x40))],
                     [(0,code(20)), (.3,boundary(20)), (.6,code(33))],
                     [(0,code(20)), (.3,boundary(20)), (.6,boundary(34))],
                     [(0,code(18)), (.3,code(20))]):
            with self.subTest(data=data), self.assertRaises(ValueError):
                run(QuickLineup(make_map()), data)


class LineupTests(unittest.TestCase):
    def setUp(self):
        self.c = Console(race=True, laps=1, quick=True)
        self.r = self.c.race
        confirm_map(self.c)
        self.p = self.add(8)

    def add(self, model):
        p = self.c.attach("Pad")
        d = Drive(Vehicle(f"test{model}", model, None), self.c.stop_all)
        p.drive = d
        d.ready = True
        d.on_position = lambda t: self.r.position(p, t)
        d.on_transition = lambda t: self.r.transition(p, t)
        p.sample(0, 0, monotonic())
        return p

    def confirm(self, p):
        p.sample(0, 0, monotonic())
        self.c.command(p, "confirm")

    def send(self, p, pieces, lane):
        for piece in pieces:
            nav = self.r.entries[p.number].course
            if nav.last_exit is not None:
                nav.last_exit -= .6
            p.drive._notification(None, code(piece, lane)+boundary(piece))

    def test_four_vehicles_stop_individually_then_start_at_zero_and_score(self):
        others = [self.add(model) for model in (16, 14, 15)]
        for p in others:
            self.confirm(p)
        self.assertFalse(any(p.drive.armed for p in self.r.drivers))
        self.confirm(self.p)
        self.assertEqual(self.r.phase, "Quick lineup")
        self.assertTrue(all(q.drive.automatic for q in self.r.drivers))
        self.assertTrue(all(e.course.circuit is self.r.track for e in self.r.entries.values()))
        self.assertEqual(self.p.drive.target, 0)
        self.p.drive._notification(None, code(33, 0, 0))
        self.assertFalse(self.p.drive.armed)
        self.r.since -= .3
        self.c.poll()
        self.assertTrue(all(p.drive.target == 180 for p in others))
        for i, p in enumerate(others, 1):
            self.assertEqual(self.r.phase, "Quick lineup")
            self.send(p, SIX[-i:], i)
            self.assertTrue(self.r.entries[p.number].arrived)
            self.assertEqual(p.drive.target, 0)
        self.assertEqual(self.r.phase, "Lineup")
        self.assertFalse(any(p.drive.armed for p in self.r.drivers))
        self.r.since -= 1
        for i, p in enumerate(self.r.drivers):
            p.drive.need_stop = False
            p.drive.telemetry.last_motion -= 1
            p.drive._notification(None, code(33, i, 0))
        for p in self.r.drivers:
            self.confirm(p)
            self.c.poll()
        self.assertEqual(self.r.phase, "Countdown")
        self.r.since -= 3.2
        for p in self.r.drivers:
            p.drive.telemetry.last_motion -= 4
        self.c.poll()
        self.assertEqual(self.r.phase, "Racing")
        self.assertTrue(all(type(e.course) is Navigator and not e.laps for e in self.r.entries.values()))
        self.send(self.p, (33,), 0)
        self.assertEqual(self.r.entries[1].laps, 0)
        self.send(self.p, SIX[1:], 0)
        self.p.drive._notification(None, code(33, 0))
        self.assertEqual(self.r.winner, 1)
        self.confirm(self.p)
        self.assertEqual(self.r.track, make_map())
        self.assertEqual(self.r.phase, "Lobby")
        self.assertFalse(self.r.entries)

    def test_missing_approach_stops_all_and_requires_new_ready_before_formation(self):
        p2 = self.add(16)
        p3 = self.add(14)
        self.confirm(self.p)
        self.c.command(self.p, "lineup")
        self.assertTrue(self.r.quick)
        self.confirm(p2)
        self.confirm(p3)
        self.send(self.p, (20,), 1)
        self.p.drive._notification(None, code(33, 1))
        self.assertFalse(self.r.quick)
        self.assertEqual(self.r.phase, "Lobby")
        self.assertIn("Formation Lap", self.c.message)
        self.assertFalse(self.r.entries)
        self.assertFalse(any(p.drive.armed for p in self.r.drivers))
        self.assertEqual(self.r.track, make_map())
        for p in self.r.drivers:
            p.drive.need_stop = False
            self.confirm(p)
        self.assertEqual(self.r.phase, "Formation")
        self.send(self.p, SIX, 1)
        self.send(p2, SIX, 2)
        self.send(p3, SIX, 3)
        self.assertEqual(self.r.phase, "Lineup")

    def test_explicit_rescan_replaces_only_after_valid_route_and_stop(self):
        with TemporaryDirectory() as root:
            self.c.store = TrackStore(root, False)
            self.c.store.save(self.r.track)
            self.c.command(self.p, "map")
            self.confirm(self.p)
            self.send(self.p, (33, 17, 40), 1)
            self.p.drive._notification(None, code(34, 1) + boundary(34))
            self.assertEqual(self.r.phase, "Lobby")
            self.assertTrue(self.c.warning)
            self.assertEqual(self.r.track, make_map())
            self.p.drive.need_stop = False
            self.c.poll()
            self.assertEqual(self.c.store.load(), make_map())
            self.c.command(self.p, "map")
            self.confirm(self.p)
            self.send(self.p, EIGHT, 1)
            self.assertEqual(self.r.track, make_map(EIGHT))
            self.c.poll()
            self.assertEqual(self.c.store.load(), make_map())
            self.p.drive.need_stop = False
            self.c.poll()
            self.assertEqual(self.c.store.load(), make_map())
            self.c.accept_track()
            self.c.poll()
            self.assertEqual(self.c.store.load(), make_map(EIGHT))

    def test_guard_against_lane_conflict_drift_braking_and_stale_readings(self):
        for fault in ("shared", "drift", "brake", "stale", "stalled", "unplug"):
            with self.subTest(fault=fault):
                self.setUp()
                p2 = self.add(16)
                p3 = self.add(14)
                self.confirm(self.p)
                self.confirm(p2)
                self.confirm(p3)
                self.p.drive._notification(None, code(40, 1))
                self.assertEqual(self.p.drive.target, 500)
                if fault == "shared":
                    p2.drive._notification(None, code(34, 1))
                elif fault == "drift":
                    self.p.drive._notification(None, code(40, 2))
                elif fault == "brake":
                    self.p.sample(0, 1, monotonic())
                elif fault == "stale":
                    self.r.entries[1].last_fix -= 3
                elif fault == "stalled":
                    self.r.entries[1].course.last_exit = monotonic() - 7
                else:
                    self.c.detach(p2)
                self.c.poll()
                self.assertEqual(self.r.phase, "Lobby")
                self.assertFalse(any(p.drive.armed or p.drive.target for p in self.c.players if p.drive))
                self.assertFalse(self.r.entries)


class SavedTrackTests(unittest.TestCase):
    def test_real_demo_separation_direction_roundtrip_and_tampered_file(self):
        with TemporaryDirectory() as directory:
            store = TrackStore(directory, False)
            demo = TrackStore(directory, True)
            circuit = Circuit(tuple(Section(s.piece, s.kind, True) for s in make_map().sections))
            store.save(circuit)
            self.assertEqual(store.load(), circuit)
            self.assertIsNone(demo.load())
            demo.save(make_map(EIGHT))
            self.assertEqual(demo.load(), make_map(EIGHT))
            self.assertEqual(store.load(), circuit)
            with patch.object(Path, "replace", side_effect=OSError("full")), self.assertRaises(OSError):
                store.save(make_map())
            self.assertEqual(store.load(), circuit)
            for data in ("bad", demo.path.read_text(), encode(circuit, "hardware").replace('"L"', '"R"', 1)):
                store.path.write_text(data)
                c = Console(race=True, quick=True, storage=directory)
                self.assertIsNone(c.race.track)
                self.assertTrue(c.warning)

    def test_new_console_reload_and_replay_do_not_depend_on_current_disk_map(self):
        with TemporaryDirectory() as root:
            store = TrackStore(root, False)
            c = Console(race=True, quick=True, storage=root)
            self.assertIsNone(c.race.track)
            c.learned(make_map(), "scout")
            c.accept_track()
            c.poll()
            rows = [(0, "", "mode", "hardware")]
            new = Console(race=True, quick=True, storage=root, trace=lambda *r: rows.append((.01,*r)))
            self.assertEqual(new.race.track, make_map())
            self.assertEqual(Console(calibrate=True, storage=root).race.track, make_map())
            self.assertIsNone(Console(True, race=True, storage=root).race.track)
            new.stop_all()
            new.race.reset()
            self.assertEqual(new.race.track, make_map())
            new.learned(make_map(EIGHT), "scout")
            new.accept_track()
            new.poll()
            self.assertEqual(store.load(), make_map(EIGHT))
            rows.extend([(.1,"car","claim","P1 Test"), (.2,"","phase","Quick lineup"),
                         (.3,"car","armed","yes")])
            rows.extend((at,"car","rx",pkt.hex()) for at,pkt in sequence(SIX[-3:], start=1))
            rows.append((4,"car","armed","no"))
            path = Path(root) / "race.csv"
            with path.open("w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["seconds", "tag", "event", "value"])
                writer.writerows(rows)
            saved = reconstruct(path)["car"]
            self.assertEqual(saved.track, make_map())
            self.assertEqual(saved.grid_stops, 1)
            self.assertFalse(saved.passes)
            self.assertFalse(saved.reviews)
