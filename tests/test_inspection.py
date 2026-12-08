from copy import deepcopy
import unittest

from common import capture
from kernel_rollout.control.playback import exercise
from kernel_rollout.inspection.routes import inspect
from kernel_rollout.inspection.transcript import verify


class TestInspection(unittest.TestCase):
    def setUp(self):
        self.manifest = capture()
        self.record = {'manifest': self.manifest}

    def first(self, state, transcript):
        return next(receipt for receipt in transcript if receipt['state'] == state)

    def test_inspection_uses_signed_original_calibration_without_rounding(self):
        self.manifest['probes'][0]['changes']['k0'] = 199
        row = inspect(self.record | {'installed': ['k0']})['rows'][0]
        self.assertEqual(row, {'probe': 'head','low': -200,'high': 200,'value': 199,'inside': True})

    def test_slot_set_checks_duplicates_and_unknown_names(self):
        for installed in (['k0','k0'], ['ku'], 'k0'):
            with self.subTest(installed=installed), self.assertRaises(ValueError):
                inspect(self.record | {'installed': installed})
        result = inspect(self.record | {'installed': ['k2','k0']})
        self.assertEqual(result['installed'], ['k0','k2'])
        self.assertEqual(result['dirty_hosts'], ['east','west'])

    def test_independent_verifier_accepts_complete_ordinary_history(self):
        result = verify(self.record | {'events': exercise(self.record)})
        self.assertTrue(result['valid'])
        self.assertEqual(result['issues'], [])
        self.assertEqual(result['installed'], ['k0','k1','k2'])

    def test_independent_verifier_accepts_actual_host_restores(self):
        result = verify(self.record | {'events': exercise(self.record | {'cancel_after': 1})})
        self.assertTrue(result['valid'])
        self.assertEqual(result['installed'], [])

    def test_wrong_reading_is_reported(self):
        # TRAP-44. A valid observed state does not excuse a faulty numerical receipt.
        events = exercise(self.record)
        self.first('applied', events)['rows'][0]['value'] += 1
        result = verify(self.record | {'events': events})
        self.assertFalse(result['valid'])
        self.assertEqual(result['issues'], ['incorrect_route_readings'])

    def test_missing_ack_and_changed_ticks_have_separate_failures(self):
        good = exercise(self.record)
        dispatch = self.first('dispatched', good)
        missing_ack = verify(self.record | {'events': good[:2]})
        self.assertEqual(missing_ack['issues'], ['unfinished_transcript'])
        dispatch['ticks'] -= 1
        with self.assertRaisesRegex(ValueError, 'remaining controls'):
            verify(self.record | {'events': good})

    def test_transcript_cannot_change_an_installed_host_by_renaming_it(self):
        events = exercise(self.record | {'cancel_after': 1})
        altered = deepcopy(events)
        altered[-1]['restores'][0]['host'] = 'arbitrary'
        with self.assertRaisesRegex(ValueError, 'restore must'):
            verify(self.record | {'events': altered})
        self.assertTrue(verify(self.record | {'events': events})['valid'])

    def test_early_commit_cannot_represent_a_complete_cutover(self):
        events = exercise(self.record)
        early = events[0] | {'state': 'committed'}
        with self.assertRaisesRegex(ValueError, 'complete acknowledged installation'):
            verify(self.record | {'events': [events[0], early]})

    def test_refused_history_needs_matching_rack_and_no_later_receipt(self):
        events = [{'state': 'refused', 'rack': self.manifest['rack'], 'installed': []}]
        self.assertTrue(verify(self.record | {'events': events})['valid'])
        next_entry = {'state': 'opened', 'installed': [], 'lease': 'lease-next'}
        with self.assertRaisesRegex(ValueError, 'terminal receipt'):
            verify(self.record | {'events': events+[next_entry]})
        events[0]['rack'] = 'other'
        with self.assertRaisesRegex(ValueError, 'different rack'):
            verify(self.record | {'events': events})

    def test_receipt_cannot_attach_to_a_different_initial_lease(self):
        transcript = exercise(self.record)
        transcript[-1]['lease'] = 'lease-foreign'
        with self.assertRaisesRegex(ValueError, 'different lease'):
            verify(self.record | {'events': transcript})

    def test_ready_requires_pending_wave_to_have_acknowledged(self):
        transcript = exercise(self.record)
        wrong = transcript[1].copy()
        wrong['state'] = 'ready'
        self.assertEqual(transcript[1]['state'], 'dispatched')
        with self.assertRaisesRegex(ValueError, 'complete acknowledged installation'):
            verify(self.record | {'events': transcript[:2]+[wrong]})

    def test_unreported_terminal_failure_has_distinct_reason(self):
        transcript = exercise(self.record)
        end = transcript[0] | {'state': 'expired'}
        verified = verify(self.record | {'events': [transcript[0], end]})
        self.assertFalse(verified['valid'])
        self.assertEqual(verified['issues'], ['expired'])

    def test_duplicate_admission_cannot_restart_an_audit_midstream(self):
        transcript = exercise(self.record)
        with self.assertRaisesRegex(ValueError, 'second admission'):
            verify(self.record | {'events': transcript[:1]+transcript})
