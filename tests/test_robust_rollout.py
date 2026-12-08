"""Regression tests for the robust mixed-kernel rollout controller.

These exercise the same public entry points as the shipped CLI
(``exercise`` drives the real ``Desk`` handlers used by ``python -m
kernel_rollout run``; ``verify`` is the independent transcript auditor) and
pin the boundary guarantees from the repair brief:

* signed calibration values are reconciled exactly, including band endpoints;
* the phase/short-lease captures resolve to committed / refused as required;
* every permitted deferral and cancel point yields a verifiable terminal;
* one long-lived Desk survives 256 release/cancel cycles with errors and
  stale acknowledgments without state pollution.
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

from common import capture
from kernel_rollout.calibration.parity import Parity
from kernel_rollout.calibration.schema import Manifest
from kernel_rollout.control.playback import exercise
from kernel_rollout.control.session import Desk
from kernel_rollout.inspection.transcript import verify

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures'


def load_jsonl(name):
    return [json.loads(line) for line in (FIXTURES / name).read_text().splitlines()
            if line.strip()]


ROUNDING_MANIFEST = {
    'rack': 'rounding',
    'slots': {'k00': 'alpha', 'k01': 'alpha', 'k02': 'beta'},
    'probes': [{'name': 'p0', 'base': 0, 'low': -98, 'high': 98,
                'changes': {'k00': 49, 'k01': 49, 'k02': -98}}],
    'ticks': 5,
    'abort': 2,
}

COUPLED_MANIFEST = {
    'rack': 'coupled',
    'slots': {'k00': 'alpha', 'k01': 'alpha', 'k02': 'beta', 'k03': 'gamma'},
    'probes': [{'name': 'p0', 'base': 0, 'low': -30, 'high': 30,
                'changes': {'k00': 130, 'k01': -130, 'k02': 0, 'k03': 0}}],
    'ticks': 4,
    'abort': 3,
}

SHORT_LEASE_MANIFEST = {
    'rack': 'lease',
    'slots': {'k00': 'alpha', 'k01': 'alpha', 'k02': 'beta', 'k03': 'beta',
              'k04': 'gamma', 'k05': 'gamma'},
    'probes': [{'name': 'p0', 'base': 0, 'low': -10, 'high': 10,
                'changes': {'k00': 2, 'k01': -2, 'k02': 3, 'k03': -3,
                            'k04': 5, 'k05': -5}}],
    'ticks': 2,
    'abort': 3,
}


class TestExactCalibrationBoundaries(unittest.TestCase):
    def test_signed_deltas_carry_full_precision_at_endpoints(self):
        parity = Parity(Manifest.read(ROUNDING_MANIFEST))
        # k00+k01 land exactly on the +98 high endpoint.
        reading = parity.readings(0b0011)[0]
        self.assertEqual(reading.value, 98)
        self.assertTrue(reading.inside)
        self.assertEqual(reading.report()['value'], 98)
        # k02 alone lands exactly on the -98 low endpoint.
        reading = parity.readings(0b0100)[0]
        self.assertEqual(reading.value, -98)
        self.assertTrue(reading.inside)
        # Full cancellation is exact zero; no hundredth rounding.
        self.assertEqual(parity.readings(0b0111)[0].value, 0)

    def test_small_non_multiple_of_100_deltas_are_not_rounded(self):
        raw = {
            'rack': 'precision',
            'slots': {'a': 'h', 'b': 'h'},
            'probes': [{'name': 'p', 'base': 7, 'low': -1000, 'high': 1000,
                        'changes': {'a': 1, 'b': -1}}],
            'ticks': 1, 'abort': 1,
        }
        parity = Parity(Manifest.read(raw))
        self.assertEqual(parity.readings(0b01)[0].value, 8)   # 7 + 1
        self.assertEqual(parity.readings(0b10)[0].value, 6)   # 7 - 1
        self.assertEqual(parity.readings(0b11)[0].value, 7)

    def test_every_phase_fixture_transcript_verifies(self):
        for record in load_jsonl('phase.jsonl'):
            with self.subTest(rack=record['manifest']['rack']):
                events = exercise(record)
                checked = verify({'manifest': record['manifest'], 'events': events})
                self.assertTrue(checked['valid'],
                                (record['manifest']['rack'], checked['issues'],
                                 [e.get('state') for e in events]))

    def test_phase_coupled_layout_completes_with_atomic_host_pair(self):
        record = next(r for r in load_jsonl('phase.jsonl')
                      if r['manifest']['rack'] == 'coupled')
        events = exercise(record)
        self.assertEqual(events[-1]['state'], 'committed')
        self.assertNotIn('parity_breach', [e.get('state') for e in events])
        # The canceling +130/-130 pair is installed together by a confirmed
        # alpha wave; every receipt reading is the exact calibrated value 0.
        applied = [e for e in events if e['state'] == 'applied']
        self.assertTrue(applied)
        for ack in applied:
            self.assertTrue(all(row['value'] == 0 for row in ack['rows']))

    def test_phase_split_layout_is_refused_before_any_change(self):
        record = next(r for r in load_jsonl('phase.jsonl')
                      if r['manifest']['rack'] == 'split')
        events = exercise(record)
        self.assertEqual([e['state'] for e in events], ['refused'])
        self.assertEqual(events[0]['installed'], [])

    def test_phase_boundary_keeps_exact_65_after_deferral(self):
        record = next(r for r in load_jsonl('phase.jsonl')
                      if r['manifest']['rack'] == 'boundary')
        events = exercise(record)
        self.assertEqual(events[-1]['state'], 'committed')
        ack = next(e for e in events if e['state'] == 'applied'
                   and e['installed'] == ['k00', 'k02'])
        self.assertEqual(ack['rows'][0]['value'], 65)
        self.assertTrue(ack['rows'][0]['inside'])

    def test_phase_rounding_receipt_reports_exact_endpoint_98(self):
        record = next(r for r in load_jsonl('phase.jsonl')
                      if r['manifest']['rack'] == 'rounding')
        events = exercise(record)
        self.assertEqual(events[-1]['state'], 'committed')
        ack = next(e for e in events if e['state'] == 'applied'
                   and e['installed'] == ['k00', 'k01'])
        self.assertEqual(ack['rows'][0]['value'], 98)
        self.assertIs(ack['rows'][0]['inside'], True)

    def test_short_lease_is_refused_at_admission(self):
        record = load_jsonl('short-lease.jsonl')[0]
        self.assertEqual(record['manifest']['rack'], 'lease')
        events = exercise(record)
        # Two ticks cannot absorb the one permitted deferral across six
        # slots, so the order is declined before the first kernel change.
        self.assertEqual([e['state'] for e in events], ['refused'])
        self.assertEqual(events[0]['installed'], [])


class TestRobustMatrix(unittest.TestCase):
    def _matrix(self, manifest, slot_names):
        for defer in (None, *slot_names):
            for stop in (None, 0, 1, 2):
                with self.subTest(rack=manifest['rack'], defer=defer, stop=stop):
                    record = {'manifest': manifest}
                    if defer is not None:
                        record['defer'] = defer
                    if stop is not None:
                        record['cancel_after'] = stop
                    events = exercise(record)
                    checked = verify({'manifest': manifest, 'events': events})
                    self.assertTrue(checked['valid'],
                                    (defer, stop, checked['issues'],
                                     [e.get('state') for e in events]))
                    terminal = events[-1]['state']
                    self.assertIn(terminal, ('committed', 'canceled'))
                    if terminal == 'canceled':
                        self.assertEqual(events[-1]['installed'], [])
                        self.assertLessEqual(len(events[-1]['restores']),
                                             manifest['abort'])
                        for restore in events[-1]['restores']:
                            self.assertTrue(all(row['inside'] for row in restore['rows']))
                    else:
                        self.assertEqual(events[-1]['installed'], slot_names)

    def test_rounding_rack_all_deferral_and_cancel_points(self):
        self._matrix(ROUNDING_MANIFEST, sorted(ROUNDING_MANIFEST['slots']))

    def test_coupled_rack_all_deferral_and_cancel_points(self):
        self._matrix(COUPLED_MANIFEST, sorted(COUPLED_MANIFEST['slots']))

    def test_short_lease_never_admits_under_any_driver(self):
        # The driver fields must not influence the admission decision: every
        # recorded variant is a clean refusal.
        for defer in (None, *sorted(SHORT_LEASE_MANIFEST['slots'])):
            for stop in (None, 0, 1, 2):
                record = {'manifest': SHORT_LEASE_MANIFEST}
                if defer is not None:
                    record['defer'] = defer
                if stop is not None:
                    record['cancel_after'] = stop
                events = exercise(record)
                self.assertEqual([e['state'] for e in events], ['refused'])


class TestSessionContinuity(unittest.TestCase):
    def test_one_desk_handles_256_cycles_with_errors_and_stale_acks(self):
        desk = Desk()
        manifest = capture()
        lease_tokens = set()
        previous_wave = None
        committed = canceled = 0
        for i in range(256):
            opened = desk.handle({'op': 'open', 'manifest': manifest})
            self.assertEqual(opened['state'], 'opened', (i, opened))
            lease_tokens.add(opened['lease'])

            if i % 7 == 0:
                with self.assertRaises(ValueError):
                    desk.handle({'op': 'unknown-operation'})

            dispatch = desk.handle({'op': 'dispatch'})
            self.assertEqual(dispatch['state'], 'dispatched', (i, dispatch))

            if i % 13 == 0 and previous_wave is not None:
                # A stale wave token from the previous lease is rejected and
                # leaves the current pending wave untouched.
                with self.assertRaisesRegex(ValueError, 'pending wave'):
                    desk.handle({'op': 'ack', 'wave': previous_wave})
                repeated = desk.handle({'op': 'dispatch'})
                self.assertEqual(repeated['wave'], dispatch['wave'])

            ack = desk.handle({'op': 'ack', 'wave': dispatch['wave']})
            self.assertEqual(ack['state'], 'applied', (i, ack))
            previous_wave = dispatch['wave']

            if i % 2 == 0:
                receipt = desk.handle({'op': 'cancel'})
                self.assertEqual(receipt['state'], 'canceled', (i, receipt))
                self.assertEqual(receipt['installed'], [])
                # Terminal receipt is repeatable and does not mutate state.
                self.assertEqual(desk.handle({'op': 'cancel'}), receipt)
                canceled += 1
            else:
                ready = desk.handle({'op': 'dispatch'})
                self.assertEqual(ready['state'], 'ready', (i, ready))
                committed_receipt = desk.handle({'op': 'commit'})
                self.assertEqual(committed_receipt['state'], 'committed', (i, committed_receipt))
                self.assertEqual(committed_receipt['installed'], sorted(manifest['slots']))
                committed += 1

        self.assertEqual(len(lease_tokens), 256)
        self.assertEqual((committed, canceled), (128, 128))
        status = desk.handle({'op': 'status'})
        self.assertIn(status['state'], ('committed', 'canceled'))

    def test_phase_cli_replay_connects_to_verifier(self):
        # End-to-end entry point: phase.jsonl through the real CLI, then the
        # independent verifier over the connected wire payloads.
        wire = (FIXTURES / 'phase.jsonl').read_text()
        run = subprocess.run([sys.executable, '-B', '-m', 'kernel_rollout', 'run'],
                             input=wire, text=True, capture_output=True, cwd=ROOT,
                             check=True)
        self.assertEqual(run.stderr, '')
        outputs = [json.loads(line) for line in run.stdout.splitlines()]
        records = load_jsonl('phase.jsonl')
        self.assertEqual(len(outputs), len(records))
        checks = [json.dumps({'manifest': rec['manifest'], 'events': out['events']})
                  for rec, out in zip(records, outputs)]
        verify_proc = subprocess.run(
            [sys.executable, '-B', '-m', 'kernel_rollout', 'verify'],
            input='\n'.join(checks) + '\n', text=True, capture_output=True,
            cwd=ROOT, check=True)
        for line in verify_proc.stdout.splitlines():
            result = json.loads(line)
            self.assertTrue(result['valid'], result)


if __name__ == '__main__':
    unittest.main()
