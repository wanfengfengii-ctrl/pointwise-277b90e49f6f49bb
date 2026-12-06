from dataclasses import dataclass
from sqlite3 import Connection

from submission.receipts import make_receipt, parse_receipt_number
from submission.records import FrozenProof, load_record


@dataclass(frozen=True)
class ReviewResult:
    number: str
    proof: FrozenProof | None
    record_id: int | None = None


def review_submission(db: Connection, number: str) -> ReviewResult:
    key = parse_receipt_number(number)
    if key is None:
        return ReviewResult(number.strip(), None)
    return ReviewResult(make_receipt(key, ()).number, load_record(db, key), key)
