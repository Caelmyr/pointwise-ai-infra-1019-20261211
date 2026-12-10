from dataclasses import dataclass

from ..samples.contracts import integer
from ..samples.service import read_batch


@dataclass(frozen=True)
class Search:
    keys: tuple
    width: int
    limit: int
    minimum_overlap: int

    @classmethod
    def read(cls, raw):
        if not isinstance(raw, dict):
            raise ValueError('expected a search object')
        width, keys = read_batch(raw.get('queries'))
        limit = integer(raw.get('limit', 5), 'limit', 1, 100)
        overlap = integer(raw.get('overlap', 1), 'overlap', 1, width)
        return cls(keys, width, limit, overlap)


@dataclass(frozen=True)
class Hit:
    key: str
    dot: float
    overlap: int

    def document(self):
        return {'key': self.key, 'score': self.dot, 'overlap': self.overlap}

    def sort_key(self):
        return (-self.dot, self.key)
