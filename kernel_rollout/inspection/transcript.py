"""Verify observed host restores and acknowledged route parity offline."""
from .routes import RouteAudit
from ..calibration.schema import Manifest, fields, integer, name


class Transcript:
    def __init__(self, manifest):
        self.routes = RouteAudit(manifest)
        self.installed = frozenset()
        self.ticks = manifest.ticks
        self.credit = True
        self.pending = None
        self.finished = False
        self.lease = None
        self.ready = False
        self.opened = False
        self.outcomes = []
        self.last_seen = set()

    def wave(self, entry):
        wave_id = name(entry.get('wave'), 'wave')
        if self.pending is not None or wave_id in self.last_seen:
            raise ValueError('duplicate or overlapping waves')
        slots = self.routes.slot_set(entry.get('slots'))
        if not slots or slots & self.installed:
            raise ValueError('wave must install previously inactive slots')
        kind = entry.get('kind')
        cost = integer(entry.get('cost'), 1, 2, 'cost')
        if kind == 'scatter':
            if len(slots) > 3 or cost != 1:
                raise ValueError('scatter envelope disagrees with the receipt')
        elif kind == 'confirm':
            hosts = self.routes.dirty_hosts(slots)
            remaining = {slot for slot, (_, host) in self.routes.slots.items()
                         if host in hosts and slot not in self.installed}
            if len(hosts) != 1 or slots != remaining or cost != 2:
                raise ValueError('confirmed wave does not cover one drained host')
        else:
            raise ValueError('unknown recorded wave kind')
        if cost > self.ticks:
            raise ValueError('wave exceeds the remaining ticks')
        self.pending = wave_id, slots, kind, cost
        self.last_seen.add(wave_id)

    def ack(self, entry):
        if self.pending is None or self.pending[0] != entry.get('wave'):
            raise ValueError('acknowledgment has no matching dispatch')
        _, slots, kind, cost = self.pending
        reported = self.routes.slot_set(entry.get('installed'))
        if not self.installed <= reported <= self.installed | slots:
            raise ValueError('acknowledgment changes slots outside the pending wave')
        missing = (self.installed | slots) - reported
        if missing and (kind != 'scatter' or not self.credit or len(missing) != 1):
            raise ValueError('acknowledgment exceeds its deferral right')
        self.credit = self.credit and not missing
        self.installed = reported
        self.ticks -= cost
        self.pending = None
        rows = self.routes.rows(self.installed)
        if entry.get('rows') != rows:
            self.outcomes.append('incorrect_route_readings')
        unsafe = any(not row['inside'] for row in rows)
        if unsafe:
            self.outcomes.append('unsafe_installed_mix')
        expected = 'parity_breach' if unsafe else 'applied'
        if entry['state'] != expected:
            self.outcomes.append('incorrect_parity_state')

    def cancel(self, entry):
        if self.pending is not None:
            raise ValueError('canceled while a wave was outstanding')
        restores = entry.get('restores')
        if not isinstance(restores, list) or len(restores) > self.routes.manifest.abort:
            raise ValueError('cancel exceeds the restore allotment')
        for restore in restores:
            fields(restore, ('host', 'restored', 'installed', 'rows'))
            host = name(restore['host'], 'host')
            expected = {slot for slot in self.installed if self.routes.slots[slot][1] == host}
            restored = self.routes.slot_set(restore['restored'])
            observed = self.routes.slot_set(restore['installed'])
            if not expected or restored != expected or observed != self.installed - expected:
                raise ValueError('restore must remove all active slots from one host')
            self.installed = observed
            if restore['rows'] != self.routes.rows(observed):
                self.outcomes.append('incorrect_restore_readings')
            if self.routes.outside(observed):
                self.outcomes.append('unsafe_restore_mix')
        if self.installed:
            raise ValueError('cancel did not restore the starting rack')
        self.finished = True

    def terminal_failure(self, state):
        if self.pending is not None:
            raise ValueError('terminal failure lost an outstanding wave')
        if state == 'expired' and self.installed == self.routes.slots.keys():
            raise ValueError('fully installed rack cannot expire before commit')
        if state == 'abort_blocked' and not self.installed:
            raise ValueError('an untouched rack cannot have a blocked restore')
        self.outcomes.append(state)
        self.finished = True

    def snapshot(self):
        issues = list(self.outcomes)
        if not self.finished:
            issues.append('unfinished_transcript')
        return {'state': 'checked', 'valid': not issues, 'issues': issues,
                'installed': sorted(self.installed), 'ticks': self.ticks}

    def observe(self, entry):
        if not isinstance(entry, dict) or self.finished:
            raise ValueError('invalid entry after terminal receipt')
        state = entry.get('state')
        if not self.opened:
            self.begin(entry, state)
        elif state in {'opened', 'refused'}:
            raise ValueError('transcript contains a second admission receipt')
        elif entry.get('lease') != self.lease:
            raise ValueError('receipt belongs to a different lease')
        elif state == 'dispatched':
            if self.ready:
                raise ValueError('dispatch follows a ready receipt')
            self.wave(entry)
        elif state in {'applied', 'parity_breach'}:
            self.ack(entry)
        elif state == 'canceled':
            self.cancel(entry)
        elif state == 'committed':
            if self.pending or self.installed != self.routes.slots.keys():
                raise ValueError('commit lacks a complete acknowledged installation')
            self.finished = True
        elif state in {'expired', 'abort_blocked'}:
            self.terminal_failure(state)
        elif state == 'ready':
            if self.pending or self.installed != self.routes.slots.keys():
                raise ValueError('ready lacks a complete acknowledged installation')
            self.ready = True
        else:
            raise ValueError('unknown transcript state')
        if self.installed != self.routes.slot_set(entry.get('installed')):
            raise ValueError('reported installed set disagrees with the physical record')
        if state != 'refused' and (entry.get('ticks') != self.ticks or
                                   entry.get('deferral_available') is not self.credit):
            raise ValueError('remaining controls disagree with acknowledged work')

    def begin(self, entry, state):
        if state == 'refused':
            if entry.get('rack') != self.routes.manifest.rack:
                raise ValueError('refusal belongs to a different rack')
            self.finished = True
            return
        if state != 'opened':
            raise ValueError('transcript requires an opening receipt')
        self.lease = name(entry.get('lease'), 'lease')
        self.opened = True
        if self.routes.outside(self.installed):
            self.outcomes.append('unsafe_starting_mix')


def verify(request):
    fields(request, ('manifest', 'events'))
    audit = Transcript(Manifest.read(request['manifest']))
    events = request['events']
    if not isinstance(events, list) or not events:
        raise ValueError('expected a nonempty receipt list')
    for entry in events:
        audit.observe(entry)
    return audit.snapshot()
