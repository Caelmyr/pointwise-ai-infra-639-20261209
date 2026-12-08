import unittest
from io import StringIO

from kernel_rollout.__main__ import serve
from kernel_rollout.control.receipts import canonical, decode, token
from kernel_rollout.control.wire import MAX_LINE, parsed, records, send


class TestWire(unittest.TestCase):
    def test_oversized_physical_record_drains_exactly_one_line(self):
        raw = StringIO('x' * (MAX_LINE*3) + '\n{"op":"status"}\n')
        wire = list(records(raw))
        self.assertEqual(len(wire), 2)
        self.assertIsNone(wire[0])
        self.assertEqual(parsed(wire[1]), {'op': 'status'})

    def test_octet_budget_is_enforced_with_multibyte_input(self):
        oversized = '"' + '网' * (MAX_LINE//3) + '"\n'
        self.assertLess(len(oversized), MAX_LINE)
        self.assertEqual(list(records(StringIO(oversized))), [None])

    def test_explicit_byte_cap_at_eof_can_still_be_a_valid_json_record(self):
        wire = ' ' * (MAX_LINE-2) + '{}'
        self.assertEqual(parsed(next(records(StringIO(wire)))), {})
        with self.assertRaisesRegex(ValueError, '128 KiB'):
            parsed(next(records(StringIO(wire+' '))))

    def test_record_recovery_keeps_physical_line_numbers(self):
        raw = StringIO('x'*(MAX_LINE*2) + '\n{"op":1}\n{"op":"status"}\n')
        sink = StringIO()
        serve(raw, sink, 'session')
        out = [decode(line) for line in sink.getvalue().splitlines()]
        self.assertEqual(out[0]['line'], 1)
        self.assertEqual(out[1]['line'], 2)
        self.assertEqual(out[2], {'installed': [], 'state': 'idle'})

    def test_nonfinite_values_and_nested_duplicate_keys_cannot_enter_a_lease(self):
        for contaminated in ('{"probe":NaN}', '{"probe":Infinity}',
                             '{"probe":{"a":0,"a":5}}'):
            with self.subTest(contaminated=contaminated), self.assertRaises(ValueError):
                decode(contaminated)

    def test_token_is_independent_of_wire_key_order_but_scopes_generation(self):
        one = {'id':'rack','range':[-1, 1]}
        two = {'range':[-1, 1],'id':'rack'}
        self.assertEqual(token('lease', one, 1), token('lease', two, 1))
        self.assertNotEqual(token('lease', one, 1), token('lease', two, 2))

    def test_receipt_is_flushed_for_live_use(self):
        class Sink(StringIO):
            flushed = False

            def flush(self):
                self.flushed = True

        sink = Sink()
        report = {'ticks': 3,'installed':['ka']}
        send(sink, report, immediate=True)
        self.assertTrue(sink.flushed)
        self.assertEqual(sink.getvalue(), canonical(report)+'\n')

    def test_invalid_utf8_aborts_one_record(self):
        raw = StringIO('{"op":"status","x":"\udcff"}\n{"op":"status"}\n')
        sink = StringIO()
        serve(raw, sink, 'session')
        first, second = [decode(line) for line in sink.getvalue().splitlines()]
        self.assertEqual(first['error'], 'record is not valid UTF-8')
        self.assertEqual(second, {'installed': [], 'state': 'idle'})
