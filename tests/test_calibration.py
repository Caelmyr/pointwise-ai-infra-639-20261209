import unittest

from common import capture, typed
from kernel_rollout.calibration.parity import Parity, bit_indices
from kernel_rollout.calibration.schema import Manifest, fields, integer, name


class TestCalibration(unittest.TestCase):
    def test_normal_schema_preserves_signed_values_and_route_order(self):
        manifest = typed()
        self.assertEqual([row.name for row in manifest.probes], ['head', 'tail'])
        self.assertEqual([slot.name for slot in manifest.slots], ['k0', 'k1', 'k2'])
        self.assertEqual(manifest.probes[0].changes, (100, -200, 100))
        self.assertEqual(manifest.probes[1].changes, (-100, 100, 0))

    def test_slot_order_is_canonical_even_if_wire_object_is_reordered(self):
        raw = capture()
        raw['slots'] = dict(reversed(tuple(raw['slots'].items())))
        self.assertEqual(Manifest.read(raw), typed())

    def test_inclusive_bands(self):
        # TRAP-41. Signed boundary values preserve readiness on each endpoint.
        parity = Parity(typed())
        self.assertTrue(parity.safe(1))
        self.assertEqual(parity.readings(1)[1].value, 200)
        self.assertTrue(parity.safe(2))
        self.assertEqual([row.value for row in parity.readings(2)], [-200, 400])
        self.assertTrue(parity.readings(2)[1].report()['inside'])

    def test_manifest_rejects_invalid_bands_and_unknown_slot(self):
        for key, value in [('high', -201), ('changes', {'foreign': 100}), ('base', True)]:
            raw = capture()
            raw['probes'][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                Manifest.read(raw)

    def test_limits_are_wire_values_not_coercions(self):
        for value in (True, 1.0, '2', -1, 9):
            with self.subTest(value=value), self.assertRaises(ValueError):
                integer(value, 1, 8, 'ticks')
        self.assertEqual(integer(8, 1, 8, 'ticks'), 8)
        self.assertEqual(integer(1, 1, 8, 'ticks'), 1)

    def test_rejects_duplicate_probes_and_missing_required_fields(self):
        raw = capture()
        raw['probes'].append(raw['probes'][0])
        with self.assertRaisesRegex(ValueError, 'unique'):
            Manifest.read(raw)
        del raw['abort']
        with self.assertRaisesRegex(ValueError, 'expected fields'):
            Manifest.read(raw)

    def test_active_mask_is_validated_and_readings_stay_in_manifest_order(self):
        parity = Parity(typed())
        for mask in (-1, 8, 1 << 40):
            with self.subTest(mask=mask), self.assertRaisesRegex(ValueError, 'unknown slot'):
                parity.readings(mask)
        self.assertEqual([row.name for row in parity.readings(5)], ['head', 'tail'])

    def test_index_iterator_handles_sparse_masks(self):
        self.assertEqual(list(bit_indices(0)), [])
        self.assertEqual(list(bit_indices((1 << 13) | (1 << 2) | 1)), [0, 2, 13])

    def test_identifier_policy_handles_suffix_and_unicode(self):
        self.assertEqual(name('head.V3_9', 'identifier'), 'head.V3_9')
        for identifier in ('', 'route\n', '路由', '0head', 'a'*49):
            with self.subTest(identifier=identifier), self.assertRaises(ValueError):
                name(identifier, 'identifier')

    def test_optional_fields_do_not_enable_unknown_fields(self):
        fields({'known': 1, 'optional': 2}, ('known',), ('optional',))
        for row in ({'optional': 2}, {'known': 1,'unknown': 2}, []):
            with self.subTest(row=row), self.assertRaises(ValueError):
                fields(row, ('known',), ('optional',))
