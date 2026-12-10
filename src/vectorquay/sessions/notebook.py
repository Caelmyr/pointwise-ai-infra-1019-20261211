from uuid import uuid4

from .contracts import Session


class Notebook:
    def __init__(self, connection):
        self.connection = connection
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS leases (
                key TEXT PRIMARY KEY,
                family TEXT NOT NULL,
                client TEXT NOT NULL,
                issued INTEGER NOT NULL,
                closed INTEGER NOT NULL DEFAULT 0
            ) WITHOUT ROWID
        ''')

    def issue(self, family, client, revision):
        session = Session(uuid4().hex, family, client, revision)
        with self.connection:
            self.connection.execute('INSERT INTO leases(key, family, client, issued) VALUES (?, ?, ?, ?)',
                                    (session.key, family, client, revision))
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
