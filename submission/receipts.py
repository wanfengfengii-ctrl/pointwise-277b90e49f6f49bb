from dataclasses import dataclass
import re

NUMBER = re.compile(r'P-([0-9]{6,19})')


@dataclass(frozen=True)
class Receipt:
    number: str
    origins: tuple[dict, ...]


def make_receipt(record_id: int, origins: tuple[dict, ...]) -> Receipt:
    return Receipt(f'P-{record_id:06d}', origins)


def parse_receipt_number(number: str) -> int | None:
    match = NUMBER.fullmatch(number.strip())
    if match is None:
        return None
    key = int(match[1])
    if 0 < key <= 2**63 - 1 and match[0] == f'P-{key:06d}':
        return key
    return None
