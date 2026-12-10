import unittest

from vectorquay.calibrate.contracts import Scenario, road_scene
from vectorquay.calibrate.service import benchmark, compare, replay, sweep, verify_binary


class TestCalibrate(unittest.TestCase):
    def setUp(self):
        scene, search = road_scene()
        self.input = {'vectors': scene.ingestion(2), 'search': search, 'max_error': 0.01}

    def test_hardware_candidate_matrix(self):
        matrix = compare(self.input)
        rows = matrix['encodings']
        self.assertEqual(rows['i8']['layout']['total_bytes'], 87)
        self.assertEqual(rows['i8x']['layout']['total_bytes'], 107)
        self.assertEqual(rows['f64']['layout']['total_bytes'], 295)
        self.assertTrue(rows['i8x']['recall']['side-view']['same_top'])
        self.assertFalse(rows['i8']['recall']['side-view']['same_top'])
        self.assertEqual(matrix['reference']['side-view']['hits'][0]['key'], 'ridge')

    def test_partition_perturbations_are_invariant(self):
        replayed = replay(53, 61, 8)
        self.assertTrue(replayed['unchanged'])
        self.assertEqual(replayed['size'], 53)
        self.assertEqual(replayed['trials'], 8)
        self.assertEqual(replayed['errors'], [])
        self.assertEqual(replayed['layout']['rows'], 53)

    def test_measured_phases_execute_and_report_memory(self):
        report = benchmark(43, 61, 2)
        self.assertEqual(report['layout']['rows'], 43)
        self.assertEqual(report['passes'], 2)
        self.assertGreater(report['peak_bytes'], 0)
        self.assertEqual(set(report['measured']), {'encode', 'query'})
        for group in report['measured'].values():
            self.assertGreater(group['p95_ms'], 0)
            self.assertGreater(group['per_second'], 0)

    def test_local_seed_interleaving_is_repeatable(self):
        a = Scenario.generator(7, 3, 11)
        b = Scenario.generator(7, 3, 12)
        c = Scenario.generator(7, 3, 11)
        self.assertEqual(a, c)
        self.assertNotEqual(a, b)
        self.assertEqual([len(x) for x in a.ingestion(3)['batches']], [3, 3, 1])

    def test_quantizer_block_sweep_uses_real_ranking(self):
        options = dict(self.input, block_sizes=[1, 8, 16])
        trials = sweep(options)['trials']
        self.assertEqual([trial['block_size'] for trial in trials], [1, 8, 16])
        self.assertTrue(trials[0]['queries'][0]['rank']['same_top'])
        self.assertFalse(trials[-1]['queries'][0]['rank']['same_top'])
        self.assertGreater(trials[0]['bytes'], trials[-1]['bytes'])

    def test_binary_diagnostic_counts_actual_bytes(self):
        report = verify_binary(dict(self.input, encoding='i8x'))
        self.assertTrue(report['kept_layout'])
        self.assertEqual(report['actual_length'], report['reported_length'])
        self.assertEqual(report['actual_length'], 107)
        self.assertEqual(report['layout']['override_count'], 2)

    def test_invalid_calibration_parameters(self):
        for choices in ([], [1] * 21, None, '16'):
            with self.subTest(choices=choices), self.assertRaises(ValueError):
                sweep(dict(self.input, block_sizes=choices))
        with self.assertRaises(ValueError):
            compare(dict(self.input, encodings=['float128']))
