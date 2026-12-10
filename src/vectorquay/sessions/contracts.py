from dataclasses import dataclass

PROTOCOLS = {'edge-v1': frozenset({'f64', 'i8'}), 'edge-v2': frozenset({'f64', 'i8', 'i8x'})}

DEFAULT_RESIDENT_BUDGET = 112


@dataclass(frozen=True)
class Session:
    key: str
    family: str
    client: str
    issued_revision: int

    def document(self):
        return {
            'handle': self.key,
            'family': self.family,
            'client': self.client,
            'issued_revision': self.issued_revision,
        }


def protocol(value):
    if not isinstance(value, str) or value not in PROTOCOLS:
        raise ValueError('client must be edge-v1 or edge-v2')
    return value


def can_read(client, encoding):
    return encoding in PROTOCOLS[protocol(client)]
