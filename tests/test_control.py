import unittest
from io import StringIO

from common import capture
from kernel_rollout.__main__ import serve
from kernel_rollout.control.playback import exercise
from kernel_rollout.control.receipts import decode
from kernel_rollout.control.session import Desk


class TestControl(unittest.TestCase):
    def setUp(self):
        self.desk = Desk()
        self.request = {'op': 'open', 'manifest': capture()}

    def advance(self):
        live = self.desk.handle({'op': 'dispatch'})
        self.assertEqual(live['state'], 'dispatched')
        acknowledgment = {'op': 'ack', 'wave': live['wave']}
        return acknowledgment, self.desk.handle(acknowledgment)

    def test_duplicate_dispatch_and_ack_are_idempotent(self):
        opened = self.desk.handle(self.request)
        wave = self.desk.handle({'op': 'dispatch'})
        self.assertEqual(self.desk.handle({'op': 'dispatch'}), wave)
        ack, result = self.advance()
        self.assertEqual(self.desk.handle(ack), result)
        self.assertEqual(result['ticks'], opened['ticks'] - wave['cost'])
        with self.assertRaisesRegex(ValueError, 'conflicting'):
            self.desk.handle(ack | {'deferred': wave['slots'][0]})

    def test_stale_ack_for_reopened_manifest_is_rejected(self):
        # TRAP-43. Rack bytes and wave payload can be identical across leases.
        first = self.desk.handle(self.request)
        stale, _ = self.advance()
        self.desk.handle({'op': 'cancel'})
        second = self.desk.handle(self.request)
        self.assertNotEqual(first['lease'], second['lease'])
        live = self.desk.handle({'op': 'dispatch'})
        with self.assertRaisesRegex(ValueError, 'pending wave'):
            self.desk.handle(stale)
        self.assertEqual(self.desk.handle({'op': 'dispatch'}), live)
        self.assertEqual(self.desk.handle({'op': 'ack', 'wave': live['wave']})['state'], 'applied')

    def test_cancel_and_commit_require_an_actual_ack(self):
        self.desk.handle(self.request)
        wave = self.desk.handle({'op': 'dispatch'})
        for verb in ('cancel', 'commit'):
            with self.subTest(verb=verb), self.assertRaises(ValueError):
                self.desk.handle({'op': verb})
        self.assertEqual(self.desk.handle({'op': 'status'})['state'], 'waiting_ack')
        self.assertEqual(self.desk.handle({'op': 'dispatch'}), wave)

    def test_wrong_ack_does_not_spend_ticks_or_deferral(self):
        self.desk.handle(self.request)
        live = self.desk.handle({'op': 'dispatch'})
        with self.assertRaisesRegex(ValueError, 'outside'):
            self.desk.handle({'op': 'ack', 'wave': live['wave'], 'deferred': 'foreign'})
        snapshot = self.desk.handle({'op': 'status'})
        self.assertTrue(snapshot['deferral_available'])
        self.assertEqual(snapshot['ticks'], live['ticks'])
        self.assertEqual(snapshot['installed'], [])
        self.assertEqual(self.desk.handle({'op': 'dispatch'}), live)

    def test_cancel_is_repeatable_and_keeps_a_terminal_receipt(self):
        self.desk.handle(self.request)
        self.advance()
        receipt = self.desk.handle({'op': 'cancel'})
        self.assertEqual(receipt['installed'], [])
        self.assertGreaterEqual(len(receipt['restores']), 1)
        self.assertEqual(self.desk.handle({'op': 'cancel'}), receipt)
        self.assertEqual(self.desk.handle({'op': 'status'}), receipt)
        with self.assertRaisesRegex(ValueError, 'canceled'):
            self.desk.handle({'op': 'commit'})

    def test_no_dirty_slot_on_terminal_cancel_at_open(self):
        result = exercise({'manifest': capture(), 'cancel_after': 0})
        self.assertEqual([row['state'] for row in result], ['opened', 'canceled'])
        self.assertEqual(result[-1]['restores'], [])

    def test_playback_uses_real_commit_handler(self):
        result = exercise({'manifest': capture()})
        self.assertEqual([row['state'] for row in result][0], 'opened')
        self.assertEqual([row['state'] for row in result][-2:], ['ready','committed'])
        self.assertEqual(result[-1]['installed'], ['k0','k1','k2'])

    def test_line_errors_and_unexpected_keys_do_not_interrupt_session(self):
        source = StringIO('{"op":"status","op":"open"}\n{"op":"status","o":0}\n{"op":"status"}\n')
        sink = StringIO()
        serve(source, sink, 'session')
        rows = [decode(line) for line in sink.getvalue().splitlines()]
        self.assertEqual([row['state'] for row in rows], ['invalid', 'invalid', 'idle'])
        self.assertEqual([row['line'] for row in rows[:-1]], [1,2])

    def test_refused_open_does_not_reopen_a_terminated_lease(self):
        previous = self.desk.handle(self.request)
        self.desk.handle({'op': 'cancel'})
        impossible = capture('blocked')
        impossible['probes'][0]['base'] = 201
        declined = self.desk.handle({'op': 'open', 'manifest': impossible})
        self.assertEqual(declined, {'state': 'refused', 'rack': 'blocked', 'installed': []})
        self.assertEqual(self.desk.handle({'op': 'status'})['lease'], previous['lease'])
