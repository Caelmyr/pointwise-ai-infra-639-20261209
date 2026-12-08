"""Release-wave planning and the independent return-to-old controller."""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Decision:
    wave: object
    nominal_ticks: int


class AbortPlanner:
    def __init__(self, topology, safe):
        self.topology = topology
        self.safe = safe
        self.memo = {}

    def itinerary(self, active, allotment):
        key = active, allotment
        if key not in self.memo:
            self.memo[key] = self._itinerary(active, allotment)
        return self.memo[key]

    def _itinerary(self, active, allotment):
        if not self.safe(active):
            return None
        if not active:
            return ()
        hosts = tuple(self.topology.restore(active))
        if len(hosts) > allotment:
            return None
        for host, patch in hosts:
            suffix = self.itinerary(active ^ patch, allotment - 1)
            if suffix is not None:
                return ((host, patch),) + suffix
        return None


class RolloutPlanner:
    def __init__(self, topology, parity, abort_limit, prefer_confirm=False):
        self.topology = topology
        self.parity = parity
        self.abort_limit = abort_limit
        self.abort = AbortPlanner(topology, parity.safe)
        self.prefer_confirm = prefer_confirm
        self.memo = {}
        self.throughput = max(3, max((host.bit_count() + 1) // 2 for _, host in topology.hosts))

    def choose(self, active, credit, ticks):
        key = active, credit, ticks
        if key not in self.memo:
            self.memo[key] = self._choose(active, credit, ticks)
        return self.memo[key]

    def _choose(self, active, credit, ticks):
        full = self.topology.full
        if active == full:
            return Decision(None, 0)
        missing = (full ^ active).bit_count()
        lower = (missing + self.throughput - 1) // self.throughput
        if lower > ticks:
            return None
        # In the nominal schedule a scatter is acknowledged as a single wave.
        best = None
        for wave in self.topology.forward(active):
            if wave.ticks > ticks:
                continue
            after = active | wave.mask
            if self.abort.itinerary(after, self.abort_limit) is None:
                continue
            suffix = self.choose(after, credit, ticks - wave.ticks)
            if suffix is None:
                continue
            total = wave.ticks + suffix.nominal_ticks
            if best is None or total < best.nominal_ticks:
                best = Decision(wave, total)
            if best.nominal_ticks == lower:
                break
        return best
