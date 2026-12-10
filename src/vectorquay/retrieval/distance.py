from math import fsum, hypot

from .contracts import Hit


def masked_dot(query, row):
    selected = tuple(a * b for a, b, active_a, active_b in zip(query.values, row.values, query.active, row.active)
                     if active_a and active_b)
    return Hit(row.key, fsum(selected), len(selected))


def reconstruction(source, restored):
    if len(source.values) != len(restored.values) or source.key != restored.key:
        raise ValueError('reconstruction record dimensions or key differ')
    if source.active != restored.active:
        raise ValueError('reconstruction changed the coordinate mask')
    error = tuple(a - b for a, b, active in zip(source.values, restored.values, source.active) if active)
    return {
        'key': source.key,
        'count': len(error),
        'absolute_max': max(map(abs, error), default=0.0),
        'l2': hypot(*error),
        'bias': fsum(error) / len(error) if error else None,
    }


def cosine(query, row):
    shared = [(a, b) for a, b, valid_query, valid_row in zip(query.values, row.values, query.active, row.active)
              if valid_query and valid_row]
    q_norm = hypot(*(a for a, _ in shared))
    r_norm = hypot(*(b for _, b in shared))
    if q_norm == 0 or r_norm == 0:
        return None
    value = fsum(a / q_norm * (b / r_norm) for a, b in shared)
    return max(-1.0, min(1.0, value))
