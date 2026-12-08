"""Replay a rack transcript through exactly the interactive operation handlers."""
from ..calibration.schema import fields, integer, name
from .session import Desk


def exercise(record, desk_factory=Desk):
    fields(record, ('manifest',), ('defer', 'cancel_after'))
    after = record.get('cancel_after')
    if after is not None:
        integer(after, 0, 8, 'cancel_after')
    defer = record.get('defer')
    if defer is not None:
        name(defer, 'defer')
    desk = desk_factory()
    opened = desk.handle({'op': 'open', 'manifest': record['manifest']})
    events = [opened]
    if opened['state'] == 'refused':
        return events
    if after == 0:
        events.append(desk.handle({'op': 'cancel'}))
        return events
    applied = 0
    while True:
        wave = desk.handle({'op': 'dispatch'})
        events.append(wave)
        if wave['state'] == 'ready':
            events.append(desk.handle({'op': 'commit'}))
            return events
        if wave['state'] != 'dispatched':
            return events
        params = {'op': 'ack', 'wave': wave['wave']}
        if wave['kind'] == 'scatter' and defer in wave['slots'] and wave['deferral_available']:
            params['deferred'] = defer
            defer = None
        ack = desk.handle(params)
        events.append(ack)
        if ack['state'] != 'applied':
            return events
        applied += 1
        if applied == after:
            events.append(desk.handle({'op': 'cancel'}))
            return events
