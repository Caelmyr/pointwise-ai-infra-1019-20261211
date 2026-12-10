from random import Random

from ..codec.service import ENCODINGS, compile_edition, inspect
from ..retrieval.service import compare_ranks, rank, reconstruction_report
from ..samples.contracts import integer
from .contracts import Scenario
from .profile import bench_steps


def compare(payload):
    if not isinstance(payload, dict):
        raise ValueError('expected an evaluation object')
    batch = payload.get('vectors')
    search = payload.get('search')
    candidates = payload.get('encodings', list(ENCODINGS))
    if not isinstance(candidates, list) or any(name not in ENCODINGS for name in candidates):
        raise ValueError('invalid comparison encodings')
    settings = {key: payload[key] for key in ('block_size', 'max_error') if key in payload}
    exact = compile_edition(dict(settings, vectors=batch, encoding='f64'))
    reference = rank(exact, search)
    result = {}
    for encoding in dict.fromkeys(candidates):
        candidate = compile_edition(dict(settings, vectors=batch, encoding=encoding))
        found = rank(candidate, search)
        result[encoding] = {
            'layout': inspect(candidate),
            'results': found,
            'recall': compare_ranks(reference, found),
            'reconstruction': reconstruction_report(candidate, batch),
        }
    return {'reference': reference, 'encodings': result}


def benchmark(size, seed, repeats):
    integer(size, 'size', 1, 25_000)
    integer(repeats, 'repeats', 1, 30)
    index = Scenario.generator(size, 16, seed)
    physical = index.ingestion(31)
    query = Scenario.generator(1, 16, seed + 1).ingestion(1)
    operations = {
        'encode': lambda _: compile_edition({'vectors': physical, 'encoding': 'i8x', 'block_size': 8, 'max_error': 0.1}),
        'query': lambda steps: rank(steps['encode'], {'queries': query, 'limit': 5}),
    }
    report, results = bench_steps(operations, repeats, size)
    report['layout'] = inspect(results['encode'])
    report['results'] = results['query']
    return report


def replay(size, seed, repeats):
    integer(size, 'size', 1, 2000)
    integer(repeats, 'repeats', 1, 100)
    fixture = Scenario.generator(size, 8, seed)
    logical = fixture.ingestion(32)
    base = compile_edition({'vectors': logical, 'encoding': 'i8x', 'max_error': 0.03})
    random = Random(seed ^ 17)
    changed = []
    for run in range(repeats):
        split = random.randrange(1, min(size, 101) + 1)
        shuffled = fixture.ingestion(split, 2)
        random.shuffle(shuffled['batches'])
        for batch in shuffled['batches']:
            batch.reverse()
            for row in batch:
                for slot, bit in enumerate(row['valid']):
                    if bit == '0':
                        row['values'][slot] = 1e80
        measured = compile_edition({'vectors': shuffled, 'encoding': 'i8x', 'max_error': 0.03})
        if measured != base:
            changed.append({'replay': run, 'size': split})
    return {'unchanged': not changed, 'size': size, 'trials': repeats, 'errors': changed, 'layout': inspect(base)}


def sweep(payload):
    from ..retrieval.service import margin_report

    if not isinstance(payload, dict):
        raise ValueError('expected an encoding sweep object')
    sizes = payload.get('block_sizes')
    if not isinstance(sizes, list) or not 1 <= len(sizes) <= 20:
        raise ValueError('declare 1 to 20 block sizes')
    encoding = payload.get('encoding', 'i8')
    records = []
    for size in sizes:
        result = compare(dict(payload, encodings=[encoding], block_size=size))
        trial = result['encodings'][encoding]
        records.append({
            'block_size': size,
            'encoding': encoding,
            'bytes': trial['layout']['total_bytes'],
            'overrides': trial['layout']['override_count'],
            'queries': margin_report(result['reference'], trial['results']),
        })
    return {'trials': records, 'encoding': encoding}


def verify_binary(body):
    from ..codec.service import read_wire, wire_bytes

    edition = compile_edition(body)
    packed = wire_bytes(edition)
    restored = read_wire(packed)
    return {
        'kept_layout': edition == restored,
        'actual_length': len(packed),
        'reported_length': inspect(edition)['total_bytes'],
        'layout': inspect(restored),
    }
