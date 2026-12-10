from io import BytesIO, StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from vectorquay.__main__ import main
from vectorquay.bridge.application import Quay
from vectorquay.bridge.contracts import load_body, payload_bytes, response_headers
from vectorquay.calibrate.contracts import road_scene


class TestBridge(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / 'work.db'
        self.server = Quay(self.path)
        scene, self.search = road_scene()
        self.request = {'family': 'field', 'vectors': scene.ingestion(1), 'max_error': 0.01, 'encoding': 'f64'}

    def post(self, endpoint, payload, expected=200):
        code, response = self.server.dispatch('POST', endpoint, payload)
        self.assertEqual(code, expected, response)
        return response

    def get(self, endpoint, expected=200):
        code, response = self.server.dispatch('GET', endpoint, {})
        self.assertEqual(code, expected, response)
        return response

    def test_health_and_route_table(self):
        self.assertEqual(self.get('/healthz'), {'online': True})
        routes = self.get('/routes')
        self.assertIn('POST /candidates', routes)
        self.assertIn('POST /publish', routes)
        self.assertIn('GET /edition-layouts', routes)
        self.assertIn('POST /close', routes)
        self.assertEqual(routes, sorted(routes))

    def test_schema_and_header_errors(self):
        for route in ('/resident?family=a&family=b', '/resident?family=b&budget=xyz'):
            with self.subTest(route=route):
                self.assertEqual(self.get(route, 422)['error'], 'invalid-operation')
        self.assertEqual(self.get('/mystery', 404), {'error': 'route-not-found'})
        message = self.get('/preflight', 405)
        self.assertEqual(response_headers(405, message, payload_bytes(message))['Allow'], 'POST')

    def test_corpus_publish_export_and_search(self):
        result = self.post('/publish', self.request)
        issued = self.post('/lease', {'family': 'field', 'client': 'edge-v1'})
        data = self.post('/read', {'handle': issued['handle'], 'search': self.search})
        self.assertEqual(data['read_revision'], result['version']['revision'])
        self.assertEqual(data['results']['side-view']['hits'][0]['key'], 'ridge')
        bundle = self.get('/export?family=field&revision=1')
        self.assertEqual(len(bytes.fromhex(bundle['data'])), result['bytes'])
        checked = self.post('/reconstruct', {'family': 'field', 'revision': 1, 'data': bundle['data']})
        self.assertTrue(checked['matches'])

    def test_body_exactly_matches_declared_length(self):
        raw = b'{"rows": [1, 2, 3]}'
        self.assertEqual(load_body(BytesIO(raw), str(len(raw))), {'rows': [1, 2, 3]})
        for length in ('0', 'a', '150', '30000000'):
            with self.subTest(length=length), self.assertRaises(ValueError):
                load_body(BytesIO(raw), length)
        checked = self.post('/request-footprint?budget=2', {'kept': True})
        self.assertEqual(checked['wire_length'], 13)
        self.assertFalse(checked['within_limit'])

    def test_cli_roundtrip_keeps_records_on_disk(self):
        payload = Path(self.path.parent) / 'request.json'
        payload.write_text(json.dumps(self.request), encoding='utf-8')
        replies = []
        for args in (['POST', '/publish', str(payload)], ['GET', '/history?family=field']):
            with patch('sys.stdout', new_callable=StringIO) as raw:
                self.assertEqual(main(['--store', str(self.path), 'call', *args]), 0)
                replies.append(json.loads(raw.getvalue()))
        self.assertEqual(replies[1], [replies[0]['version']])
        self.assertEqual(replies[0]['bytes'], 295)
        self.assertEqual(self.get('/indexes'), {'field': 1})

    def test_query_explains_retained_coordinates(self):
        self.post('/publish', dict(self.request, encoding='i8x'))
        payload = {'family': 'field', 'search': self.search, 'document': 'ridge'}
        output = self.post('/explain', payload)
        self.assertEqual(output[0]['score'], 3.0)
        self.assertEqual(output[0]['terms'][0]['coordinate'], 1)
        self.assertTrue(output[0]['eligible'])
        self.assertEqual(self.get('/resident?family=field&budget=112')['readable_clients'], ['edge-v2'])
        self.assertEqual(self.get('/edition-layouts?family=field')[0]['patches'], 2)

    def test_source_and_effective_formats_are_same_note(self):
        data = self.request['vectors']
        observed = self.post('/effective', data)
        before = self.post('/manifest', data)
        afterwards = self.post('/manifest', observed)
        self.assertEqual(before, afterwards)
        self.assertEqual(before['keys'], ['bridge', 'ridge'])
        self.assertEqual(self.post('/columns', data)['columns'][0]['range'], [1000, 1000])

    def test_readers_can_compare_after_two_distinct_publications(self):
        original = self.post('/publish', dict(self.request, encoding='i8'))
        upgraded = self.post('/publish', dict(self.request, encoding='f64'))
        initial = self.post('/query', {'family': 'field', 'search': self.search, 'revision': 1})
        revised = self.post('/query', {'family': 'field', 'search': self.search, 'revision': 2})
        self.assertEqual(original['version']['encoding'], 'i8')
        self.assertEqual(upgraded['version']['encoding'], 'f64')
        self.assertEqual(initial['side-view']['hits'][0]['key'], 'bridge')
        self.assertEqual(revised['side-view']['hits'][0]['key'], 'ridge')
        change = self.get('/version-diff?family=field&first=1&second=2')
        self.assertEqual(change['bytes_change'], 208)
        self.assertEqual(change['override_change'], 0)
        self.assertFalse(change['same_content'])
        lease = self.post('/lease', {'family': 'field', 'client': 'edge-v1'})
        read = self.post('/read', {'handle': lease['handle'], 'search': self.search})
        self.assertEqual(read['read_revision'], 2)
        self.assertEqual(read['results'], revised)

    def test_wire_preserves_numeric_decoding_with_stable_bytes(self):
        initial = dict(self.request, encoding='i8x')
        alternative = dict(initial, vectors=dict(initial['vectors'], batches=initial['vectors']['batches'][::-1]))
        a = self.post('/publish', initial)
        b = self.post('/publish', alternative)
        self.assertEqual(a['bytes'], b['bytes'])
        self.assertEqual(a['version']['checksum'], b['version']['checksum'])
        first = self.get('/export?family=field&revision=1')
        second = self.get('/export?family=field&revision=2')
        self.assertEqual(first['data'], second['data'])
        report = self.post('/reconstruct', {'family': 'field', 'revision': 2, 'data': first['data']})
        self.assertTrue(report['matches'])
        self.assertEqual(report['actual']['override_count'], 2)
        self.assertEqual(report['actual']['total_bytes'], 107)
        damaged = dict(report, data=first['data'][:-2])
        failed = self.post('/reconstruct', damaged, expected=422)
        self.assertIn('bytes', failed['message'])

    def test_actual_mask_changes_quantized_eligibility(self):
        import copy

        initial = dict(self.request, encoding='i8')
        initial = copy.deepcopy(initial)
        before = self.post('/candidates', dict(initial, search=self.search))
        self.assertEqual(before['encodings']['i8']['recall']['side-view']['actual_top'], 'bridge')
        self.assertEqual(before['encodings']['i8']['layout']['total_bytes'], 87)
        after = copy.deepcopy(initial)
        for group in after['vectors']['batches']:
            for row in group:
                bits = list(row['valid'])
                index = row['offset']
                self.assertEqual(row['values'][index], 1000.0)
                bits[index] = '0'
                row['valid'] = ''.join(bits)
        strict = self.post('/candidates', dict(after, search=self.search))
        self.assertEqual(strict['encodings']['i8']['recall']['side-view']['actual_top'], 'ridge')
        self.assertEqual(strict['encodings']['i8x']['layout']['override_count'], 0)
        unchanged = self.post('/sample-diff', {'before': initial['vectors'], 'after': after['vectors']})
        self.assertEqual(unchanged['updated']['ridge']['removed'], [0])
        self.assertEqual(unchanged['updated']['bridge']['changed'], [])

    def test_copyable_published_slot_is_scoped_by_family(self):
        first = self.post('/publish', dict(self.request, family='ridge-field', encoding='i8'))
        next_index = self.post('/publish', dict(self.request, family='valley-field', encoding='f64'))
        a = self.post('/lease', {'family': 'ridge-field', 'client': 'edge-v1'})
        b = self.post('/lease', {'family': 'valley-field', 'client': 'edge-v1'})
        self.server = Quay(self.path)
        field = self.post('/read', {'handle': a['handle'], 'search': self.search})
        valley = self.post('/read', {'handle': b['handle'], 'search': self.search})
        self.assertEqual(field['session']['family'], first['version']['family'])
        self.assertEqual(valley['session']['family'], next_index['version']['family'])
        self.assertEqual(field['results']['side-view']['hits'][0]['key'], 'bridge')
        self.assertEqual(valley['results']['side-view']['hits'][0]['key'], 'ridge')
        status = self.get('/lease?handle=' + a['handle'])
        self.assertEqual(status['resolver_hash'], first['version']['checksum'])
        self.assertTrue(status['same_content'])
        closed = self.post('/close', {'handle': a['handle']})
        self.assertTrue(closed['closed'])
        self.assertEqual(self.get('/lease?handle=' + a['handle'], 404)['error'], 'item-not-found')

    def test_explicit_client_query_keeps_compatibility_checks(self):
        self.post('/publish', dict(self.request, encoding='i8'))
        self.post('/publish', dict(self.request, encoding='i8x'))
        payload = {'family': 'field', 'client': 'edge-v1', 'search': self.search}
        compatible = self.post('/for-device', dict(payload, revision=1))
        self.assertEqual(compatible['version']['encoding'], 'i8')
        self.assertEqual(compatible['results']['side-view']['hits'][0]['key'], 'bridge')
        unsupported = self.post('/for-device', dict(payload, revision=2), expected=422)
        self.assertIn('incompatible', unsupported['message'])
        current = self.post('/for-device', dict(payload, client='edge-v2', revision=2))
        self.assertEqual(current['version']['encoding'], 'i8x')
        self.assertEqual(current['results']['side-view']['hits'][0]['key'], 'ridge')
        old_status = self.post('/preflight', dict(payload, budget=112, revision=1))
        self.assertTrue(old_status['can_decode'])
        self.assertTrue(old_status['resident'])
        new_status = self.post('/preflight', dict(payload, budget=112, revision=2))
        self.assertFalse(new_status['can_decode'])
        self.assertFalse(new_status['resident'])
        self.assertGreater(new_status['remaining_bytes'], 0)

    def test_full_page_can_exceed_residency_without_losing_queries(self):
        self.post('/publish', self.request)
        for client in ('edge-v1', 'edge-v2'):
            with self.subTest(client=client):
                payload = {'family': 'field', 'client': client}
                preflight = self.post('/preflight', dict(payload, budget=112))
                self.assertEqual(preflight['needed_bytes'], 295)
                self.assertFalse(preflight['resident'])
                self.assertEqual(preflight['remaining_bytes'], -183)
                lease = self.post('/lease', payload)
                result = self.post('/read', {'handle': lease['handle'], 'search': self.search})
                self.assertEqual(result['results']['side-view']['hits'][0]['key'], 'ridge')
                widened = self.post('/preflight', dict(payload, budget=295))
                self.assertTrue(widened['resident'])
                self.assertEqual(widened['remaining_bytes'], 0)

    def test_minimum_overlap_changes_retrieval_without_reencoding(self):
        accepted = self.post('/publish', self.request)
        request = {'family': 'field', 'search': self.search}
        a = self.post('/query', request)
        b = self.post('/query', dict(request, search=dict(self.search, overlap=2)))
        self.assertEqual(a['side-view']['status'], 'ready')
        self.assertEqual(b['side-view']['status'], 'no-overlap')
        proof = self.post('/overlap', request)
        self.assertEqual(proof, [{'query': 'side-view', 'by_overlap': [[1, 2]]}])
        found = self.get('/index?family=field')
        self.assertEqual(found['checksum'], accepted['version']['checksum'])
        self.assertEqual(found['revision'], 1)

    def test_persisted_corpus_can_use_query_asymmetry_without_weight_change(self):
        self.post('/publish', dict(self.request, encoding='i8x'))
        import copy

        negative = copy.deepcopy(self.search)
        vector = negative['queries']['batches'][0][0]
        coordinate = vector['offset'] + vector['stride']
        self.assertEqual(vector['values'][coordinate], 1.0)
        vector['values'][coordinate] = -1.0
        report = self.post('/query', {'family': 'field', 'search': negative})
        self.assertEqual(report['side-view']['hits'][0]['key'], 'bridge')
        self.assertEqual(report['side-view']['hits'][0]['score'], -2.0)
        opposite = self.post('/query', {'family': 'field', 'search': self.search})
        self.assertEqual(opposite['side-view']['hits'][0]['key'], 'ridge')
        self.assertEqual(opposite['side-view']['hits'][0]['score'], 3.0)

    def test_sweep_exposes_size_and_quality_for_all_physical_block_sizes(self):
        body = dict(self.request, search=self.search, encoding='i8', block_sizes=list(range(1, 17)))
        trials = self.post('/layout-sweep', body)['trials']
        self.assertEqual(len(trials), 16)
        for trial in trials:
            with self.subTest(block_size=trial['block_size']):
                self.assertEqual(trial['encoding'], 'i8')
                ranking = trial['queries'][0]['rank']
                self.assertEqual(ranking['expected_top'], 'ridge')
                if trial['block_size'] == 1:
                    self.assertTrue(ranking['same_top'])
                    self.assertGreater(trial['bytes'], 112)
                else:
                    self.assertFalse(ranking['same_top'])
                    self.assertEqual(ranking['actual_top'], 'bridge')
        exact = self.post('/candidates', dict(body, encodings=['i8x', 'f64']))['encodings']
        self.assertEqual(exact['i8x']['layout']['total_bytes'], 107)
        self.assertEqual(exact['f64']['layout']['total_bytes'], 295)

    def test_cli_rejects_non_object_without_touching_index(self):
        document = self.path.parent / 'array.json'
        document.write_text(json.dumps([self.request]), encoding='utf-8')
        with patch('sys.stdout', new_callable=StringIO) as raw:
            code = main(['--store', str(self.path), 'call', 'POST', '/publish', str(document)])
            error = json.loads(raw.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(error['error'], 'invalid-operation')
        self.assertIn('object payload', error['message'])
        self.assertEqual(self.get('/indexes'), {})
