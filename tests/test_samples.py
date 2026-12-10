import unittest

from vectorquay.calibrate.contracts import road_scene
from vectorquay.samples.contracts import Vector
from vectorquay.samples.normalize import encode_row, parse_row
from vectorquay.samples.service import batch_profile, column_statistics, diff_batches, effective_vectors, materialize, read_batch


class TestSamples(unittest.TestCase):
    def setUp(self):
        self.scene, self.search = road_scene()
        self.source = self.scene.ingestion(1)

    def test_noncontiguous_copy_ignores_masked_payload(self):
        vector = Vector('curve', (3.0, 0.0, -4.0), (True, False, True))
        encoded = encode_row(vector, 3, 4)
        self.assertEqual(encoded['offset'], 2)
        self.assertEqual(encoded['stride'], 3)
        for slot, label in enumerate(encoded['valid']):
            if label == '0':
                encoded['values'][slot] = ['bad', {'poison': None}]
        normalized = parse_row(encoded, 3)
        self.assertEqual(normalized, vector)
        self.assertEqual(normalized.values[1], 0)

    def test_loss_of_outlier_is_mask_change(self):
        muted, _ = road_scene(mask=True)
        hidden = muted.ingestion(2, 2)
        result = diff_batches(self.source, hidden)
        self.assertEqual(result['gained'], [])
        self.assertEqual(result['lost'], [])
        self.assertEqual(result['updated']['bridge'], {'added': [], 'changed': [], 'removed': [0]})
        self.assertEqual(result['updated']['ridge']['removed'], [0])
        _, rows = read_batch(hidden)
        self.assertEqual([row.values[0] for row in rows], [0.0, 0.0])

    def test_duplicate_transport_row_and_conflict(self):
        initial = self.source['batches'][0][0]
        same = encode_row(self.scene.rows[0], 2, 1)
        payload = {'width': 16, 'batches': [[initial], [same]]}
        self.assertEqual(batch_profile(payload)['unique_vectors'], 1)
        same['values'][0] = initial['values'][1] + 1
        with self.assertRaisesRegex(ValueError, 'conflicting vector'):
            read_batch(payload)

    def test_column_profile_distinguishes_zero_and_blank(self):
        masked, _ = road_scene(mask=True)
        columns = column_statistics(masked.ingestion(1))['columns']
        self.assertEqual(columns[0]['valid'], 0)
        self.assertEqual(columns[0]['masked'], 2)
        self.assertIsNone(columns[0]['range'])
        self.assertEqual(columns[1]['range'], [2.0, 3.0])
        self.assertEqual(columns[1]['mean'], 2.5)
        self.assertEqual(columns[15]['nonzero'], 0)
        self.assertEqual(columns[15]['valid'], 2)

    def test_stable_canonical_vectors_and_digest(self):
        variants = [self.scene.ingestion(2, 1), self.scene.ingestion(1, 2)]
        decoded = [effective_vectors(candidate) for candidate in variants]
        self.assertEqual(decoded[0], decoded[1])
        self.assertEqual([row['key'] for row in decoded[0]['batches'][0]], ['bridge', 'ridge'])
        self.assertEqual(materialize(variants[0]), materialize(variants[1]))
        self.assertEqual(materialize(variants[0])['missing_entries'], 0)

    def test_empty_and_all_masked_profiles_are_distinct(self):
        none = batch_profile({'width': 3, 'batches': []})
        masked = Vector('unknown', (0.0, 0.0, 0.0), (False,) * 3)
        report = batch_profile({'width': 3, 'batches': [[encode_row(masked, 1, 0)]]})
        self.assertEqual(none['unique_vectors'], 0)
        self.assertEqual(report['unique_vectors'], 1)
        self.assertEqual(report['all_masked'], ['unknown'])
        self.assertEqual(report['active_coordinates'], 0)

    def test_invalid_layout_is_rejected(self):
        record = self.source['batches'][0][0]
        for patch in ({'stride': 0}, {'offset': 18}, {'valid': ''}, {'key': 'wrong key'}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                parse_row(dict(record, **patch), 16)
        poison = dict(record, values=list(record['values']))
        poison['values'][1] = float('inf')
        with self.assertRaises(ValueError):
            parse_row(poison, 16)
