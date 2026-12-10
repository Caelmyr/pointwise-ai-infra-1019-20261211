from ..codec.service import compile_edition, inspect
from ..samples.contracts import integer, token
from .disk import Catalog


class Index:
    def __init__(self, connection):
        self.catalog = Catalog(connection)

    def publish(self, body):
        family = token(body.get('family'), 'family')
        edition = compile_edition(body)
        if not edition.records:
            raise ValueError('cannot publish an empty index')
        published = self.catalog.append(family, edition)
        return {'version': published.document(), 'bytes': inspect(published.edition)['total_bytes']}

    def get(self, family, revision=None):
        family = token(family, 'family')
        revision = None if revision is None else integer(revision, 'revision', 1, 2**53)
        return self.catalog.find(family, revision)

    def history(self, family, limit=20):
        token(family, 'family')
        integer(limit, 'limit', 1, 1000)
        return [entry.document() for entry in self.catalog.history(family, limit)]

    def all_versions(self, family):
        return self.catalog.all_revisions(token(family, 'family'))

    def latest_compatible(self, family, encodings):
        return self.catalog.latest_compatible(token(family, 'family'), frozenset(encodings))

    def families(self):
        return self.catalog.families()

    def compare_versions(self, family, first, second):
        before = self.get(family, first)
        after = self.get(family, second)
        a, b = inspect(before.edition), inspect(after.edition)
        return {
            'first': before.document(),
            'second': after.document(),
            'same_content': before.content == after.content,
            'bytes_change': b['total_bytes'] - a['total_bytes'],
            'override_change': b['override_count'] - a['override_count'],
        }

    def export(self, family, revision):
        from ..codec.service import wire_bytes

        version = self.get(family, revision)
        raw = wire_bytes(version.edition)
        return {'version': version.document(), 'data': raw.hex(), 'bytes': len(raw)}

    def reconstruct(self, family, revision, hexadecimal):
        from ..codec.service import read_wire

        version = self.get(family, revision)
        if not isinstance(hexadecimal, str) or len(hexadecimal) > 50_000_000:
            raise ValueError('encoded edition must be bounded hexadecimal text')
        raw = bytes.fromhex(hexadecimal)
        restored = read_wire(raw)
        return {
            'family': family,
            'revision': version.number,
            'matches': restored == version.edition,
            'actual': inspect(restored),
        }

    def inspect_editions(self, family, limit):
        family = token(family, 'family')
        limit = integer(limit, 'limit', 1, 100)
        statistics = []
        for stored in self.catalog.history(family, limit):
            details = inspect(stored.edition)
            statistics.append({
                'revision': stored.number,
                'checksum': stored.content,
                'format': stored.edition.encoding,
                'bytes': details['total_bytes'],
                'patches': details['override_count'],
                'vectors': details['rows'],
            })
        return statistics
