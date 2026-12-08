"""In-memory captures used to exercise the real public control contracts."""
from copy import deepcopy

from kernel_rollout.calibration.schema import Manifest


def capture(rack='canary', *, ticks=5, abort=3):
    return {
        'rack': rack,
        'slots': {'k0': 'east', 'k1': 'west', 'k2': 'west'},
        'probes': [
            {'name': 'head', 'base': 0, 'low': -200, 'high': 200,
             'changes': {'k0': 100, 'k1': -200, 'k2': 100}},
            {'name': 'tail', 'base': 300, 'low': 200, 'high': 400,
             'changes': {'k0': -100, 'k1': 100}},
        ],
        'ticks': ticks,
        'abort': abort,
    }


def alter(manifest, **changes):
    output = deepcopy(manifest)
    output.update(changes)
    return output


def typed(**changes):
    return Manifest.read(alter(capture(), **changes))
