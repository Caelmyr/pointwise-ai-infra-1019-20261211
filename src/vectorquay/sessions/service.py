from ..codec.service import encoded_size
from ..retrieval.service import rank
from ..samples.contracts import integer, token
from .contracts import PROTOCOLS, can_read, protocol
from .notebook import Notebook


class Readers:
    def __init__(self, connection, index):
        self.index = index
        self.book = Notebook(connection)

    def issue(self, body):
        family = token(body.get('family'), 'family')
        client = protocol(body.get('client'))
        active = self.index.get(family)
        if not can_read(client, active.edition.encoding):
            raise ValueError('current encoding is not supported by requested client')
        return self.book.issue(family, client, active.number).document()

    def read(self, payload):
        session = self.book.lookup(token(payload.get('handle'), 'handle'))
        latest = self.index.get(session.family)
        if not can_read(session.client, latest.edition.encoding):
            raise ValueError('current encoding is not supported by established client')
        result = rank(latest.edition, payload.get('search'))
        return {'session': session.document(), 'read_revision': latest.number, 'results': result}

    def close(self, handle):
        name = token(handle, 'handle')
        return {'handle': name, 'closed': self.book.close(name)}

    def inspect(self, family, budget):
        name = token(family, 'family')
        index = self.index.get(name)
        budget = integer(budget, 'budget', 0, 2**31 - 1)
        required = encoded_size(index.edition)
        return {
            'required_bytes': required,
            'fits': required <= budget,
            'readable_clients': [client for client in PROTOCOLS if can_read(client, index.edition.encoding)],
            'sessions': self.book.reports(name),
        }

    def reconcile(self, family):
        name = token(family, 'family')
        current = self.index.get(name)
        active = self.book.reports(name)
        rows = []
        for group in active:
            pinned = self.index.get(name, group['revision'])
            rows.append({
                **group,
                'current_revision': current.number,
                'read_compatible': can_read(group['client'], current.edition.encoding),
                'same_bytes': pinned.content == current.content,
            })
        return {'family': name, 'current': current.document(), 'leases': rows}

    def audit_handle(self, value):
        session = self.book.lookup(token(value, 'handle'))
        intended = self.index.get(session.family, session.issued_revision)
        actual = self.index.get(session.family)
        return {
            'session': session.document(),
            'issued_hash': intended.content,
            'resolver_hash': actual.content,
            'same_content': intended.content == actual.content,
            'resolver_compatible': can_read(session.client, actual.edition.encoding),
        }

    def preflight(self, payload):
        client = protocol(payload.get('client'))
        family = token(payload.get('family'), 'family')
        revision = payload.get('revision')
        target = self.index.get(family, revision)
        size = encoded_size(target.edition)
        allowance = integer(payload.get('budget', 0), 'budget', 0, 2**31 - 1)
        admitted = can_read(client, target.edition.encoding)
        return {
            'version': target.document(),
            'client': client,
            'can_decode': admitted,
            'resident': admitted and size <= allowance,
            'needed_bytes': size,
            'budget_bytes': allowance,
            'remaining_bytes': allowance - size,
        }

    def lookup_many(self, names):
        if not isinstance(names, list) or len(names) > 100:
            raise ValueError('expected at most one hundred reader handles')
        requests = [token(name, 'handle') for name in names]
        return {name: self.audit_handle(name) for name in dict.fromkeys(requests)}

    def version_query(self, body):
        active = self.index.get(body.get('family'), body.get('revision'))
        client = protocol(body.get('client'))
        if not can_read(client, active.edition.encoding):
            raise ValueError('requested edition format is incompatible with reader')
        return {'version': active.document(), 'client': client, 'results': rank(active.edition, body.get('search'))}
