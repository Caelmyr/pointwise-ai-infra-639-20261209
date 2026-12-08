"""Evaluate half-open deployments against each calibrated route.

Calibration deltas are signed integers in hundredths of an output unit and
must be carried with full instrument precision: no rounding, scaling or
coercion may happen here.  Every reported reading therefore reconciles
exactly with the original signed manifest values, including masks whose
reading lands precisely on a band endpoint (the band is inclusive).
"""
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
        self.manifest = manifest
        # Keep the original signed vectors verbatim, in manifest probe order.
        self.rows = tuple((probe, probe.changes) for probe in manifest.probes)
        self.full = (1 << len(manifest.slots)) - 1
        self.safety = {}
        self._safety_table = None
        self._value_buffer = None

    def readings(self, mask):
        if mask < 0 or mask & ~self.full:
            raise ValueError('mask contains an unknown slot')
        active = tuple(bit_indices(mask))
        return tuple(Reading(probe.name, probe.base + sum(vector[i] for i in active),
                             probe.low, probe.high)
                     for probe, vector in self.rows)

    def value(self, probe_index, mask):
        """Exact reading of one probe for a bit mask."""
        probe, vector = self.rows[probe_index]
        total = probe.base
        for i in bit_indices(mask):
            total += vector[i]
        return total

    def safety_table(self):
        """Bytearray of length 2**slots; index mask -> 1 iff every probe is
        inside its inclusive band for that exact installed mix.

        Built with an additive mask DP using the original signed deltas, so
        endpoint values are compared with ordinary integer inequalities.
        """
        if self._safety_table is None:
            size = 1 << len(self.manifest.slots)
            bad = bytearray(size)
            for probe, vector in self.rows:
                values = [0] * size if self._value_buffer is None else self._value_buffer
                values[0] = 0
                if probe.base < probe.low or probe.base > probe.high:
                    bad[0] = 1
                for mask in range(1, size):
                    low_bit = mask & -mask
                    index = low_bit.bit_length() - 1
                    value = values[mask ^ low_bit] + vector[index]
                    values[mask] = value
                    total = probe.base + value
                    if total < probe.low or total > probe.high:
                        bad[mask] = 1
                self._value_buffer = values
            table = bytearray(size)
            for mask, is_bad in enumerate(bad):
                table[mask] = 0 if is_bad else 1
            self._safety_table = table
        return self._safety_table

    def safe(self, mask):
        if mask < 0 or mask & ~self.full:
            raise ValueError('mask contains an unknown slot')
        return bool(self.safety_table()[mask])
