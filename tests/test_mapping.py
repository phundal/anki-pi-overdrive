"""Sensor sequence tests. Synthetic frames use the observed 11866 layout."""
import csv
import tempfile
import unittest
from pathlib import Path
from time import monotonic

from overdrive import protocol as w
from overdrive.console import Console
from overdrive.discovery import Vehicle
from overdrive.drive import Drive
from overdrive.track import Navigator, Circuit, Section, wheel_kind
from overdrive.replay import Replay, reconstruct
from tests.test_race import code, boundary

SIX = (33,17,18,40,18,20,34)
EIGHT = (33,36,17,18,40,40,18,20,34)


def make_map(route=SIX):
    def kind(p):
        return {33:"F",34:"A"}.get(p, "L" if p in w.CURVES else "S")
    return Circuit(tuple(Section(p,kind(p)) for p in route))


def sequence(route, missing=(), start=0.0):
    for i, piece in enumerate(route):
        if i not in missing:
            yield start+i+.15, code(piece)
        yield start+i+.6, boundary(piece)


def run(nav, packets):
    t = w.Telemetry()
    results = []
    for at, packet in packets:
        t.feed(packet, at)
        result = nav.position(t) if packet[1] == 0x27 else nav.transition(t)
        if result:
            results.append(result)
    return results


class MappingTests(unittest.TestCase):
    def test_wheel_windows_and_direction(self):
        for wheels, kind in [((22,23),"F"),((34,35),"A"),((55,56),"S"),
                             ((39,46),"L"),((50,58),"L"),((48,40),"R")]:
            self.assertEqual(wheel_kind(wheels), kind)
        for bad in (None,(0,0),(45,45),(28,28),(0,70)):
            with self.assertRaises(ValueError):
                wheel_kind(bad)

    def test_scan_six_eight_and_duplicate_ids(self):
        for route in (SIX,EIGHT):
            nav = Navigator()
            events = list(sequence(route)) + [(len(route)+.1,code(33))]
            self.assertEqual(len(run(nav,events)),1)
            self.assertEqual(nav.circuit, make_map(route))
            self.assertEqual(len(nav.circuit.tiles), len(route)-1)
            for i in range(len(route)):
                a=nav.circuit.location(i,1)
                b=nav.circuit.location((i+1)%len(route),0)
                for axis in range(2):
                    self.assertAlmostEqual(a[axis], b[axis])

    def test_mirrored_oval_and_nonclosing_loop(self):
        course = make_map()
        right = Circuit(tuple(Section(s.piece,"R" if s.kind=="L" else s.kind) for s in course.sections))
        self.assertGreater(right.path[3][1],0)
        with self.assertRaises(ValueError):
            make_map((33,17,18,40,40,18,20,34))
        with self.assertRaises(ValueError):
            make_map((33,17,18,40,18,34))

    def test_scan_needs_the_whole_route(self):
        nav=Navigator()
        with self.assertRaises(ValueError):
            run(nav, sequence(SIX, missing={2}))
        self.assertIsNone(nav.circuit)
        self.assertFalse(run(Navigator(),sequence(SIX)))
        with self.assertRaises(ValueError):
            run(Navigator(), [(0,code(33)),(.1,boundary(33)),(.3,code(17)),(.6,boundary(40))])

    def test_single_missed_stripe_with_approach(self):
        nav=Navigator(make_map())
        result=run(nav,list(sequence(SIX, missing={1}))+[(7.6,boundary(33))])
        self.assertEqual([p.evidence for p in result], ["approach + wheels"])
        self.assertEqual(result[0].missed,1)
        self.assertEqual(result[0].at, 6.6)
        self.assertEqual(result[0].confirmed_at, 7.6)

    def test_partial_approach_exit_when_staged(self):
        partial = w.packet(0x29, bytes(14) + bytes((8, 8)))
        for track in (None, make_map()):
            nav = Navigator(track, staged=True, park=True)
            result = run(nav, [(0, partial)] + list(sequence(SIX, start=.3)))
            self.assertEqual([p.evidence for p in result], ["grid stop"])
            self.assertEqual(nav.circuit, make_map())
        with self.assertRaises(ValueError):
            run(Navigator(park=True), [(0,partial),(.5,boundary(33))])

    def test_no_optical_stripe_at_start_but_physical_pair(self):
        nav=Navigator()
        packets=[(.01,code(34)),(.15,boundary(34)),(.6,boundary(33))]
        packets+=list(sequence(SIX[1:],start=1))
        packets.append((7.4,boundary(33)))
        self.assertEqual(len(run(nav,packets)),1)
        self.assertEqual(nav.circuit,make_map())

    def test_two_missed_codes_need_next_correct_tile(self):
        def before_next():
            nav = Navigator(make_map())
            self.assertFalse(run(nav,list(sequence(SIX,missing={6}))+[(7.0,boundary(33))]))
            self.assertIsNotNone(nav.pending)
            return nav
        self.assertEqual(len(run(before_next(),[(7.1,code(17)),(7.2,code(17))])),1)
        with self.assertRaises(ValueError):
            run(before_next(), [(7.1,code(20))])
        with self.assertRaises(ValueError):
            run(before_next(), [(8.5,code(17))])

    def test_missed_boundaries_reversal_and_sparse_readings(self):
        for packets in ([(1,code(33)),(1.5,code(17))],
                        [(1,code(33,flags=0x20))],
                        [(1,code(33,flags=0x40))],
                        list(sequence(SIX,missing={1,2,3,4})),
                        [(1,code(33)),(1.5,boundary(33)),(2,boundary(36))]):
            with self.assertRaises(ValueError):
                run(Navigator(make_map()),packets)

    def test_duplicated_reports_dont_score_twice(self):
        packets=[]
        for time,packet in sequence(SIX):
            packets.extend([(time,packet),(time+.015,packet)])
        packets.extend([(7,code(33)),(7.1,code(33)),(7.2,boundary(33))])
        self.assertEqual(len(run(Navigator(make_map()),packets)),1)

    def test_replay_stops_at_disarm_and_requires_new_anchor(self):
        r=Replay()
        r.receive(0,"armed","yes")
        for time,pkt in sequence(SIX):
            r.receive(time,"rx",pkt.hex())
        r.receive(7,"rx",code(33).hex())
        r.receive(7.5,"rx",boundary(33).hex())
        for time,pkt in sequence(SIX[1:], missing={5}, start=8):
            r.receive(time,"rx",pkt.hex())
        r.receive(14.1,"rx",boundary(33).hex())
        r.receive(14.2,"armed","no")
        r.receive(14.3,"rx",code(17).hex())
        r.receive(14.4,"armed","yes")
        self.assertEqual(len(r.passes),1)
        self.assertEqual(len(r.reviews),1)
        self.assertIsNone(r.run.index)

    def test_saved_scan_is_shared_and_practice_is_excluded(self):
        rows = [(0,"scout","armed","yes"), (0,"","phase","Scanning")]
        rows += [(at,"scout","rx",pkt.hex()) for at,pkt in sequence(SIX)]
        rows += [(7,"scout","armed","no"), (7,"scout","map",make_map().description),
                 (7,"","phase","Lobby"), (8,"","phase","Formation"),
                 (8,"truck","armed","yes")]
        rows += [(at,"truck","rx",pkt.hex()) for at,pkt in sequence(SIX, start=8)]
        rows += [(15,"truck","armed","no"), (16,"","phase","Countdown"),
                 (19,"truck","armed","yes"), (19,"","phase","Racing")]
        rows += [(at,"truck","rx",pkt.hex()) for at,pkt in sequence(SIX, start=19, missing={1})]
        rows += [(26,"truck","rx",boundary(33).hex()), (27,"truck","armed","no")]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "drivers.csv"
            with path.open("w", newline="") as out:
                writer = csv.writer(out)
                writer.writerow(("seconds", "tag", "event", "value"))
                writer.writerows(rows)
            result = reconstruct(path)
        self.assertFalse(result["scout"].passes)
        self.assertEqual(result["truck"].track, make_map())
        self.assertEqual([p.evidence for p in result["truck"].passes], ["approach + wheels"])
        for driver in result.values():
            self.assertEqual(driver.grid_stops, 1)
            self.assertFalse(driver.reviews)

    def test_no_crossings_from_projection(self):
        nav=Navigator(make_map())
        t=w.Telemetry()
        t.feed(code(33),10)
        nav.position(t)
        self.assertFalse(nav.marker(t,10.5)[-1])
        self.assertEqual(nav.marker(t,15),(0,.5,True))
        self.assertFalse(nav.awaiting)
        self.assertEqual(nav.index,0)


class ScanIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.c=Console(race=True)
        self.r=self.c.race
        self.p=self.c.attach("DualShock")
        self.d=Drive(Vehicle("sim",14,None),self.c.stop_all)
        self.p.drive=self.d
        self.d.ready=True
        self.d.on_position=lambda t:self.r.position(self.p,t)
        self.d.on_transition=lambda t:self.r.transition(self.p,t)
        self.p.sample(0,0,monotonic())

    def start(self):
        self.c.command(self.p,"map")
        self.assertFalse(self.d.armed)
        self.c.command(self.p,"confirm")
        self.assertEqual(self.r.phase,"Scanning")
        self.assertTrue(self.d.automatic)

    def test_scan_before_ready_then_park(self):
        self.c.choose(self.p)
        self.assertFalse(self.d.armed)
        self.start()
        for _, packet in sequence(SIX):
            nav=self.r.entries[1].course
            if nav.last_exit:
                nav.last_exit -= .5
            if packet == boundary(34):
                self.assertEqual(self.d.target,180)
            self.d._notification(None,packet)
        self.assertEqual(self.d.target,0)
        self.assertEqual(self.r.phase,"Lobby")
        self.assertFalse(self.d.armed)
        self.assertFalse(self.r.entries)
        self.assertTrue(self.d.need_stop)
        self.assertEqual(self.r.track, make_map())

    def test_failed_rescan_never_overwrites_previous_map(self):
        self.r.track=make_map(EIGHT)
        self.start()
        self.d._notification(None,code(33)+boundary(33)+code(17)+code(40))
        self.assertFalse(self.d.armed)
        self.assertEqual(self.r.track,make_map(EIGHT))
        self.assertTrue(self.c.warning)

    def test_brake_or_timeout_during_scan_stops_the_scout(self):
        self.start()
        self.p.sample(0,1,monotonic())
        self.assertFalse(self.d.armed)
        self.assertFalse(self.r.track)
        self.d.need_stop=False
        self.p.sample(0,0,monotonic())
        self.start()
        self.r.since-=46
        self.c.poll()
        self.assertFalse(self.d.armed)
        self.assertIsNone(self.r.track)
