from math import isfinite
import struct

from ..samples.contracts import token

from .contracts import Block, Edition, Record

_HEAD = struct.Struct('<BBHHH')
_ITEM = struct.Struct('<BBHHH')
_SCALE = struct.Struct('<d')
_PATCH = struct.Struct('<Hd')
_TAGS = ('f64', 'i8', 'i8x')


def encode(edition):
    result = bytearray(_HEAD.pack(83, _TAGS.index(edition.encoding), edition.width, edition.block_size, len(edition.records)))
    for row in edition.records:
        key = row.key.encode('ascii')
        mask = sum(int(bit) << index for index, bit in enumerate(row.active))
        result.extend(_ITEM.pack(len(key), 0, len(row.full), len(row.blocks), len(row.overrides)))
        result.extend(key)
        result.extend(mask.to_bytes((edition.width + 7) // 8, 'little'))
        if row.full:
            result.extend(struct.pack(f'<{len(row.full)}d', *row.full))
        for block in row.blocks:
            result.extend(_SCALE.pack(block.scale))
            result.extend(struct.pack(f'<{len(block.codes)}b', *block.codes))
        for index, value in row.overrides:
            result.extend(_PATCH.pack(index, value))
    return bytes(result)


def decode(data):
    view = memoryview(data)
    kind, tag, width, size, rows = _HEAD.unpack_from(view)
    if kind != 83 or tag >= len(_TAGS) or not 1 <= size <= width <= 512:
        raise ValueError('invalid packed edition header')
    offset = _HEAD.size
    records = []
    previous_key = None
    for _ in range(rows):
        key_size, reserved, floats, quantized, patched = _ITEM.unpack_from(view, offset)
        offset += _ITEM.size
        if reserved or not 1 <= key_size <= 64:
            raise ValueError('invalid packed record header')
        if tag == 0 and (floats != width or quantized or patched):
            raise ValueError('invalid exact block lengths')
        if tag != 0 and (floats or quantized != (width + size - 1) // size or patched > width or (tag == 1 and patched)):
            raise ValueError('invalid quantized block lengths')
        key = bytes(view[offset:offset + key_size]).decode('ascii')
        offset += key_size
        token(key, 'packed key')
        if previous_key is not None and key <= previous_key:
            raise ValueError('packed keys must be in canonical order')
        previous_key = key
        bitmap_bytes = (width + 7) // 8
        mask = int.from_bytes(view[offset:offset + bitmap_bytes], 'little')
        offset += bitmap_bytes
        if mask >> width:
            raise ValueError('unused packed mask bits must be zero')
        active = tuple(bool(mask & (1 << index)) for index in range(width))
        full = struct.unpack_from(f'<{floats}d', view, offset) if floats else ()
        offset += 8 * floats
        if full and any(not isfinite(value) or (not bit and value) for value, bit in zip(full, active)):
            raise ValueError('invalid dense payload coordinate')
        blocks = []
        for i in range(quantized):
            (scale,) = _SCALE.unpack_from(view, offset)
            offset += _SCALE.size
            if not isfinite(scale) or scale <= 0.0:
                raise ValueError('invalid packed scale')
            count = min(size, width - i * size)
            codes = struct.unpack_from(f'<{count}b', view, offset)
            offset += count
            for coordinate, code in enumerate(codes, i * size):
                if code == -128 or (code and not active[coordinate]):
                    raise ValueError('invalid packed int8 code')
            blocks.append(Block(i * size, scale, codes))
        exceptions = []
        for _ in range(patched):
            coordinate, value = _PATCH.unpack_from(view, offset)
            offset += _PATCH.size
            if coordinate >= width or not active[coordinate] or not isfinite(value):
                raise ValueError('patch coordinate is outside valid region')
            if exceptions and coordinate <= exceptions[-1][0]:
                raise ValueError('packed exception coordinates must increase')
            exceptions.append((coordinate, value))
        records.append(Record(key, active, full, tuple(blocks), tuple(exceptions)))
    if offset != len(data):
        raise ValueError('packed edition has trailing data')
    return Edition(_TAGS[tag], width, size, tuple(records))
