from dataclasses import dataclass


@dataclass(frozen=True)
class Block:
    start: int
    scale: float
    codes: tuple[int, ...]

    @property
    def end(self):
        return self.start + len(self.codes)

    def document(self):
        return {'start': self.start, 'scale': self.scale, 'codes': list(self.codes)}


@dataclass(frozen=True)
class Record:
    key: str
    active: tuple[bool, ...]
    full: tuple[float, ...]
    blocks: tuple[Block, ...]
    overrides: tuple[tuple[int, float], ...]

    def document(self):
        return {
            'key': self.key,
            'active': ''.join('1' if bit else '0' for bit in self.active),
            'full': list(self.full),
            'blocks': [block.document() for block in self.blocks],
            'overrides': [[index, value] for index, value in self.overrides],
        }


@dataclass(frozen=True)
class Edition:
    encoding: str
    width: int
    block_size: int
    records: tuple[Record, ...]

    def document(self):
        return {
            'encoding': self.encoding,
            'width': self.width,
            'block_size': self.block_size,
            'records': [record.document() for record in self.records],
        }
