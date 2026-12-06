from dataclasses import dataclass
import re
from sqlite3 import Connection

from draft.assumptions import Assumption
from draft.workspace import read_workspace
from reasoning.scope import is_visible

CHOICE = re.compile(r'([1-9][0-9]{0,18})\.([1-9][0-9]{0,18})\.([1-9][0-9]{0,18})')


@dataclass(frozen=True)
class ReferenceDecision:
    code: str
    message: str
    source: Assumption | None = None


def initialize_references(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS step_references (
        step_id INTEGER PRIMARY KEY REFERENCES steps(id),
        assumption_id INTEGER NOT NULL REFERENCES assumptions(id)
    )''')


def read_references(db: Connection, draft_id: int) -> dict[int, int]:
    rows = db.execute('''SELECT r.step_id, r.assumption_id FROM step_references r
                         JOIN steps s ON s.id = r.step_id WHERE s.draft_id = ?''', (draft_id,))
    return {row['step_id']: row['assumption_id'] for row in rows}


def choice_value(draft_id: int, step_id: int, assumption_id: int) -> str:
    return f'{draft_id}.{step_id}.{assumption_id}'


def accept_reference(db: Connection, draft_id: int, step_id: int, choice: str) -> ReferenceDecision:
    draft = read_workspace(db, draft_id)
    if step_id not in draft.steps:
        return ReferenceDecision('step_missing', '找不到目标步骤。')
    if not choice:
        return ReferenceDecision('choice_required', '请选择一条依据。')
    match = CHOICE.fullmatch(choice)
    if match is None or tuple(map(int, match.groups()[:2])) != (draft_id, step_id):
        return ReferenceDecision('choice_context', '该选项不属于这个步骤，请从本页重新选择。')
    assumption_id = int(match[3])
    source = draft.assumptions.get(assumption_id)
    if source is None:
        return ReferenceDecision('source_ended', '原声明已删除或被替换，请重新选择。')
    if not is_visible(draft, step_id, assumption_id):
        return ReferenceDecision('source_out_of_scope', '原声明已不在步骤的作用域内，请重新选择。')
    db.execute('''INSERT INTO step_references (step_id, assumption_id) VALUES (?, ?)
                  ON CONFLICT(step_id) DO UPDATE SET assumption_id = excluded.assumption_id''',
               (step_id, source.id))
    return ReferenceDecision('saved', '已保存依据。', source)
