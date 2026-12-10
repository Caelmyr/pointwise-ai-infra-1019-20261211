from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from vectorquay.calibrate.contracts import road_scene
from vectorquay.catalog.service import Index
from vectorquay.codec.service import read_wire


class TestCatalog(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(':memory:')
        self.addCleanup(self.connection.close)
        self.index = Index(self.connection)
        self.scene, _ = road_scene()
        self.payload = {'family': 'alpine-road', 'vectors': self.scene.ingestion(1), 'encoding': 'i8x', 'max_error': 0.01}

    def test_archive_keeps_immutable_binary_revisions(self):
        first = self.index.publish(self.payload)
        second = self.index.publish(dict(self.payload, encoding='f64'))
        self.assertEqual(first['version']['revision'], 1)
        self.assertEqual(second['version']['revision'], 2)
        self.assertEqual(self.index.get('alpine-road', 1).document(), first['version'])
        self.assertEqual(self.index.get('alpine-road').document(), second['version'])
        self.assertEqual(self.index.families(), {'alpine-road': 2})
        stored = self.connection.execute('SELECT typeof(document) FROM index_edition ORDER BY revision').fetchall()
        self.assertEqual(stored, [('blob',), ('blob',)])

    def test_byte_roundtrip_and_version_layouts(self):
        start = self.index.publish(self.payload)
        output = self.index.export('alpine-road', 1)
        self.assertEqual(output['bytes'], 107)
        self.assertEqual(read_wire(bytes.fromhex(output['data'])).encoding, 'i8x')
        confirmation = self.index.reconstruct('alpine-road', 1, output['data'])
        self.assertTrue(confirmation['matches'])
        self.assertEqual(confirmation['actual']['total_bytes'], 107)
        self.assertEqual(self.index.inspect_editions('alpine-road', 4)[0]['checksum'], start['version']['checksum'])

    def test_equal_content_different_revisions(self):
        first = self.index.publish(self.payload)
        second = self.index.publish(dict(self.payload, vectors=self.scene.ingestion(2, 2)))
        self.assertEqual(first['version']['checksum'], second['version']['checksum'])
        self.assertNotEqual(first['version']['revision'], second['version']['revision'])
        report = self.index.compare_versions('alpine-road', 1, 2)
        self.assertTrue(report['same_content'])
        self.assertEqual(report['bytes_change'], 0)

    def test_version_persists_after_reopen(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'index.db'
            with closing(sqlite3.connect(path)) as connection:
                written = Index(connection).publish(self.payload)
            with closing(sqlite3.connect(path)) as connection:
                restored = Index(connection).get('alpine-road', 1)
                self.assertEqual(restored.document(), written['version'])
                self.assertEqual(len(restored.edition.records), 2)

    def test_corrupt_checksum_is_rejected(self):
        self.index.publish(self.payload)
        self.connection.execute('UPDATE index_edition SET checksum=?', ('bad',))
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            self.index.get('alpine-road')
        self.assertEqual(self.index.families(), {'alpine-road': 1})

    def test_family_operation_and_limit(self):
        self.index.publish(self.payload)
        self.index.publish(dict(self.payload, family='city-road'))
        self.index.publish(dict(self.payload, max_error=3.0))
        self.assertEqual(self.index.families(), {'alpine-road': 2, 'city-road': 1})
        self.assertEqual([item['revision'] for item in self.index.history('alpine-road', 1)], [2])
        self.assertEqual(self.index.get('city-road').number, 1)
        with self.assertRaises(KeyError):
            self.index.get('city-road', 2)

    def test_edition_cannot_publish_missing_corpus(self):
        with self.assertRaisesRegex(ValueError, 'empty index'):
            self.index.publish(dict(self.payload, vectors={'width': 16, 'batches': []}))
        self.assertEqual(self.index.families(), {})
        self.assertEqual(self.index.publish(self.payload)['version']['revision'], 1)
