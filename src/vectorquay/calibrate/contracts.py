from dataclasses import dataclass
from random import Random

from ..samples.contracts import Vector
from ..samples.service import encode_row


@dataclass(frozen=True)
class Scenario:
    rows: tuple[Vector, ...]
    width: int

    def ingestion(self, cut, layout=1):
        encoded = [encode_row(row, layout, 2) for row in self.rows]
        return {'width': self.width, 'batches': [encoded[i:i + cut] for i in range(0, len(encoded), cut)]}

    @classmethod
    def generator(cls, count, width, seed):
        rng = Random(seed)
        rows = []
        for i in range(count):
            pattern = tuple(float(rng.randrange(-400, 401)) / 20 for _ in range(width))
            active = tuple(rng.randrange(5) != 0 for _ in range(width))
            values = tuple(number if bit else 0.0 for number, bit in zip(pattern, active))
            rows.append(Vector(f'doc-{i:07}', values, active))
        return cls(tuple(rows), width)


def road_scene(mask=False):
    active = (not mask,) + (True,) * 15
    ridge = Vector('ridge', (1000.0 if not mask else 0.0, 3.0) + (0.0,) * 14, active)
    bridge = Vector('bridge', (1000.0 if not mask else 0.0, 2.0) + (0.0,) * 14, active)
    query = Vector('side-view', (0.0, 1.0) + (0.0,) * 14, (False, True) + (False,) * 14)
    return Scenario((ridge, bridge), 16), {'queries': Scenario((query,), 16).ingestion(1), 'limit': 2}
