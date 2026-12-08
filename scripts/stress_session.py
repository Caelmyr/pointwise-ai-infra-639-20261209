#!/usr/bin/env python3.11
"""Continuity stress for the long-lived ``kernel_rollout session`` entry.

Drives ONE session subprocess through 256 release/cancel cycles using the
public line protocol, interleaving malformed records, unknown operations and
stale/foreign wave acknowledgments.  Every admitted cycle's receipt trail is
checked with the independent verifier.  Errors and stale acknowledgments must
not pollute later operations.

Run from the repository root:

    python3.11 -B scripts/stress_session.py
"""
import json
import resource
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kernel_rollout.inspection.transcript import verify  # noqa: E402


def manifest_for(i):
    return {
        'rack': f'stress-{i:04d}',
        'slots': {'k0': 'east', 'k1': 'west', 'k2': 'west'},
        'probes': [
            {'name': 'head', 'base': 0, 'low': -200, 'high': 200,
             'changes': {'k0': 100, 'k1': -200, 'k2': 100}},
            {'name': 'tail', 'base': 300, 'low': 200, 'high': 400,
             'changes': {'k0': -100, 'k1': 100}},
        ],
        'ticks': 5, 'abort': 3,
    }


class SessionClient:
    def __init__(self):
        self.proc = subprocess.Popen(
            [sys.executable, '-B', '-m', 'kernel_rollout', 'session'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
            cwd=ROOT, bufsize=1)
        self.requests = 0

    def call(self, obj=None, raw=None):
        self.proc.stdin.write(raw + '\n' if raw is not None
                              else json.dumps(obj, separators=(',', ':')) + '\n')
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError('session exited early')
        self.requests += 1
        return json.loads(line)

    def close(self):
        self.proc.stdin.close()
        return self.proc.wait(timeout=10)


def main():
    client = SessionClient()
    injections = 0
    terminals = {'committed': 0, 'canceled': 0}
    started = time.perf_counter()
    try:
        previous_wave = None
        for i in range(256):
            manifest = manifest_for(i)
            if i % 17 == 0:
                reply = client.call(raw='{"op":"status","op":"open"}')
                assert reply['state'] == 'invalid'
                injections += 1
            if i % 19 == 0:
                reply = client.call(raw='not-json')
                assert reply['state'] == 'invalid'
                injections += 1

            opened = client.call({'op': 'open', 'manifest': manifest})
            assert opened['state'] == 'opened', opened
            events = [opened]

            dispatch = client.call({'op': 'dispatch'})
            assert dispatch['state'] == 'dispatched', dispatch
            wave = dispatch['wave']

            if i % 23 == 0 and previous_wave is not None:
                stale = client.call({'op': 'ack', 'wave': previous_wave})
                assert stale['state'] == 'invalid', stale
                foreign = client.call({'op': 'ack', 'wave': 'wave-000000000000000000000000'})
                assert foreign['state'] == 'invalid', foreign
                injections += 2
                again = client.call({'op': 'dispatch'})
                assert again['wave'] == wave and again['state'] == 'dispatched'

            ack = client.call({'op': 'ack', 'wave': wave})
            assert ack['state'] == 'applied', ack
            events.append(dispatch)
            events.append(ack)
            previous_wave = wave

            if i % 2 == 1:
                canceled = client.call({'op': 'cancel'})
                assert canceled['state'] == 'canceled', canceled
                assert canceled['installed'] == []
                events.append(canceled)
                terminals['canceled'] += 1
            else:
                ready = client.call({'op': 'dispatch'})
                assert ready['state'] == 'ready', ready
                events.append(ready)
                committed = client.call({'op': 'commit'})
                assert committed['state'] == 'committed', committed
                assert committed['installed'] == ['k0', 'k1', 'k2']
                events.append(committed)
                terminals['committed'] += 1

            checked = verify({'manifest': manifest, 'events': events})
            assert checked['valid'], (i, checked['issues'])

            if i % 11 == 0:
                weird = client.call({'op': 'frobnicate'})
                assert weird['state'] == 'invalid'
                injections += 1

        status = client.call({'op': 'status'})
        assert status['state'] in ('committed', 'canceled'), status
        rc = client.close()
        rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        wall = time.perf_counter() - started
        print(f'cycles=256 requests={client.requests} injections={injections} '
              f'terminals={terminals} rc={rc} wall={wall:.2f}s '
              f'peak_rss={rss/1024:.1f} MiB')
        assert rc == 0
        print('SESSION STRESS PASS')
        return 0
    except Exception:
        client.close()
        raise


if __name__ == '__main__':
    raise SystemExit(main())
