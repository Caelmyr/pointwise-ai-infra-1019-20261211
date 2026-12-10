from collections import Counter

from .contracts import integer
from .normalize import encode_row, mask_distance, parse_row


def read_batch(document):
    if not isinstance(document, dict):
        raise ValueError('expected a vector batch object')
    width = integer(document.get('width'), 'width', 1, 512)
    batches = document.get('batches')
    if not isinstance(batches, list) or len(batches) > 8192:
        raise ValueError('expected an array of microbatches')
    vectors = {}
    seen = 0
    for group in batches:
        if not isinstance(group, list):
            raise ValueError('microbatch must be an array')
        for raw in group:
            row = parse_row(raw, width)
            if row.key in vectors and row != vectors[row.key]:
                raise ValueError(f'conflicting vector {row.key}')
            vectors[row.key] = row
            seen += 1
            if seen > 50_000:
                raise ValueError('vector batch exceeds 50000 physical rows')
    return width, tuple(vectors[key] for key in sorted(vectors))


def batch_profile(document):
    width, data = read_batch(document)
    active = Counter(row.count for row in data)
    return {
        'width': width,
        'unique_vectors': len(data),
        'active_coordinates': sum(row.count for row in data),
        'valid_dimensions': [[length, active[length]] for length in sorted(active)],
        'all_masked': [row.key for row in data if not row.count],
    }


def diff_batches(first, second):
    a_width, a = read_batch(first)
    b_width, b = read_batch(second)
    if a_width != b_width:
        raise ValueError('batch widths cannot be compared')
    a_rows = {row.key: row for row in a}
    b_rows = {row.key: row for row in b}
    return {
        'lost': sorted(a_rows.keys() - b_rows.keys()),
        'gained': sorted(b_rows.keys() - a_rows.keys()),
        'updated': {key: mask_distance(a_rows[key], b_rows[key])
                    for key in sorted(a_rows.keys() & b_rows.keys()) if a_rows[key] != b_rows[key]},
    }


def column_statistics(document):
    from math import fsum

    width, rows = read_batch(document)
    columns = [[] for _ in range(width)]
    for row in rows:
        for index, active in enumerate(row.active):
            if active:
                columns[index].append(row.values[index])
    available = []
    for index, values in enumerate(columns):
        report = {'coordinate': index, 'valid': len(values), 'masked': len(rows) - len(values)}
        if not values:
            report['range'] = None
            report['mean'] = None
            report['nonzero'] = 0
        else:
            report['range'] = [min(values), max(values)]
            report['mean'] = fsum(values) / len(values)
            report['nonzero'] = sum(value != 0 for value in values)
        available.append(report)
    return {'width': width, 'columns': available}


def effective_vectors(document):
    width, rows = read_batch(document)
    return {'width': width, 'batches': [[row.document() for row in rows]]}


def materialize(document):
    width, rows = read_batch(document)
    return {
        'width': width,
        'keys': [row.key for row in rows],
        'vector_count': len(rows),
        'missing_entries': sum(width - row.count for row in rows),
        'digest': _layout_digest(rows),
    }


def _layout_digest(rows):
    from hashlib import sha256
    import json

    digest = sha256()
    for row in rows:
        digest.update(json.dumps(row.document(), sort_keys=True, separators=(',', ':')).encode('ascii'))
        digest.update(b'\n')
    return digest.hexdigest()
