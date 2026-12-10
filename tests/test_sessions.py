import sqlite3
import unittest

from vectorquay.calibrate.contracts import road_scene
from vectorquay.catalog.service import Index
from vectorquay.sessions.contracts import can_read, protocol
from vectorquay.sessions.service import Readers


class TestSessions(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(':memory:')
        self.addCleanup(self.connection.close)
        self.index = Index(self.connection)
        self.readers = Readers(self.connection, self.index)
        scenario, self.search = road_scene()
        self.page = {'family': 'road', 'encoding': 'i8x', 'vectors': scenario.ingestion(1), 'max_error': 0.01}

    def publish(self, encoding):
        return self.index.publish(dict(self.page, encoding=encoding))

    def test_client_protocol_matrix(self):
        self.assertTrue(can_read('edge-v1', 'i8'))
        self.assertTrue(can_read('edge-v1', 'f64'))
        self.assertFalse(can_read('edge-v1', 'i8x'))
        self.assertTrue(can_read('edge-v2', 'i8x'))
        with self.assertRaisesRegex(ValueError, 'client must'):
            protocol('decoder-v9')

    def test_small_new_page_has_distinct_preflight_availability(self):
        self.publish('i8x')
        fast = self.readers.preflight({'family': 'road', 'budget': 112, 'client': 'edge-v2'})
        legacy = self.readers.preflight({'family': 'road', 'budget': 112, 'client': 'edge-v1'})
        self.assertEqual(fast['needed_bytes'], 107)
        self.assertEqual(fast['remaining_bytes'], 5)
        self.assertTrue(fast['resident'])
        self.assertFalse(legacy['can_decode'])
        self.assertFalse(legacy['resident'])
        with self.assertRaisesRegex(ValueError, 'supported'):
            self.readers.issue({'family': 'road', 'client': 'edge-v1'})

    def test_session_reads_normal_current_edition(self):
        self.publish('f64')
        handle = self.readers.issue({'family': 'road', 'client': 'edge-v1'})
        stored = self.readers.read({'handle': handle['handle'], 'search': self.search})
        self.assertEqual(stored['session'], handle)
        self.assertEqual(stored['read_revision'], 1)
        self.assertEqual(stored['results']['side-view']['hits'][0]['key'], 'ridge')

    def test_closed_lease_disappears_from_report(self):
        self.publish('i8x')
        data = {'family': 'road', 'client': 'edge-v2'}
        first = self.readers.issue(data)
        second = self.readers.issue(data)
        self.assertNotEqual(first['handle'], second['handle'])
        self.assertEqual(self.readers.inspect('road', 112)['sessions'][0]['handles'], 2)
        self.assertTrue(self.readers.close(first['handle'])['closed'])
        self.assertFalse(self.readers.close(first['handle'])['closed'])
        self.assertEqual(self.readers.inspect('road', 112)['sessions'][0]['handles'], 1)
        with self.assertRaises(KeyError):
            self.readers.read({'handle': first['handle'], 'search': self.search})

    def test_version_query_uses_explicit_revision(self):
        self.publish('i8')
        self.publish('i8x')
        payload = {'family': 'road', 'client': 'edge-v1', 'search': self.search, 'revision': 1}
        result = self.readers.version_query(payload)
        self.assertEqual(result['version']['revision'], 1)
        self.assertEqual(result['results']['side-view']['hits'][0]['key'], 'bridge')
        with self.assertRaisesRegex(ValueError, 'incompatible'):
            self.readers.version_query(dict(payload, revision=2))

    def test_unmoved_session_audit_matches(self):
        current = self.publish('f64')
        lease = self.readers.issue({'family': 'road', 'client': 'edge-v2'})
        name = lease['handle']
        result = self.readers.lookup_many([name, name])
        self.assertEqual(list(result), [name])
        self.assertEqual(result[name]['issued_hash'], current['version']['checksum'])
        self.assertTrue(result[name]['same_content'])
        self.assertTrue(result[name]['resolver_compatible'])

    def test_full_precision_remains_readable_when_over_budget(self):
        self.publish('f64')
        requirement = self.readers.inspect('road', 112)
        self.assertFalse(requirement['fits'])
        self.assertEqual(requirement['required_bytes'], 295)
        self.assertEqual(requirement['readable_clients'], ['edge-v1', 'edge-v2'])
