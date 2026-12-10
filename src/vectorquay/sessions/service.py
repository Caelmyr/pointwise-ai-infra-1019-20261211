from ..codec.service import encoded_size
from ..retrieval.service import rank
from ..samples.contracts import integer, token
from .contracts import DEFAULT_RESIDENT_BUDGET, PROTOCOLS, can_read, protocol
from .notebook import Notebook


class Readers:
    def __init__(self, connection, index):
        self.index = index
        self.book = Notebook(connection)

    # ---- device resolution -------------------------------------------------

    def device_target(self, family, client):
        """Resolve the concrete page a device read path serves.

        A resident delivery wins; otherwise the newest historically published
        page the protocol can decode is served through the disk index path.
        """
        resident = self.book.resident_target(family, client)
        if resident is not None:
            return self.index.get(family, resident), 'resident'
        try:
            target = self.index.latest_compatible(family, PROTOCOLS[client])
        except KeyError:
            raise ValueError('current encoding is not supported by requested client') from None
        return target, 'disk'

    def _residency(self, family, client, revision):
        entry = self.book.resident_entry(family, client, revision)
        budget = self._family_budget(family)
        used = self.book.resident_usage(family)
        return {
            'resident': entry is not None,
            'source': 'resident' if entry is not None else 'disk',
            'used_bytes': used,
            'budget_bytes': budget,
            'remaining_bytes': budget - used,
            'page_bytes': entry['bytes'] if entry else encoded_size(
                self.index.get(family, revision).edition),
        }

    def _family_budget(self, family):
        rows = self.book.resident_rows(family)
        return max((row['budget_bytes'] for row in rows), default=DEFAULT_RESIDENT_BUDGET)

    # ---- leases ------------------------------------------------------------

    def issue(self, body):
        family = token(body.get('family'), 'family')
        client = protocol(body.get('client'))
        if body.get('revision') is not None:
            target = self.index.get(family, integer(body['revision'], 'revision', 1, 2**53))
            if not can_read(client, target.edition.encoding):
                raise ValueError('requested edition format is not supported by requested client')
        else:
            target, _ = self.device_target(family, client)
        return self.book.issue(family, client, target.number).document()

    def read(self, payload):
        session = self.book.lookup(token(payload.get('handle'), 'handle'))
        version = self.index.get(session.family, session.issued_revision)
        if not can_read(session.client, version.edition.encoding):
            raise ValueError('pinned edition encoding is not supported by established client')
        result = rank(version.edition, payload.get('search'))
        return {
            'session': session.document(),
            'read_revision': version.number,
            'version': version.document(),
            'residency': self._residency(session.family, session.client, version.number),
            'results': result,
        }

    def close(self, handle):
        name = token(handle, 'handle')
        return {'handle': name, 'closed': self.book.close(name)}

    # ---- delivery and residency -------------------------------------------

    def deliver(self, body):
        family = token(body.get('family'), 'family')
        client = protocol(body.get('client'))
        budget = integer(body.get('budget', DEFAULT_RESIDENT_BUDGET), 'budget', 0, 2**31 - 1)
        if body.get('revision') is None:
            target = self.index.get(family)
        else:
            target = self.index.get(family, integer(body['revision'], 'revision', 1, 2**53))
        if not can_read(client, target.edition.encoding):
            raise ValueError('requested edition format is incompatible with reader')
        size = encoded_size(target.edition)
        already = self.book.resident_entry(family, client, target.number) is not None
        usage = self.book.resident_usage(family)
        if not already:
            if usage + size > budget:
                raise ValueError(
                    f'resident page needs {size} bytes; family would use {usage + size} of {budget}')
            self.book.deliver(family, client, target.number, size, budget)
            usage += size
        return {
            'family': family,
            'client': client,
            'version': target.document(),
            'resident': True,
            'already_resident': already,
            'page_bytes': size,
            'used_bytes': usage,
            'budget_bytes': budget,
            'remaining_bytes': budget - usage,
        }

    def inspect(self, family, budget):
        name = token(family, 'family')
        index = self.index.get(name)
        budget = integer(budget, 'budget', 0, 2**31 - 1)
        required = encoded_size(index.edition)
        resident_rows = self.book.resident_rows(family)
        used = self.book.resident_usage(name)
        effective_budget = max(budget, self._family_budget(name))
        entries = {
            (row['client'], row['revision']): row for row in resident_rows
        }
        revisions = []
        for version in self.index.all_versions(name):
            size = encoded_size(version.edition)
            resident_for = sorted(client for client in PROTOCOLS
                                  if (client, version.number) in entries)
            readable_by = [client for client in PROTOCOLS
                           if can_read(client, version.edition.encoding)]
            if resident_for:
                state = 'resident'
            elif resident_rows and readable_by:
                state = 'retained'
            else:
                state = 'disk-only'
            revisions.append({
                'revision': version.number,
                'encoding': version.edition.encoding,
                'checksum': version.content,
                'bytes': size,
                'queryable': True,
                'state': state,
                'resident_for': resident_for,
                'readable_by': readable_by,
                'client_views': {
                    client: ('resident' if (client, version.number) in entries
                             else 'retained' if client in readable_by
                             else 'unsupported')
                    for client in PROTOCOLS
                },
            })
        return {
            'required_bytes': required,
            'fits': required <= budget,
            'readable_clients': [client for client in PROTOCOLS if can_read(client, index.edition.encoding)],
            'sessions': self.book.reports(name),
            'budget_bytes': effective_budget,
            'used_bytes': used,
            'remaining_bytes': effective_budget - used,
            'resident_pages': resident_rows,
            'revisions': revisions,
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
        registered = self.book.resident_entry(family, client, target.number) is not None
        return {
            'version': target.document(),
            'client': client,
            'can_decode': admitted,
            'resident': registered or (admitted and size <= allowance),
            'already_resident': registered,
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
        client = protocol(body.get('client'))
        family = token(body.get('family'), 'family')
        if body.get('revision') is None:
            active, source = self.device_target(family, client)
        else:
            active = self.index.get(family, integer(body['revision'], 'revision', 1, 2**53))
            if not can_read(client, active.edition.encoding):
                raise ValueError('requested edition format is incompatible with reader')
            source = 'resident' if self.book.resident_entry(family, client, active.number) else 'disk'
        return {
            'version': active.document(),
            'client': client,
            'source': source,
            'residency': self._residency(family, client, active.number),
            'results': rank(active.edition, body.get('search')),
        }
