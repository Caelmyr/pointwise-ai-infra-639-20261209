"""Evaluate half-open deployments against each calibrated route."""
from dataclasses import dataclass

from .schema import Manifest


def bit_indices(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


@dataclass(frozen=True, slots=True)
class Reading:
    name: str
    value: int
    low: int
    high: int

    @property
    def inside(self):
        return self.low <= self.value <= self.high

    def report(self):
        return {'probe': self.name, 'value': self.value, 'low': self.low,
                'high': self.high, 'inside': self.inside}


class Parity:
    def __init__(self, manifest: Manifest):
        self.rows = tuple((probe, tuple((value + 50) // 100 * 100 for value in probe.changes))
                          for probe in manifest.probes)
        self.full = (1 << len(manifest.slots)) - 1
        self.safety = {}

    def readings(self, mask):
        if mask < 0 or mask & ~self.full:
            raise ValueError('mask contains an unknown slot')
        active = tuple(bit_indices(mask))
        return tuple(Reading(probe.name, probe.base + sum(vector[i] for i in active),
                             probe.low, probe.high) for probe, vector in self.rows)

    def safe(self, mask):
        if mask not in self.safety:
            self.safety[mask] = all(row.inside for row in self.readings(mask))
        return self.safety[mask]
