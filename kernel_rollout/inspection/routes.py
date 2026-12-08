"""Independent exact calibration inspection for support and incident review."""
from ..calibration.schema import Manifest, fields, name


class RouteAudit:
    def __init__(self, manifest):
        self.manifest = manifest
        self.slots = {slot.name: (i, slot.host) for i, slot in enumerate(manifest.slots)}

    def slot_set(self, installed):
        if not isinstance(installed, list):
            raise ValueError('installed must be a list of slot names')
        names = tuple(name(slot, 'installed slot') for slot in installed)
        if len(set(names)) != len(names) or not set(names) <= self.slots.keys():
            raise ValueError('installed slots must be known and unique')
        return frozenset(names)

    def rows(self, installed):
        indices = [self.slots[slot][0] for slot in installed]
        result = []
        for probe in self.manifest.probes:
            value = sum((probe.changes[index] for index in indices), probe.base)
            result.append({'probe': probe.name, 'low': probe.low, 'high': probe.high,
                           'value': value, 'inside': probe.low <= value <= probe.high})
        return result

    def outside(self, installed):
        return [row['probe'] for row in self.rows(installed) if not row['inside']]

    def dirty_hosts(self, installed):
        return sorted({self.slots[slot][1] for slot in installed})


def inspect(request):
    fields(request, ('manifest', 'installed'))
    audit = RouteAudit(Manifest.read(request['manifest']))
    installed = audit.slot_set(request['installed'])
    return {'rack': audit.manifest.rack, 'installed': sorted(installed),
            'dirty_hosts': audit.dirty_hosts(installed), 'rows': audit.rows(installed)}
