"""Wire contracts for mixed-version route parity."""
from dataclasses import dataclass
import re


NAME = re.compile(r'[A-Za-z][A-Za-z0-9_.-]{0,47}\Z')
MAX_MAGNITUDE = 10**12


def integer(value, lower, upper, key):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError(f'{key} must be an integer from {lower} to {upper}')
    return value


def name(value, key):
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError(f'{key} must be an identifier')
    return value


def fields(obj, required, optional=()):
    if not isinstance(obj, dict) or not set(required) <= obj.keys() <= set(required) | set(optional):
        raise ValueError(f'expected fields {", ".join(required)}')


@dataclass(frozen=True, slots=True)
class Slot:
    name: str
    host: str


@dataclass(frozen=True, slots=True)
class Probe:
    name: str
    base: int
    low: int
    high: int
    changes: tuple[int, ...]

    @classmethod
    def read(cls, obj, slots):
        fields(obj, ('name', 'base', 'low', 'high', 'changes'))
        low = integer(obj['low'], -MAX_MAGNITUDE, MAX_MAGNITUDE, 'low')
        high = integer(obj['high'], low, MAX_MAGNITUDE, 'high')
        changes = obj['changes']
        if not isinstance(changes, dict) or not changes.keys() <= slots.keys():
            raise ValueError('changes must map known slots to signed calibration deltas')
        vector = tuple(integer(changes.get(slot, 0), -MAX_MAGNITUDE, MAX_MAGNITUDE, slot)
                       for slot in slots)
        return cls(name(obj['name'], 'probe'), integer(obj['base'], -MAX_MAGNITUDE,
                                                      MAX_MAGNITUDE, 'base'), low, high, vector)


@dataclass(frozen=True, slots=True)
class Manifest:
    rack: str
    slots: tuple[Slot, ...]
    probes: tuple[Probe, ...]
    ticks: int
    abort: int

    @classmethod
    def read(cls, obj):
        fields(obj, ('rack', 'slots', 'probes', 'ticks', 'abort'))
        slots = obj['slots']
        if not isinstance(slots, dict) or not 1 <= len(slots) <= 14:
            raise ValueError('slots must map one to fourteen slots to hosts')
        rack_slots = tuple(Slot(name(slot, 'slot'), name(host, 'host'))
                           for slot, host in sorted(slots.items()))
        order = {slot.name: slot.host for slot in rack_slots}
        rows = obj['probes']
        if not isinstance(rows, list) or not 1 <= len(rows) <= 20:
            raise ValueError('expected one to twenty probes')
        probes = tuple(Probe.read(row, order) for row in rows)
        if len({probe.name for probe in probes}) != len(probes):
            raise ValueError('probe names must be unique')
        return cls(name(obj['rack'], 'rack'), rack_slots, probes,
                   integer(obj['ticks'], 1, 8, 'ticks'), integer(obj['abort'], 1, 4, 'abort'))
