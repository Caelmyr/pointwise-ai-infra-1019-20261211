from heapq import nsmallest

from ..codec.service import decoded_vectors
from ..samples.service import read_batch
from .contracts import Search
from .distance import cosine, masked_dot, reconstruction


def rank(edition, payload):
    search = Search.read(payload)
    if edition.width != search.width:
        raise ValueError('query and index widths differ')
    corpus = tuple(decoded_vectors(edition))
    return {query.key: _one(query, corpus, search) for query in search.keys}


def _one(query, corpus, search):
    scores = (masked_dot(query, row) for row in corpus)
    eligible = (item for item in scores if item.overlap >= search.minimum_overlap)
    hits = nsmallest(search.limit, eligible, key=lambda hit: hit.sort_key())
    return {'status': 'ready' if hits else 'no-overlap', 'hits': [hit.document() for hit in hits]}


def compare_ranks(baseline, candidate):
    details = {}
    for key in sorted(baseline):
        before = [hit['key'] for hit in baseline[key]['hits']]
        after = [hit['key'] for hit in candidate[key]['hits']]
        details[key] = {
            'expected_top': before[0] if before else None,
            'actual_top': after[0] if after else None,
            'same_top': before[:1] == after[:1],
            'retained': len(set(before) & set(after)),
        }
    return details


def reconstruction_report(edition, batch):
    width, rows = read_batch(batch)
    if width != edition.width:
        raise ValueError('vector and edition widths differ')
    source = {vector.key: vector for vector in rows}
    reports = []
    for restored in decoded_vectors(edition):
        original = source.get(restored.key)
        if original is None:
            raise ValueError(f'missing source for {restored.key}')
        result = reconstruction(original, restored)
        result['direction'] = cosine(original, restored)
        reports.append(result)
    return reports


def explain(edition, payload, document_id):
    search = Search.read(payload)
    if search.width != edition.width:
        raise ValueError('query and index widths differ')
    document = next((row for row in decoded_vectors(edition) if row.key == document_id), None)
    if document is None:
        raise KeyError(document_id)
    reports = []
    for query in search.keys:
        result = masked_dot(query, document)
        terms = []
        for index, (a, b) in enumerate(zip(query.values, document.values)):
            if query.active[index] and document.active[index]:
                terms.append({'coordinate': index, 'query': a, 'document': b, 'contribution': a * b})
        reports.append({
            'query': query.key, 'key': result.key, 'score': result.dot, 'overlap': result.overlap,
            'eligible': result.overlap >= search.minimum_overlap, 'terms': terms,
        })
    return reports


def overlap_profile(edition, payload):
    from collections import Counter

    search = Search.read(payload)
    if search.width != edition.width:
        raise ValueError('query and index widths differ')
    corpus = tuple(decoded_vectors(edition))
    outcome = []
    for query in search.keys:
        counts = Counter(sum(a and b for a, b in zip(query.active, row.active)) for row in corpus)
        outcome.append({'query': query.key, 'by_overlap': [[key, counts[key]] for key in sorted(counts)]})
    return outcome


def margin_report(reference, candidate):
    outcomes = compare_ranks(reference, candidate)
    report = []
    for query, outcome in outcomes.items():
        expected = reference[query]['hits']
        observed = candidate[query]['hits']
        expected_gap = expected[0]['score'] - expected[1]['score'] if len(expected) > 1 else None
        observed_gap = observed[0]['score'] - observed[1]['score'] if len(observed) > 1 else None
        report.append({
            'query': query,
            'rank': outcome,
            'reference_margin': expected_gap,
            'candidate_margin': observed_gap,
        })
    return report
