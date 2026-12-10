from uuid import uuid4

from .contracts import Session


class Notebook:
    def __init__(self, connection):
        self.connection = connection
        self.connection.executescript('''
            CREATE TABLE IF NOT EXISTS leases (
                key TEXT PRIMARY KEY,
                family TEXT NOT NULL,
                client TEXT NOT NULL,
                issued INTEGER NOT NULL,
                closed INTEGER NOT NULL DEFAULT 0
            ) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS resident_pages (
                family TEXT NOT NULL,
                client TEXT NOT NULL,
                revision INTEGER NOT NULL,
                bytes INTEGER NOT NULL,
                budget INTEGER NOT NULL,
                PRIMARY KEY(family, client, revision)
            ) WITHOUT ROWID;
        ''')

    def issue(self, family, client, revision):
        session = Session(uuid4().hex, family, client, revision)
        with self.connection:
            self.connection.execute('INSERT INTO leases(key, family, client, issued) VALUES (?, ?, ?, ?)',
                                    (session.key, session.family, session.client, session.issued_revision))
        return session

    def lookup(self, key):
        raw = self.connection.execute('SELECT key, family, client, issued FROM leases WHERE key=? AND closed=0', (key,)).fetchone()
        if raw is None:
            raise KeyError(key)
        return Session(*raw)

    def close(self, key):
        with self.connection:
            result = self.connection.execute('UPDATE leases SET closed=1 WHERE key=? AND closed=0', (key,))
            return result.rowcount == 1

    def reports(self, family):
        query = '''SELECT client, issued, COUNT(*) FROM leases WHERE family=? AND closed=0
                   GROUP BY client, issued ORDER BY client, issued'''
        return [{'client': name, 'revision': issued, 'handles': count}
                for name, issued, count in self.connection.execute(query, (family,))]

    def deliver(self, family, client, revision, size, budget):
        with self.connection:
            self.connection.execute(
                'INSERT OR IGNORE INTO resident_pages(family, client, revision, bytes, budget) VALUES (?, ?, ?, ?, ?)',
                (family, client, revision, size, budget))

    def resident_entry(self, family, client, revision):
        raw = self.connection.execute(
            'SELECT bytes, budget FROM resident_pages WHERE family=? AND client=? AND revision=?',
            (family, client, revision)).fetchone()
        return None if raw is None else {'bytes': raw[0], 'budget': raw[1]}

    def resident_target(self, family, client):
        raw = self.connection.execute(
            'SELECT revision FROM resident_pages WHERE family=? AND client=? ORDER BY revision DESC LIMIT 1',
            (family, client)).fetchone()
        return None if raw is None else raw[0]

    def resident_rows(self, family):
        query = '''SELECT client, revision, bytes, budget FROM resident_pages
                   WHERE family=? ORDER BY client, revision'''
        return [{'client': client, 'revision': revision, 'bytes': size, 'budget_bytes': budget}
                for client, revision, size, budget in self.connection.execute(query, (family,))]

    def resident_usage(self, family):
        return self.connection.execute(
            'SELECT COALESCE(SUM(bytes), 0) FROM resident_pages WHERE family=?', (family,)).fetchone()[0]
