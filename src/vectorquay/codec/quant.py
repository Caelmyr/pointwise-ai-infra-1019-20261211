from ..samples.contracts import Vector
from .contracts import Block, Record


def block(values, start):
    magnitude = max(map(abs, values), default=0.0)
    scale = magnitude / 127.0 if magnitude else 1.0
    if scale == 0.0:
        scale = magnitude
    codes = tuple(max(-127, min(127, round(value / scale))) for value in values)
    return Block(start, scale, codes)


def pack(row, encoding, size, errors):
    if encoding == 'f64':
        return Record(row.key, row.active, row.values, (), ())
    blocks = tuple(block(row.values[start:start + size], start) for start in range(0, len(row.values), size))
    overrides = ()
    if encoding == 'i8x':
        leaks = []
        for segment in blocks:
            for offset, code in enumerate(segment.codes):
                index = segment.start + offset
                original = row.values[index]
                if row.active[index] and abs(original - code * segment.scale) > errors:
                    leaks.append((index, original))
        overrides = tuple(leaks)
    return Record(row.key, row.active, (), blocks, overrides)


def unpack(record):
    if record.full:
        return Vector(record.key, record.full, record.active)
    values = [0.0] * len(record.active)
    for item in record.blocks:
        for coordinate, code in enumerate(item.codes, item.start):
            values[coordinate] = code * item.scale
    for index, value in record.overrides:
        values[index] = value
    return Vector(record.key, tuple(values), record.active)


def allocated_bytes(record):
    mask = (len(record.active) + 7) // 8
    payload = 8 * len(record.full)
    if not record.full:
        payload = sum(8 + len(block.codes) for block in record.blocks)
        payload += 10 * len(record.overrides)
    return 8 + len(record.key.encode('ascii')) + mask + payload
