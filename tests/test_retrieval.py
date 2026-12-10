import unittest

from vectorquay.calibrate.contracts import Scenario, road_scene
from vectorquay.codec.service import compile_edition
from vectorquay.retrieval.service import compare_ranks, explain, margin_report, overlap_profile, rank, reconstruction_report
from vectorquay.samples.contracts import Vector


class TestRetrieval(unittest.TestCase):
    def setUp(self):
        source, self.search = road_scene()
        self.batch = source.ingestion(2)
        self.exact = compile_edition({'vectors': self.batch, 'encoding': 'f64'})
        self.small = compile_edition({'vectors': self.batch, 'encoding': 'i8'})

    def test_candidate_and_exact_rank_disagree(self):
        left = rank(self.exact, self.search)
        right = rank(self.small, self.search)
        outcome = compare_ranks(left, right)['side-view']
        self.assertEqual(outcome, {'expected_top': 'ridge', 'actual_top': 'bridge', 'same_top': False, 'retained': 2})
        self.assertEqual(left['side-view']['hits'][0], {'key': 'ridge', 'score': 3.0, 'overlap': 1})
        self.assertEqual(right['side-view']['hits'][0]['score'], 0.0)

    def test_tie_break_is_stable_in_reordered_batches(self):
        expected = ['bridge', 'ridge']
        for physical in [[self.batch['batches'][0]], [self.batch['batches'][0][::-1]]]:
            with self.subTest(physical=physical):
                data = dict(self.batch, batches=physical)
                edition = compile_edition({'vectors': data, 'encoding': 'i8'})
                found = rank(edition, self.search)['side-view']['hits']
                self.assertEqual([hit['key'] for hit in found], expected)

    def test_explanation_uses_intersecting_dimensions(self):
        result = explain(self.exact, self.search, 'ridge')[0]
        self.assertEqual(result['query'], 'side-view')
        self.assertEqual(result['score'], 3.0)
        self.assertEqual(result['terms'], [{'coordinate': 1, 'query': 1.0, 'document': 3.0, 'contribution': 3.0}])
        self.assertTrue(result['eligible'])
        with self.assertRaises(KeyError):
            explain(self.exact, self.search, 'unknown')

    def test_overlaps_and_width_errors(self):
        report = overlap_profile(self.exact, self.search)
        self.assertEqual(report, [{'query': 'side-view', 'by_overlap': [[1, 2]]}])
        strict = dict(self.search, overlap=2)
        self.assertEqual(rank(self.exact, strict)['side-view'], {'status': 'no-overlap', 'hits': []})
        different = Scenario((Vector('bad', (1.0,), (True,)),), 1).ingestion(1)
        with self.assertRaisesRegex(ValueError, 'widths differ'):
            rank(self.exact, {'queries': different})

    def test_reconstructed_error_of_losing_dimension(self):
        errors = reconstruction_report(self.small, self.batch)
        self.assertEqual([row['key'] for row in errors], ['bridge', 'ridge'])
        self.assertEqual([row['absolute_max'] for row in errors], [2, 3])
        self.assertGreater(errors[0]['direction'], 0.99)
        exact = reconstruction_report(self.exact, self.batch)
        self.assertEqual([row['l2'] for row in exact], [0.0, 0.0])

    def test_margin_distinguishes_tie_from_win(self):
        comparison = margin_report(rank(self.exact, self.search), rank(self.small, self.search))
        self.assertEqual(comparison[0]['reference_margin'], 1)
        self.assertEqual(comparison[0]['candidate_margin'], 0)
        self.assertFalse(comparison[0]['rank']['same_top'])
        self.assertEqual(comparison[0]['query'], 'side-view')

    def test_empty_query_produces_explicit_no_overlap(self):
        query = Scenario((Vector('clear', (0.0,) * 16, (False,) * 16),), 16)
        payload = {'queries': query.ingestion(2), 'limit': 2}
        self.assertEqual(rank(self.exact, payload)['clear']['status'], 'no-overlap')
        self.assertEqual(overlap_profile(self.exact, payload)[0]['by_overlap'], [[0, 2]])
