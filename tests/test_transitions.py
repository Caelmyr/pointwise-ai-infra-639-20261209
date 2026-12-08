"""Small complete cross-checks of the independent topology and audit layers."""
import itertools
import unittest

from common import capture, typed
from kernel_rollout.control.playback import exercise
from kernel_rollout.inspection.transcript import verify
from kernel_rollout.planning.policy import AbortPlanner
from kernel_rollout.planning.topology import Topology, Wave


class TestTransitions(unittest.TestCase):
    def test_restore_plans_against_exhaustive_host_permutations(self):
        topology = Topology(typed().slots)
        masks = range(topology.full + 1)
        for selector in range(1 << len(masks)):
            safe = {mask for mask in masks if selector & (1 << mask)}
            search = AbortPlanner(topology, safe.__contains__)
            for current in masks:
                for allotment in (1, 2):
                    feasible = False
                    restorations = list(topology.restore(current))
                    if len(restorations) <= allotment:
                        for itinerary in itertools.permutations(restorations):
                            position = current
                            visited = [position]
                            for _, patch in itinerary:
                                position ^= patch
                                visited.append(position)
                            if set(visited) <= safe:
                                feasible = True
                    actual = search.itinerary(current, allotment)
                    self.assertEqual(actual is not None, feasible,
                                     (selector, current, allotment, actual))

    def test_scatter_outcomes_match_all_permitted_wire_acks(self):
        topology = Topology(typed().slots)
        for mask in range(1, topology.full + 1):
            for unspent in (True, False):
                wave = Wave('scatter', mask, 1)
                full = topology.acknowledgment(wave, None, unspent)
                expected = {full}
                if unspent:
                    for slot in topology.names(mask):
                        expected.add(topology.acknowledgment(wave, slot, unspent))
                self.assertEqual(set(topology.outcomes(wave, unspent)), expected)

    def test_ordinary_histories_cover_each_possible_deferral_and_operator_action(self):
        manifest = capture()
        variants = [None, *manifest['slots']]
        for deferral, stop in itertools.product(variants, (None, 0, 1, 2)):
            with self.subTest(defer=deferral, stop=stop):
                record = {'manifest': manifest, 'defer': deferral, 'cancel_after': stop}
                events = exercise(record)
                terminal = events[-1]
                self.assertIn(terminal['state'], {'canceled', 'committed'})
                if terminal['state'] == 'canceled':
                    self.assertEqual(terminal['installed'], [])
                else:
                    self.assertEqual(terminal['installed'], sorted(manifest['slots']))
                audited = verify({'manifest': manifest, 'events': events})
                self.assertTrue(audited['valid'], audited)

    def test_restore_readings_are_required_on_every_visited_host_snapshot(self):
        manifest = capture()
        events = exercise({'manifest': manifest, 'cancel_after': 1})
        restores = events[-1]['restores']
        self.assertEqual({row['host'] for row in restores}, {'east','west'})
        self.assertTrue(all(row['rows'] for row in restores))
        restores[0]['rows'][0]['value'] += 1
        checked = verify({'manifest': manifest, 'events': events})
        self.assertEqual(checked['issues'], ['incorrect_restore_readings'])
