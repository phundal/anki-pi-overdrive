"""Read-only lap detection for data collection, shared by live view and replay."""
from __future__ import annotations

from . import protocol as wire
from .track import Navigator


class Collection:
    """Observe one run without any connection to a drive or a performance profile."""

    def __init__(self, track, samples=()):
        self.track = track
        self.samples = samples
        self.nav = self._navigator()
        self.waiting = False
        self.fixes = self.exits = self.flags = self.crossings = 0

    def _navigator(self):
        return Navigator(self.track, staged=True, high_speed=True, progressive=True,
                         curve_samples=self.samples, assist=True)

    def observe(self, t, boundary):
        """Return diagnostic events only. After a rejection, relock at the next optical 33."""
        if boundary:
            self.exits += 1
        else:
            self.fixes += 1
        if not self.track:  # Partial recordings can still export the raw readings.
            return None
        stripe = not boundary and t.piece == wire.LINE and t.lane is not None and t.flags is not None
        if self.waiting:
            if not stripe:
                return None
            self.waiting = False
        previous = self.nav.assist
        try:
            crossing = self.nav.transition(t) if boundary else self.nav.position(t)
        except ValueError as exc:
            self.flags += 1
            self.nav = self._navigator()
            self.waiting = True
            # A late stripe can still anchor the next loop. Never count it.
            if stripe and not t.flags & 0x20 and bool(t.flags & 0x40) == self.track.sections[0].reverse:
                self.nav.position(t)
                self.waiting = False
            return "would_stop", str(exc)
        if self.nav.assist and not previous:
            self.flags += 1
            return "would_assist", f"slot {self.nav.assist.slot}"
        if crossing:
            self.crossings += 1
            return "candidate", crossing.evidence
        return None
