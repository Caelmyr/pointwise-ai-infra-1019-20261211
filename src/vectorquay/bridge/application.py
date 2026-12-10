from contextlib import closing
import sqlite3

from ..calibrate.service import compare, sweep, verify_binary
from ..catalog.service import Index
from ..codec.service import compile_edition, inspect
from ..retrieval.service import explain, overlap_profile, rank
from ..samples.service import batch_profile, column_statistics, diff_batches, effective_vectors, materialize
from ..sessions.service import Readers
from .contracts import Operation, request_status


class Quay:
    def __init__(self, filename):
        self.filename = filename

    def dispatch(self, method, url, document):
        try:
            call = Operation.read(method, url, document)
            with closing(sqlite3.connect(self.filename, timeout=4)) as database:
                database.execute('PRAGMA journal_mode=WAL')
                index = Index(database)
                return routes(call, index, Readers(database, index))
        except KeyError as exc:
            return 404, {'error': 'item-not-found', 'requested': str(exc.args[0])}
        except ValueError as exc:
            return 422, {'error': 'invalid-operation', 'message': str(exc)}
        except sqlite3.OperationalError as exc:
            if 'locked' not in str(exc).lower():
                raise
            return 503, {'error': 'archive-busy', 'message': 'retry index operation'}


def routes(call, index, readers):
    body = call.payload
    q = call.query
    family = q.get('family')
    actions = {
        'GET /healthz': lambda: {'online': True},
        'GET /routes': lambda: sorted(actions),
        'GET /indexes': index.families,
        'GET /index': lambda: index.get(family, call.integer('revision', None)).document(),
        'GET /history': lambda: index.history(family, call.integer('limit', 20)),
        'GET /export': lambda: index.export(family, call.integer('revision', None)),
        'GET /resident': lambda: readers.inspect(family, call.integer('budget', 112)),
        'GET /leases': lambda: readers.reconcile(family),
        'GET /lease': lambda: readers.audit_handle(q.get('handle')),
        'GET /version-diff': lambda: index.compare_versions(family, call.integer('first', 1), call.integer('second', None)),
        'POST /publish': lambda: index.publish(body),
        'POST /reconstruct': lambda: index.reconstruct(body.get('family'), body.get('revision'), body.get('data')),
        'POST /plan': lambda: inspect(compile_edition(body)),
        'GET /edition-layouts': lambda: index.inspect_editions(family, call.integer('limit', 20)),
        'POST /preflight': lambda: readers.preflight(body),
        'POST /deliver': lambda: readers.deliver(body),
        'POST /audits': lambda: readers.lookup_many(body.get('handles')),
        'POST /verify-binary': lambda: verify_binary(body),
        'POST /layout-sweep': lambda: sweep(body),
        "POST /request-footprint": lambda: request_status(body, call.integer("budget", 20_000_000)),
        "POST /manifest": lambda: materialize(body),
        "POST /for-device": lambda: readers.version_query(body),
        'POST /columns': lambda: column_statistics(body),
        'POST /effective': lambda: effective_vectors(body),
        'POST /candidates': lambda: compare(body),
        'POST /samples': lambda: batch_profile(body),
        'POST /sample-diff': lambda: diff_batches(body.get('before'), body.get('after')),
        'POST /query': lambda: rank(index.get(body.get('family'), body.get('revision')).edition, body.get('search')),
        'POST /explain': lambda: explain(index.get(body.get('family'), body.get('revision')).edition, body.get('search'), body.get('document')),
        'POST /overlap': lambda: overlap_profile(index.get(body.get('family'), body.get('revision')).edition, body.get('search')),
        'POST /lease': lambda: readers.issue(body),
        'POST /read': lambda: readers.read(body),
        'POST /close': lambda: readers.close(body.get('handle')),
    }
    operation = f'{call.method} {call.endpoint}'
    if operation in actions:
        return 200, actions[operation]()
    allowed = [key.split(' ', 1)[0] for key in actions if key.endswith(' ' + call.endpoint)]
    return (405, {'allowed': sorted(allowed)}) if allowed else (404, {'error': 'route-not-found'})
