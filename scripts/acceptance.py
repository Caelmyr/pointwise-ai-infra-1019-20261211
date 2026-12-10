#!/usr/bin/env python3 -I
"""End-to-end acceptance replay for the roadside index delivery.

Run with the repository on PYTHONPATH, for example:
    PYTHONPATH=src python3 -I scripts/acceptance.py

The script writes a JSON evidence document and exits non-zero if any
expectation fails. It uses the real packed byte sizes, the real executed
queries and a reopened service instance for the restart scenario.
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))

from vectorquay.bridge.application import Quay  # noqa: E402
from vectorquay.calibrate.service import compare  # noqa: E402
from vectorquay.codec.service import compile_edition, inspect, read_wire, wire_bytes  # noqa: E402

BUDGET = 112
EXPECTED = {
    'outlier.json': {'f64': 'ridge', 'i8': 'bridge', 'i8x': 'ridge'},
    'masked-outlier.json': {'f64': 'ridge', 'i8': 'ridge', 'i8x': 'ridge'},
}


def layout_variants(body):
    rows = [row for group in body['vectors']['batches'] for row in group]
    single = {'width': 16, 'batches': [[row] for row in rows]}
    batched = {'width': 16, 'batches': [rows]}
    reversed_order = {'width': 16, 'batches': [rows[::-1]]}
    strided = []
    for row in rows:
        moved = dict(row)
        moved['stride'] = 2
        moved['offset'] = 2
        cells = [None] * 36
        bits = ['0'] * 36
        for logical in range(16):
            source = row['offset'] + logical * row['stride']
            target = 2 + logical * 2
            cells[target] = row['values'][source]
            bits[target] = row['valid'][source]
        moved['values'] = cells
        moved['valid'] = ''.join(bits)
        strided.append(moved)
    return {
        'one-row-microbatches': single,
        'single-batch': batched,
        'reversed-batch': reversed_order,
        'padded-stride-2': {'width': 16, 'batches': [strided]},
    }


def check(condition, label, evidence, detail=None):
    if not condition:
        raise AssertionError(label if detail is None else f'{label}: {detail}')
    evidence['checks'].append(label)


def calibration_phase(evidence):
    packed_seen = {}
    for name, expected in EXPECTED.items():
        body = json.loads((ROOT / 'fixtures' / name).read_text(encoding='utf-8'))
        for layout, vectors in layout_variants(body).items():
            report = compare({
                'vectors': vectors,
                'search': body['search'],
                'block_size': 16,
                'max_error': 0.01,
            })
            tops = {enc: part['results']['side-view']['hits'][0]['key']
                    for enc, part in report['encodings'].items()}
            check(tops == expected, f'{name} / {layout} tops {tops}', evidence)
            for enc, part in report['encodings'].items():
                page = compile_edition({
                    'vectors': vectors, 'encoding': enc,
                    'block_size': 16, 'max_error': 0.01,
                })
                raw = wire_bytes(page)
                check(len(raw) == part['layout']['total_bytes'],
                      f'{name} / {layout} / {enc} packed bytes match layout report', evidence)
                check(read_wire(raw) == page,
                      f'{name} / {layout} / {enc} wire roundtrip', evidence)
                packed_seen.setdefault((name, enc), set()).add(raw)
    # Layout changes normalize to identical wire bytes; mask changes do not.
    for (name, enc), variants in packed_seen.items():
        check(len(variants) == 1, f'{name} / {enc} layout variants share packed bytes', evidence)
    outlier_i8x = next(iter(packed_seen[('outlier.json', 'i8x')]))
    masked_i8x = next(iter(packed_seen[('masked-outlier.json', 'i8x')]))
    check(outlier_i8x != masked_i8x, 'mask-only change emits distinct i8x code pages', evidence)
    evidence['phase1'] = {
        'outlier_i8x_bytes': len(outlier_i8x),
        'masked_i8x_bytes': len(masked_i8x),
        'outlier_i8x_overrides': inspect(read_wire(outlier_i8x))['override_count'],
        'masked_i8x_overrides': inspect(read_wire(masked_i8x))['override_count'],
    }


def call(quay, method, url, payload=None, expected=200):
    code, response = quay.dispatch(method, url, payload or {})
    if code != expected:
        raise AssertionError(f'{method} {url} -> {code}: {response}')
    return response


def delivery_phase(evidence, store):
    outlier = json.loads((ROOT / 'fixtures' / 'outlier.json').read_text(encoding='utf-8'))
    masked = json.loads((ROOT / 'fixtures' / 'masked-outlier.json').read_text(encoding='utf-8'))
    search = outlier['search']
    quay = Quay(store)

    legacy = call(quay, 'POST', '/publish',
                  dict(outlier, family='roadside', encoding='i8'))
    corrected = call(quay, 'POST', '/publish',
                     dict(outlier, family='roadside', encoding='i8x'))
    mask_check = call(quay, 'POST', '/publish',
                      dict(masked, family='roadside-masked', encoding='i8x'))
    check(legacy['bytes'] == 87 and corrected['bytes'] == 107,
          'packed sizes: legacy i8 87, calibrated i8x 107', evidence)
    check(mask_check['bytes'] == 87,
          'masked control page needs no overrides and is 87 bytes', evidence)

    # Old session is confirmed against the legacy page before the new page is delivered.
    old_lease = call(quay, 'POST', '/lease',
                     {'family': 'roadside', 'client': 'edge-v1'})
    old_read = call(quay, 'POST', '/read',
                    {'handle': old_lease['handle'], 'search': search})
    check(old_read['read_revision'] == legacy['version']['revision'],
          'old handle pinned to legacy revision', evidence)
    check(old_read['results']['side-view']['hits'][0]['key'] == 'bridge',
          'legacy INT8 session still reads bridge', evidence)

    # Deliver the mathematically correct page to edge-v2 only, within 112 bytes.
    delivery = call(quay, 'POST', '/deliver',
                    {'family': 'roadside', 'client': 'edge-v2', 'budget': BUDGET})
    check(delivery['resident'] and delivery['used_bytes'] == 107
          and delivery['remaining_bytes'] == 5,
          'edge-v2 residency delivery fits 112 bytes', evidence)
    blocked = call(quay, 'POST', '/deliver',
                   {'family': 'roadside', 'client': 'edge-v1', 'budget': BUDGET},
                   expected=422)
    check('incompatible' in blocked['message'],
          'edge-v1 delivery of i8x is refused', evidence)

    queries = {}
    for client in ('edge-v1', 'edge-v2'):
        answer = call(quay, 'POST', '/for-device',
                      {'family': 'roadside', 'client': client, 'search': search})
        queries[client] = {
            'source': answer['source'],
            'revision': answer['version']['revision'],
            'encoding': answer['version']['encoding'],
            'top_hit': answer['results']['side-view']['hits'][0]['key'],
            'resident': answer['residency']['resident'],
            'used_bytes': answer['residency']['used_bytes'],
            'budget_bytes': answer['residency']['budget_bytes'],
            'remaining_bytes': answer['residency']['remaining_bytes'],
        }
    check(queries['edge-v1']['top_hit'] == 'bridge'
          and queries['edge-v1']['source'] == 'disk'
          and queries['edge-v1']['revision'] == 1,
          'edge-v1 keeps the retained legacy page via disk', evidence)
    check(queries['edge-v2']['top_hit'] == 'ridge'
          and queries['edge-v2']['source'] == 'resident'
          and queries['edge-v2']['revision'] == 2,
          'edge-v2 reads the resident calibrated page', evidence)

    resident = call(quay, 'GET', '/resident?family=roadside&budget=112')
    check(resident['used_bytes'] == 107 and resident['remaining_bytes'] == 5,
          'resident report reflects occupancy', evidence)
    states = {row['revision']: row['state'] for row in resident['revisions']}
    check(states == {1: 'retained', 2: 'resident'},
          'pages are distinguished as retained history versus resident', evidence)

    # Close the old handle; closed handles must never read again.
    closed = call(quay, 'POST', '/close', {'handle': old_lease['handle']})
    check(closed['closed'], 'legacy handle closed', evidence)

    evidence['phase2'] = {'delivery': delivery, 'device_queries': queries,
                          'resident_report': resident}
    return old_lease['handle'], corrected['version']


def restart_phase(evidence, store, old_handle, corrected_version, search):
    reopened = Quay(store)

    missing = reopened.dispatch('POST', '/read',
                                {'handle': old_handle, 'search': search})
    check(missing[0] == 404, 'closed handle cannot read after restart', evidence)

    # A fresh edge-v1 handle still resolves the retained legacy page, not i8x.
    v1_lease = call(reopened, 'POST', '/lease',
                    {'family': 'roadside', 'client': 'edge-v1'})
    v1_read = call(reopened, 'POST', '/read',
                   {'handle': v1_lease['handle'], 'search': search})
    check(v1_read['read_revision'] == 1
          and v1_read['version']['encoding'] == 'i8'
          and v1_read['results']['side-view']['hits'][0]['key'] == 'bridge',
          'new edge-v1 handle reads the legacy revision after restart', evidence)

    v2_lease = call(reopened, 'POST', '/lease',
                    {'family': 'roadside', 'client': 'edge-v2'})
    v2_read = call(reopened, 'POST', '/read',
                   {'handle': v2_lease['handle'], 'search': search})
    check(v2_read['read_revision'] == corrected_version['revision']
          and v2_read['version']['checksum'] == corrected_version['checksum']
          and v2_read['results']['side-view']['hits'][0]['key'] == 'ridge'
          and v2_read['residency']['resident'],
          'new edge-v2 handle reads the resident corrected revision after restart', evidence)

    audit = call(reopened, 'GET', f"/lease?handle={v2_lease['handle']}")
    check(audit['session']['issued_revision'] == corrected_version['revision']
          and audit['same_content'],
          'audit exposes pinned revision and matching checksum', evidence)
    evidence['phase3'] = {
        'edge_v1': {'revision': v1_read['read_revision'],
                    'top_hit': v1_read['results']['side-view']['hits'][0]['key']},
        'edge_v2': {'revision': v2_read['read_revision'],
                    'top_hit': v2_read['results']['side-view']['hits'][0]['key'],
                    'resident': v2_read['residency']['resident']},
    }


def main():
    evidence = {'checks': []}
    with tempfile.TemporaryDirectory() as directory:
        store = Path(directory) / 'acceptance.db'
        calibration_phase(evidence)
        old_handle, corrected_version = delivery_phase(evidence, store)
        outlier = json.loads((ROOT / 'fixtures' / 'outlier.json').read_text(encoding='utf-8'))
        restart_phase(evidence, store, old_handle, corrected_version, outlier['search'])
    evidence['status'] = 'accepted'
    print(json.dumps(evidence, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
