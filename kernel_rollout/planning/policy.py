"""Release-wave planning and the independent return-to-old controller.

The forward planner is a *robust policy*.  ``choose(active, credit, ticks)``
returns a wave only when the controller can guarantee, for **every**
physically permitted acknowledgment outcome of that wave (full install, or
the single allowed one-slot deferral of a scatter), that the resulting state
still has a robust continuation inside the remaining tick lease and a safe
return to the all-old rack inside the original ``abort`` host allotment.

The search is a memoized budget-directed AND/OR exploration over
``(installed mask, deferral credit, remaining ticks)``; the first wave whose
whole outcome envelope is provably recoverable is the wave the desk emits.
Masks only grow and ticks only shrink, so the search terminates; the wire
limits are at most 14 slots, 20 probes and 8 ticks.
"""
from dataclasses import dataclass

from .topology import Wave


@dataclass(frozen=True, slots=True)
class Decision:
    wave: object
    nominal_ticks: int


class AbortPlanner:
    """Exhaustive safe host-restore itinerary from one installed mask."""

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
        # The observed mix at cancellation time is itself a route snapshot
        # and must already be in band before any restore begins.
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
    def __init__(self, topology, parity, abort_limit, prefer_confirm=False,
                 horizon=None):
        self.topology = topology
        self.parity = parity
        self.abort_limit = abort_limit
        self.abort = AbortPlanner(topology, parity.safe)
        self.prefer_confirm = prefer_confirm
        # Memoized budgeted decisions: (active, credit, ticks) -> Decision|None.
        self.memo = {}
        # Lazy tri-state cancel table: 0 unknown, 1 cancelable, 2 blocked.
        self._cancel_state = bytearray(1 << len(topology.slots))
        self.throughput = max(3, max((host.bit_count() + 1) // 2
                                     for _, host in topology.hosts))

    def choose(self, active, credit, ticks):
        key = active, bool(credit), ticks
        if key not in self.memo:
            self.memo[key] = self._choose(active, bool(credit), ticks)
        return self.memo[key]

    def _lower_bound(self, active):
        missing = self.topology.full ^ active
        if not missing:
            return 0
        return (missing.bit_count() + self.throughput - 1) // self.throughput

    def cancel_ok(self, mask):
        state = self._cancel_state[mask]
        if state == 0:
            state = 1 if self.abort.itinerary(mask, self.abort_limit) is not None else 2
            self._cancel_state[mask] = state
        return state == 1

    def _candidate_waves(self, active):
        """Yield (kind, mask, cost) in the public wire order."""
        for patch in self.topology.scatter_groups:
            if not patch & active:
                yield 'scatter', patch, 1
        remaining = self.topology.full ^ active
        for _host, group in self.topology.hosts:
            patch = group & remaining
            if patch:
                yield 'confirm', patch, 2

    def _choose(self, active, credit, ticks):
        full = self.topology.full
        if active == full:
            return Decision(None, 0) if self.parity.safe(full) else None
        if ticks <= 0:
            return None
        # Necessary capacity bound: even a perfect no-deferral run cannot
        # install the missing slots within the remaining ticks.
        if self._lower_bound(active) > ticks:
            return None

        for kind, wave_mask, cost in self._candidate_waves(active):
            if cost > ticks:
                continue
            if self._wave_is_robust(active, kind, wave_mask, cost, credit, ticks):
                return Decision(Wave(kind, wave_mask, cost), cost)
        return None

    def _wave_is_robust(self, active, kind, wave_mask, cost, credit, ticks):
        remaining = ticks - cost

        def outcome_ok(outcome, next_credit):
            if not self.cancel_ok(outcome):
                return False
            return self.choose(outcome, next_credit, remaining) is not None

        # The guaranteed full acknowledgment is the first observation.
        if not outcome_ok(active | wave_mask, credit):
            return False
        # At most one scatter ack in the lease may defer one of its slots;
        # every such possible observation must remain recoverable.
        if kind == 'scatter' and credit:
            for bit in self.topology.bits:
                if bit & wave_mask:
                    if not outcome_ok(active | (wave_mask ^ bit), False):
                        return False
        return True
