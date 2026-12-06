from dataclasses import dataclass
from sqlite3 import Connection

from draft.workspace import DraftSnapshot, read_workspace
from reasoning.checking import CheckReport, check_draft
from submission.receipts import Receipt
from submission.records import freeze_proof, store_record


@dataclass(frozen=True)
class SubmissionDecision:
    draft: DraftSnapshot
    report: CheckReport
    receipt: Receipt | None


def submit_draft(db: Connection, draft_id: int) -> SubmissionDecision:
    draft = read_workspace(db, draft_id)
    report = check_draft(db, draft)
    if report.proof is None:
        return SubmissionDecision(draft, report, None)
    return SubmissionDecision(draft, report, store_record(db, freeze_proof(report.proof)))
