from .contracts import Vector, coordinate, integer, token


def parse_row(row, width):
    if not isinstance(row, dict):
        raise ValueError('expected a vector object')
    key = token(row.get('key'), 'key')
    values = row.get('values')
    valid = row.get('valid')
    if not isinstance(values, list) or not isinstance(valid, str) or len(values) != len(valid):
        raise ValueError('values and mask must have identical physical length')
    width = integer(width, 'width', 1, 512)
    stride = integer(row.get('stride', 1), 'stride', 1, 16)
    base = integer(row.get('offset', 0), 'offset', 0, 15)
    used = base + stride * (width - 1)
    if not used < len(values) <= 8192 or any(bit not in '01' for bit in valid):
        raise ValueError('mask or layout cannot address the vector width')
    slots = range(base, used + 1, stride)
    selected = tuple(valid[index] == '1' for index in slots)
    coordinates = tuple(coordinate(values[index]) if bit else 0.0 for index, bit in zip(slots, selected))
    return Vector(key, coordinates, selected)


def encode_row(vector, stride, padding):
    stride = integer(stride, 'stride', 1, 16)
    padding = integer(padding, 'padding', 0, 30)
    if len(vector.values) * stride + padding > 8192:
        raise ValueError('physical vector exceeds 8192 cells')
    cells = [None] * (len(vector.values) * stride + padding)
    bits = ['0'] * len(cells)
    offset = padding // 2
    for index, (value, active) in enumerate(zip(vector.values, vector.active)):
        physical = offset + index * stride
        if active:
            cells[physical] = value
            bits[physical] = '1'
    return {'key': vector.key, 'values': cells, 'valid': ''.join(bits), 'stride': stride, 'offset': offset}


def mask_distance(left, right):
    if len(left.values) != len(right.values):
        raise ValueError('mask comparison requires equal logical widths')
    return {
        'removed': [i for i, (a, b) in enumerate(zip(left.active, right.active)) if a and not b],
        'added': [i for i, (a, b) in enumerate(zip(left.active, right.active)) if b and not a],
        'changed': [i for i, (a, b) in enumerate(zip(left.values, right.values))
                    if left.active[i] and right.active[i] and a != b],
    }
