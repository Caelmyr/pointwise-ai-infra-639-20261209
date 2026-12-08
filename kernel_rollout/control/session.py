"""Operation state machine for a single bounded release lease."""
from ..calibration import Parity
from ..calibration.schema import Manifest, fields, name
from ..planning import RolloutPlanner, Topology
from .receipts import public_wave, token


class Lease:
    def __init__(self, manifest, body, generation, plan_factory, parity_factory):
        self.manifest = manifest
        self.lease = token('lease', body, generation)
        self.topology = Topology(manifest.slots)
        self.parity = parity_factory(manifest)
        self.planner = plan_factory(self.topology, self.parity, manifest.abort,
                                     horizon=manifest.ticks)
        self.active = 0
        self.ticks = manifest.ticks
        self.credit = True
        self.pending = None
        self.last_ack = None
        self.result = None
        self.sequence = 0

    def status(self, state):
        return {'state': state, 'lease': self.lease, 'ticks': self.ticks,
                'installed': self.topology.names(self.active), 'deferral_available': self.credit}

    def admit(self):
        return (self.parity.safe(0) and self.parity.safe(self.topology.full) and
                self.planner.choose(0, self.credit, self.ticks) is not None)

    def dispatch(self):
        if self.result is not None:
            raise ValueError('lease has ended')
        if self.pending:
            identifier, wave = self.pending
            return self.status('dispatched') | public_wave(self.topology, wave, identifier)
        if self.active == self.topology.full:
            return self.status('ready')
        decision = self.planner.choose(self.active, self.credit, self.ticks)
        if decision is None:
            return self.status('expired')
        wave = decision.wave
        self.sequence += 1
        identifier = token('wave', self.lease, self.sequence, self.active, wave.kind, wave.mask)
        self.pending = identifier, wave
        return self.status('dispatched') | public_wave(self.topology, wave, identifier)

    def ack(self, identifier, deferred):
        if self.last_ack and identifier == self.last_ack[0]:
            if deferred != self.last_ack[1]:
                raise ValueError('conflicting repeated acknowledgment')
            return self.last_ack[2]
        if self.result is not None or self.pending is None or identifier != self.pending[0]:
            raise ValueError('acknowledgment does not match the pending wave')
        _, wave = self.pending
        received, credit = self.topology.acknowledgment(wave, deferred, self.credit)
        self.active |= received
        self.credit = credit
        self.ticks -= wave.ticks
        self.pending = None
        phase = 'applied' if self.parity.safe(self.active) else 'parity_breach'
        outcome = self.status(phase) | {'wave': identifier,
                                      'rows': [r.report() for r in self.parity.readings(self.active)]}
        self.last_ack = identifier, deferred, outcome
        return outcome

    def cancel(self):
        if self.pending:
            raise ValueError('an acknowledgment is pending')
        if self.result:
            if self.result['state'] == 'canceled':
                return self.result
            raise ValueError('lease already committed')
        itinerary = self.planner.abort.itinerary(self.active, self.manifest.abort)
        if itinerary is None:
            return self.status('abort_blocked')
        done = []
        for host, patch in itinerary:
            self.active ^= patch
            done.append({'host': host, 'restored': self.topology.names(patch),
                         'installed': self.topology.names(self.active),
                         'rows': [row.report() for row in self.parity.readings(self.active)]})
        self.result = self.status('canceled') | {'restores': done}
        return self.result

    def commit(self):
        if self.result:
            if self.result['state'] == 'committed':
                return self.result
            raise ValueError('lease already canceled')
        if self.pending or self.active != self.topology.full or not self.parity.safe(self.active):
            raise ValueError('commit requires a clean, fully installed rack')
        self.result = self.status('committed')
        return self.result


class Desk:
    def __init__(self, plan_factory=RolloutPlanner, parity_factory=Parity):
        self.lease = None
        self.generation = 0
        self.plan_factory = plan_factory
        self.parity_factory = parity_factory

    def handle(self, request):
        if not isinstance(request, dict):
            raise ValueError('expected an operation object')
        action = request.get('op')
        if action == 'open':
            fields(request, ('op', 'manifest'))
            manifest = Manifest.read(request['manifest'])
            if self.lease and not self.lease.result:
                raise ValueError('finish the current lease first')
            lease = Lease(manifest, request['manifest'], self.generation + 1,
                          self.plan_factory, self.parity_factory)
            if not lease.admit():
                return {'state': 'refused', 'rack': manifest.rack, 'installed': []}
            self.generation += 1
            self.lease = lease
            return lease.status('opened')
        if action == 'ack':
            fields(request, ('op', 'wave'), ('deferred',))
            identifier = name(request['wave'], 'wave')
            deferred = request.get('deferred')
            if deferred is not None:
                name(deferred, 'deferred slot')
            return self.current().ack(identifier, deferred)
        fields(request, ('op',))
        if action == 'dispatch':
            return self.current().dispatch()
        if action == 'cancel':
            return self.current().cancel()
        if action == 'commit':
            return self.current().commit()
        if action == 'status':
            if not self.lease:
                return {'state': 'idle', 'installed': []}
            if self.lease.result:
                return self.lease.result
            return self.lease.status('waiting_ack' if self.lease.pending else 'active')
        raise ValueError('unknown operation')

    def current(self):
        if self.lease is None:
            raise ValueError('no open lease')
        return self.lease
