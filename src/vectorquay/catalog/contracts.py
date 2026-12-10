from dataclasses import dataclass
import hashlib

from ..codec.contracts import Edition
from ..codec.service import wire_bytes


@dataclass(frozen=True)
class Version:
    family: str
    number: int
    content: str
    edition: Edition

    @property
    def item_count(self):
        return len(self.edition.records)

    def document(self):
        return {
            'family': self.family,
            'revision': self.number,
            'checksum': self.content,
            'encoding': self.edition.encoding,
            'width': self.edition.width,
            'rows': self.item_count,
        }


def content_key(edition):
    payload = wire_bytes(edition)
    return hashlib.blake2b(payload, digest_size=20).hexdigest(), payload
