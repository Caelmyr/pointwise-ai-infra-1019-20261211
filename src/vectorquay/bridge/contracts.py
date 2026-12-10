from dataclasses import dataclass
import json
from urllib.parse import parse_qs, urlsplit


@dataclass(frozen=True)
class Operation:
    method: str
    endpoint: str
    query: dict
    payload: dict

    @classmethod
    def read(cls, method, url, payload):
        parsed = urlsplit(url)
        parameters = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=20)
        if any(len(values) != 1 for values in parameters.values()) or not isinstance(payload, dict):
            raise ValueError('expected unique query keys and an object payload')
        return cls(method, parsed.path, {name: values[0] for name, values in parameters.items()}, payload)

    def integer(self, field, default):
        value = self.query.get(field)
        if value is None:
            return default
        if not value.isdigit() or not value.isascii() or len(value) > 16:
            raise ValueError(f'{field} must be a bounded integer')
        return int(value)


def load_body(stream, length):
    limit = int(length)
    if not 0 < limit <= 20_000_000:
        raise ValueError('invalid JSON body size')
    raw = stream.read(limit)
    if len(raw) != limit:
        raise ValueError('incomplete JSON message')
    return json.loads(raw)


def payload_bytes(document):
    return json.dumps(document, separators=(',', ':'), allow_nan=False).encode('utf-8')


def response_headers(code, body, raw):
    result = {'Content-Type': 'application/json', 'Content-Length': str(len(raw)), 'Cache-Control': 'no-store'}
    if code == 405:
        result['Allow'] = ', '.join(body['allowed'])
    if code == 503:
        result['Retry-After'] = '1'
    return result


def request_status(payload, maximum_bytes):
    raw = payload_bytes(payload)
    return {
        'wire_length': len(raw),
        'within_limit': len(raw) <= maximum_bytes,
        'remaining': maximum_bytes - len(raw),
    }
