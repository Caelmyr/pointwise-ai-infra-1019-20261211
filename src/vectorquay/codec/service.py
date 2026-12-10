from ..samples.contracts import coordinate, integer, token
from ..samples.service import read_batch
from .contracts import Block, Edition, Record
from .quant import allocated_bytes, pack, unpack

ENCODINGS = ('f64', 'i8', 'i8x')


def compile_edition(body):
    if not isinstance(body, dict):
        raise ValueError('expected an encoding request')
    width, rows = read_batch(body.get('vectors'))
    kind = body.get('encoding', 'i8')
    if kind not in ENCODINGS:
        raise ValueError('encoding must be f64, i8 or i8x')
    size = integer(body.get('block_size', width), 'block_size', 1, width)
    error = coordinate(body.get('max_error', 0.0))
    if error < 0:
        raise ValueError('max_error must be nonnegative')
    return Edition(kind, width, size, tuple(pack(row, kind, size, error) for row in rows))


def encoded_size(edition):
    return 8 + sum(allocated_bytes(record) for record in edition.records)


def restore(document):
    encoding = document['encoding']
    if encoding not in ENCODINGS:
        raise ValueError('unknown persisted encoding')
    records = []
    for entry in document['records']:
        key = token(entry['key'], 'key')
        active = tuple(bit == '1' for bit in entry['active'])
        values = tuple(map(float, entry['full']))
        blocks = tuple(Block(block['start'], block['scale'], tuple(block['codes'])) for block in entry['blocks'])
        overrides = tuple((index, value) for index, value in entry['overrides'])
        records.append(Record(key, active, values, blocks, overrides))
    return Edition(encoding, document['width'], document['block_size'], tuple(records))


def inspect(edition):
    sizes = {record.key: allocated_bytes(record) for record in edition.records}
    totals = len(edition.records)
    exceptions = sum(len(record.overrides) for record in edition.records)
    return {
        'encoding': edition.encoding,
        'total_bytes': encoded_size(edition),
        'rows': totals,
        'per_vector': sizes,
        'override_count': exceptions,
        'nonzero_values': sum(sum(value != 0 for value in unpack(record).values) for record in edition.records),
    }


def decoded_vectors(edition):
    return (unpack(record) for record in edition.records)


def wire_bytes(edition):
    from .wire import encode

    return encode(edition)


def read_wire(raw):
    from struct import error
    from .wire import decode

    try:
        return decode(raw)
    except (TypeError, error, UnicodeError) as exc:
        raise ValueError('invalid packed edition bytes') from exc
