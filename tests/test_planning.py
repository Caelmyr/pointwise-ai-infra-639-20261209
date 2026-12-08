import unittest

from common import typed
from kernel_rollout.planning.policy import AbortPlanner, RolloutPlanner
from kernel_rollout.planning.topology import Topology, Wave
from kernel_rollout.calibration.parity import Parity


class TestPlanning(unittest.TestCase):
    def setUp(self):
        self.manifest = typed()
        self.topology = Topology(self.manifest.slots)

    def test_forward_never_resends_installed_slot(self):
        waves = list(self.topology.forward(1))
        self.assertTrue(waves)
        self.assertTrue(all(not wave.mask & 1 for wave in waves))
        self.assertIn(Wave('confirm', 6, 2), waves)
        self.assertIn(Wave('scatter', 6, 1), waves)
        self.assertEqual(list(self.topology.forward(7)), [])

    def test_physical_receipt_keeps_credit_on_full_ack(self):
        self.assertEqual(self.topology.acknowledgment(Wave('scatter', 7, 1), None, True), (7, True))
        self.assertEqual(self.topology.acknowledgment(Wave('scatter', 7, 1), 'k1', True), (5, False))

    def test_invalid_deferrals_are_rejected_before_mask_is_used(self):
        for wave, slot, credit in ((Wave('confirm', 6, 2), 'k1', True),
                                    (Wave('scatter', 6, 1), 'k0', True),
                                    (Wave('scatter', 6, 1), 'k2', False)):
            with self.subTest(wave=wave, slot=slot), self.assertRaises(ValueError):
                self.topology.acknowledgment(wave, slot, credit)

    def test_outcome_envelope_keeps_full_ack_and_includes_each_one_missing(self):
        scatter = Wave('scatter', 7, 1)
        self.assertEqual(set(self.topology.outcomes(scatter, True)), {(7, True), (6, False),
                                                                      (5, False), (3, False)})
        self.assertEqual(list(self.topology.outcomes(scatter, False)), [(7, False)])
        self.assertEqual(list(self.topology.outcomes(Wave('confirm', 6, 2), True)), [(6, True)])

    def test_restore_uses_safe_host_order(self):
        # TRAP-42. Removing east first produces the out-of-band mask 6.
        planner = AbortPlanner(self.topology, lambda mask: mask in {0, 1, 7})
        self.assertEqual(planner.itinerary(7, 2), (('west', 6), ('east', 1)))
        self.assertIsNone(planner.itinerary(7, 1))

    def test_abort_rejects_topology_when_all_intermediate_routes_are_unsafe(self):
        planner = AbortPlanner(self.topology, lambda mask: mask in {0, 7})
        self.assertIsNone(planner.itinerary(7, 4))
        self.assertEqual(planner.itinerary(0, 0), ())

    def test_confirm_waves_cover_only_remaining_slots_in_a_host(self):
        self.assertEqual(list(self.topology.host_waves(5)), [Wave('confirm', 1, 2), Wave('confirm', 4, 2)])
        self.assertEqual(list(self.topology.restore(5)), [('east', 1), ('west', 4)])

    def test_planner_restores_every_host_and_respects_empty_window(self):
        planner = RolloutPlanner(self.topology, Parity(self.manifest), 2)
        wave = planner.choose(0, False, 5).wave
        self.assertIsNotNone(wave)
        self.assertTrue(1 <= wave.ticks <= 2)
        self.assertIsNone(planner.choose(0, False, 0))
        self.assertEqual(planner.choose(7, False, 0).nominal_ticks, 0)
