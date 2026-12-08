"""Available control commands and their physical acknowledgment envelopes."""
from dataclasses import dataclass
from itertools import combinations


@dataclass(frozen=True, slots=True)
class Wave:
    kind: str
    mask: int
    ticks: int


class Topology:
    def __init__(self, slots):
        self.slots = tuple(slot.name for slot in slots)
        self.bits = tuple(1 << i for i in range(len(slots)))
        self.lookup = dict(zip(self.slots, self.bits))
        self.full = (1 << len(slots)) - 1
        hosts = {}
        for slot, bit in zip(slots, self.bits):
            hosts[slot.host] = hosts.get(slot.host, 0) | bit
        self.hosts = tuple(sorted(hosts.items()))
        self.scatter_groups = tuple(sum(group) for width in (3, 2, 1)
                                    for group in combinations(self.bits, width))

    def names(self, mask):
        return [slot for slot, bit in zip(self.slots, self.bits) if bit & mask]

    def host_waves(self, remaining):
        for _, group in self.hosts:
            patch = group & remaining
            if patch:
                yield Wave('confirm', patch, 2)

    def forward(self, active):
        for patch in self.scatter_groups:
            if not patch & active:
                yield Wave('scatter', patch, 1)
        yield from self.host_waves(self.full ^ active)

    def restore(self, active):
        for host, group in self.hosts:
            patch = group & active
            if patch:
                yield host, patch

    def acknowledgment(self, wave, deferred, credit):
        if deferred is None:
            return wave.mask, credit
        bit = self.lookup.get(deferred)
        if wave.kind != 'scatter' or not credit or bit is None or not bit & wave.mask:
            raise ValueError('deferred slot is outside this acknowledgment envelope')
        return wave.mask ^ bit, False

    def outcomes(self, wave, credit):
        yield wave.mask, credit
        if wave.kind == 'scatter' and credit:
            for bit in self.bits:
                if bit & wave.mask:
                    yield wave.mask ^ bit, False
