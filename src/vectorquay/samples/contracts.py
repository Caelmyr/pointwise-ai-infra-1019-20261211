from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Vector:
    key: str
    values: tuple[float, ...]
    active: tuple[bool, ...]

    def document(self):
        return {'key': self.key, 'values': list(self.values), 'valid': ''.join('1' if bit else '0' for bit in self.active)}

    @property
    def count(self):
        return sum(self.active)


def token(value, field):
    if not isinstance(value, str) or not 1 <= len(value) <= 64:
        raise ValueError(f'{field} must be a nonempty label up to 64 characters')
    if not all(character.isascii() and (character.isalnum() or character in '-_.') for character in value):
        raise ValueError(f'{field} has an invalid character')
    return value


def integer(value, field, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'{field} must be an integer in [{minimum},{maximum}]')
    return value


def coordinate(value):
    if type(value) not in (int, float) or not -1e15 <= value <= 1e15 or not math.isfinite(value):
        raise ValueError('valid vector coordinates must be finite numeric values')
    return float(value)
