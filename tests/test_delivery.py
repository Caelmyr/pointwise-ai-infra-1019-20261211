import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from vectorquay.bridge.application import Quay

FIXTURES = Path(__file__).resolve().parent.parent / 'fixtures'


def load_fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding='utf-8'))


def layouts_of(body):
    """Same physical payload under row-at-a-time, batched, reversed and strided layouts."""
    variants = {}
    rows = [row for group in body['vectors']['batches'] for row in group]
    variants['single'] = {'width': 16, 'batches': [[row] for row in rows]}
    variants['batched'] = {'width': 16, 'batches': [rows]}
    variants['reversed'] = {'width': 16, 'batches': [rows[::-1]]}
    strided = []
    for row in rows:
        moved = dict(row)
        moved['stride'] = 2
        moved['offset'] = 2
        cells = [None] * (2 + 2 * 16 + 2)
        bits = ['0'] * len(cells)
        for logical in range(16):
            source = row['offset'] + logical * row['stride']
            physical = 2 + logical * 2
            cells[physical] = row['values'][source]
            bits[physical] = row['valid'][source]
        moved['values'] = cells
        moved['valid'] = ''.join(bits)
        strided.append(moved)
    variants['strided'] = {'width': 16, 'batches': [strided]}
    return variants


class TestCalibrationVariants(unittest.TestCase):
    def assert_tops(self, body, expected):
        from vectorquay.calibrate.service import compare

        for label, vectors in layouts_of(body).items():
            with self.subTest(fixture=body['family'], layout=label):
                report = compare({
                    'vectors': vectors,
                    'search': body['search'],
                    'block_size': 16,
                    'max_error': 0.01,
                })
                tops = {enc: part['results']['side-view']['hits'][0]['key']
                        for enc, part in report['encodings'].items()}
                self.assertEqual(tops, expected)

    def test_outlier_layouts_keep_quantizer_and_correction_distinct(self):
        self.assert_tops(load_fixture('outlier.json'),
                         {'f64': 'ridge', 'i8': 'bridge', 'i8x': 'ridge'})

    def test_masked_outlier_layouts_recover_ridge_under_int8(self):
        self.assert_tops(load_fixture('masked-outlier.json'),
                         {'f64': 'ridge', 'i8': 'ridge', 'i8x': 'ridge'})

    def test_same_payload_distinct_masks_emit_distinct_pages(self):
        from vectorquay.codec.service import compile_edition, inspect

        for label, vectors in layouts_of(load_fixture('outlier.json')).items():
            with self.subTest(layout=label):
                page = compile_edition({'vectors': vectors, 'encoding': 'i8x',
                                        'block_size': 16, 'max_error': 0.01})
                masked = compile_edition({'vectors': layouts_of(load_fixture('masked-outlier.json'))[label],
                                          'encoding': 'i8x', 'block_size': 16, 'max_error': 0.01})
                self.assertEqual(inspect(page)['override_count'], 2)
                self.assertEqual(inspect(masked)['override_count'], 0)
                self.assertNotEqual(inspect(page)['total_bytes'], inspect(masked)['total_bytes'])

    def test_layouts_canonicalize_to_identical_packed_bytes(self):
        from vectorquay.codec.service import compile_edition, wire_bytes

        packed = set()
        for vectors in layouts_of(load_fixture('outlier.json')).values():
            page = compile_edition({'vectors': vectors, 'encoding': 'i8x',
                                    'block_size': 16, 'max_error': 0.01})
            packed.add(wire_bytes(page))
        self.assertEqual(len(packed), 1)


class TestDelivery(unittest.TestCase):
    def setUp(self):
        self.work = TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.path = Path(self.work.name) / 'quay.db'
        self.quay = Quay(self.path)
        self.outlier = load_fixture('outlier.json')
        self.masked = load_fixture('masked-outlier.json')
        self.search = self.outlier['search']

    def call(self, method, url, payload=None, expected=200):
        code, response = self.quay.dispatch(method, url, payload or {})
        self.assertEqual(code, expected, response)
        return response

    def publish(self, body, encoding):
        return self.call('POST', '/publish', dict(body, family='roadside', encoding=encoding))

    def test_full_delivery_flow_with_budget_and_protocol_routing(self):
        legacy = self.publish(self.outlier, 'i8')
        self.assertEqual(legacy['bytes'], 87)
        corrected = self.publish(self.outlier, 'i8x')
        self.assertEqual(corrected['bytes'], 107)

        # Only edge-v2 can take the calibrated page into the 112-byte residency.
        delivered = self.call('POST', '/deliver',
                              {'family': 'roadside', 'client': 'edge-v2', 'budget': 112})
        self.assertTrue(delivered['resident'])
        self.assertEqual(delivered['version']['revision'], 2)
        self.assertEqual(delivered['page_bytes'], 107)
        self.assertEqual(delivered['used_bytes'], 107)
        self.assertEqual(delivered['remaining_bytes'], 5)

        # edge-v1 cannot decode i8x: residency is refused, but its read path
        # keeps resolving the retained revision-1 page through the disk index.
        rejected = self.call('POST', '/deliver',
                             {'family': 'roadside', 'client': 'edge-v1', 'budget': 112}, expected=422)
        self.assertIn('incompatible', rejected['message'])
        legacy_lease = self.call('POST', '/lease',
                                 {'family': 'roadside', 'client': 'edge-v1'})
        self.assertEqual(legacy_lease['issued_revision'], 1)

        resident = self.call('GET', '/resident?family=roadside&budget=112')
        self.assertEqual(resident['used_bytes'], 107)
        self.assertEqual(resident['remaining_bytes'], 5)
        self.assertEqual(resident['resident_pages'],
                         [{'client': 'edge-v2', 'revision': 2, 'bytes': 107, 'budget_bytes': 112}])
        by_revision = {row['revision']: row for row in resident['revisions']}
        self.assertEqual(by_revision[1]['state'], 'retained')
        self.assertEqual(by_revision[1]['client_views']['edge-v1'], 'retained')
        self.assertEqual(by_revision[1]['client_views']['edge-v2'], 'retained')
        self.assertEqual(by_revision[2]['state'], 'resident')
        self.assertEqual(by_revision[2]['resident_for'], ['edge-v2'])
        self.assertEqual(by_revision[2]['client_views']['edge-v1'], 'unsupported')

        # v2 reads the resident corrected page; v1 falls back to the retained disk page.
        v2 = self.call('POST', '/for-device',
                       {'family': 'roadside', 'client': 'edge-v2', 'search': self.search})
        self.assertEqual(v2['source'], 'resident')
        self.assertEqual(v2['version']['revision'], 2)
        self.assertEqual(v2['results']['side-view']['hits'][0]['key'], 'ridge')
        self.assertEqual(v2['residency']['used_bytes'], 107)
        v1 = self.call('POST', '/for-device',
                       {'family': 'roadside', 'client': 'edge-v1', 'search': self.search})
        self.assertEqual(v1['source'], 'disk')
        self.assertEqual(v1['version']['revision'], 1)
        self.assertEqual(v1['results']['side-view']['hits'][0]['key'], 'bridge')
        self.assertFalse(v1['residency']['resident'])

    def test_mask_change_produces_distinct_effective_range_and_page(self):
        first = self.publish(self.outlier, 'i8x')
        second = self.publish(self.masked, 'i8x')
        self.assertNotEqual(first['version']['checksum'], second['version']['checksum'])
        self.assertEqual(first['bytes'], 107)
        self.assertEqual(second['bytes'], 87)
        bad = self.call('POST', '/candidates', dict(self.outlier))
        good = self.call('POST', '/candidates', dict(self.masked))
        self.assertEqual(bad['encodings']['i8']['recall']['side-view']['actual_top'], 'bridge')
        self.assertEqual(good['encodings']['i8']['recall']['side-view']['actual_top'], 'ridge')

    def test_residency_budget_rejects_oversized_page_but_keeps_disk_queries(self):
        self.publish(self.outlier, 'f64')
        blocked = self.call('POST', '/deliver',
                            {'family': 'roadside', 'client': 'edge-v2', 'budget': 112}, expected=422)
        self.assertIn('112', blocked['message'])
        query = self.call('POST', '/query',
                          {'family': 'roadside', 'search': self.search})
        self.assertEqual(query['side-view']['hits'][0]['key'], 'ridge')
        resident = self.call('GET', '/resident?family=roadside&budget=112')
        self.assertEqual(resident['used_bytes'], 0)
        self.assertEqual(resident['revisions'][0]['state'], 'disk-only')

    def test_delivery_is_idempotent_and_does_not_double_charge(self):
        self.publish(self.outlier, 'i8x')
        first = self.call('POST', '/deliver',
                          {'family': 'roadside', 'client': 'edge-v2', 'budget': 112})
        second = self.call('POST', '/deliver',
                           {'family': 'roadside', 'client': 'edge-v2', 'budget': 112})
        self.assertTrue(second['already_resident'])
        self.assertEqual(second['used_bytes'], first['used_bytes'])

    def test_handles_pin_revisions_across_restart_and_new_publications(self):
        legacy = self.publish(self.outlier, 'i8')
        old_lease = self.call('POST', '/lease',
                              {'family': 'roadside', 'client': 'edge-v1'})
        self.assertEqual(old_lease['issued_revision'], legacy['version']['revision'])

        corrected = self.publish(self.outlier, 'i8x')
        self.call('POST', '/deliver',
                  {'family': 'roadside', 'client': 'edge-v2', 'budget': 112})

        # Restart: reopen the same store through a fresh service instance.
        restarted = Quay(self.path)

        old_read = restarted.dispatch('POST', '/read', {
            'handle': old_lease['handle'], 'search': self.search})[1]
        self.assertEqual(old_read['read_revision'], 1)
        self.assertEqual(old_read['version']['revision'], 1)
        self.assertEqual(old_read['version']['checksum'], legacy['version']['checksum'])
        self.assertEqual(old_read['results']['side-view']['hits'][0]['key'], 'bridge')

        new_lease = restarted.dispatch('POST', '/lease',
                                       {'family': 'roadside', 'client': 'edge-v2'})[1]
        self.assertEqual(new_lease['issued_revision'], corrected['version']['revision'])
        new_read = restarted.dispatch('POST', '/read', {
            'handle': new_lease['handle'], 'search': self.search})[1]
        self.assertEqual(new_read['read_revision'], 2)
        self.assertEqual(new_read['residency']['resident'], True)
        self.assertEqual(new_read['results']['side-view']['hits'][0]['key'], 'ridge')

        # Closed handles never read again; the old session never moved to the new page.
        self.assertEqual(restarted.dispatch('POST', '/close',
                                            {'handle': old_lease['handle']})[1]['closed'], True)
        self.assertEqual(restarted.dispatch('POST', '/read', {
            'handle': old_lease['handle'], 'search': self.search})[0], 404)
        audit = restarted.dispatch('GET', f"/lease?handle={new_lease['handle']}", {})[1]
        self.assertEqual(audit['session']['issued_revision'], 2)

    def test_explicit_revision_lease_and_queries_remain_supported(self):
        self.publish(self.outlier, 'i8')
        self.publish(self.outlier, 'i8x')
        lease = self.call('POST', '/lease',
                          {'family': 'roadside', 'client': 'edge-v1', 'revision': 1})
        self.assertEqual(lease['issued_revision'], 1)
        read = self.call('POST', '/read', {'handle': lease['handle'], 'search': self.search})
        self.assertEqual(read['read_revision'], 1)
        legacy = self.call('POST', '/for-device',
                           {'family': 'roadside', 'client': 'edge-v1',
                            'revision': 1, 'search': self.search})
        self.assertEqual(legacy['source'], 'disk')
        self.assertEqual(legacy['results']['side-view']['hits'][0]['key'], 'bridge')

    def test_legacy_store_without_residency_table_migrates_and_keeps_routes(self):
        import sqlite3

        legacy = Path(self.work.name) / 'legacy.db'
        database = sqlite3.connect(legacy)
        database.execute('''CREATE TABLE leases (
            key TEXT PRIMARY KEY, family TEXT NOT NULL, client TEXT NOT NULL,
            issued INTEGER NOT NULL, closed INTEGER NOT NULL DEFAULT 0) WITHOUT ROWID''')
        database.commit()
        database.close()

        migrated = Quay(legacy)
        routes = migrated.dispatch('GET', '/routes', {})[1]
        self.assertIn('POST /deliver', routes)
        published = migrated.dispatch('POST', '/publish',
                                      dict(self.outlier, family='roadside', encoding='i8x'))[1]
        delivery = migrated.dispatch('POST', '/deliver',
                                     {'family': 'roadside', 'client': 'edge-v2', 'budget': 112})[1]
        self.assertEqual(delivery['version']['revision'], published['version']['revision'])
        self.assertTrue(delivery['resident'])
