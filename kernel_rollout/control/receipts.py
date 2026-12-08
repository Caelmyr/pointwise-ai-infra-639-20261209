"""Canonical identifiers and public receipts for an in-flight rack."""
from hashlib import sha256
import json


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False)


def token(kind, *source):
    return f'{kind}-{sha256(canonical(source).encode()).hexdigest()[:24]}'


def decode(line):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'duplicate key: {key}')
            result[key] = value
        return result

    def bad_constant(value):
        raise ValueError(f'nonfinite constant: {value}')

    return json.loads(line, object_pairs_hook=unique, parse_constant=bad_constant)


def public_wave(topology, wave, identifier):
    return {'wave': identifier, 'kind': wave.kind, 'slots': topology.names(wave.mask),
            'cost': wave.ticks}
