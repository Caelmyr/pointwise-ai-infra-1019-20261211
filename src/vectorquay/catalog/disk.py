from ..codec.service import read_wire
from .contracts import Version, content_key

_SCHEMA = '''
CREATE TABLE IF NOT EXISTS index_edition (
    family TEXT NOT NULL,
    revision INTEGER NOT NULL,
    checksum TEXT NOT NULL,
    document BLOB NOT NULL,
    PRIMARY KEY(family, revision)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS edition_checksum ON index_edition(family, checksum);
'''


class Catalog:
    def __init__(self, connection):
        self.connection = connection
        connection.executescript(_SCHEMA)

    def append(self, family, edition):
        checksum, document = content_key(edition)
        with self.connection:
            self.connection.execute('BEGIN IMMEDIATE')
            latest = self.connection.execute('SELECT MAX(revision) FROM index_edition WHERE family=?', (family,)).fetchone()[0]
            revision = (latest or 0) + 1
            self.connection.execute('INSERT INTO index_edition VALUES (?, ?, ?, ?)', (family, revision, checksum, document))
        return Version(family, revision, checksum, edition)

    def find(self, family, revision=None):
        if revision is None:
            query = 'SELECT revision, checksum, document FROM index_edition WHERE family=? ORDER BY revision DESC LIMIT 1'
            values = (family,)
        else:
            query = 'SELECT revision, checksum, document FROM index_edition WHERE family=? AND revision=?'
            values = (family, revision)
        found = self.connection.execute(query, values).fetchone()
        if found is None:
            raise KeyError(family)
        return self._version(family, found)

    def history(self, family, limit):
        query = 'SELECT revision, checksum, document FROM index_edition WHERE family=? ORDER BY revision DESC LIMIT ?'
        records = self.connection.execute(query, (family, limit))
        return [self._version(family, row) for row in records]

    def all_revisions(self, family):
        query = 'SELECT revision, checksum, document FROM index_edition WHERE family=? ORDER BY revision'
        return [self._version(family, row) for row in self.connection.execute(query, (family,))]

    def latest_compatible(self, family, encodings):
        versions = self.all_revisions(family)
        for version in reversed(versions):
            if version.edition.encoding in encodings:
                return version
        raise KeyError(family)

    def families(self):
        return dict(self.connection.execute('SELECT family, MAX(revision) FROM index_edition GROUP BY family ORDER BY family'))

    @staticmethod
    def _version(family, record):
        revision, checksum, payload = record
        edition = read_wire(payload)
        if content_key(edition)[0] != checksum:
            raise ValueError('stored edition checksum mismatch')
        return Version(family, revision, checksum, edition)
