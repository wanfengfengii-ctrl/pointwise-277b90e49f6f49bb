from collections import defaultdict
from dataclasses import dataclass
from sqlite3 import Connection

from draft.assumptions import Assumption, list_assumptions
from draft.blocks import Block, list_blocks
from draft.steps import Step, list_steps


@dataclass(frozen=True)
class DraftSnapshot:
    id: int
    problem_revision: int
    student: str
    revision: int
    blocks: dict[int, Block]
    steps: dict[int, Step]
    assumptions: dict[int, Assumption]

    @property
    def root(self) -> Block:
        return next(block for block in self.blocks.values() if block.parent_id is None)

    def ordered_blocks(self) -> tuple[Block, ...]:
        children = defaultdict(list)
        for block in self.blocks.values():
            if block.parent_id is not None:
                children[block.parent_id].append(block)
        stack = [self.root]
        ordered = []
        while stack:
            block = stack.pop()
            ordered.append(block)
            stack.extend(reversed(children[block.id]))
        return tuple(ordered)


def initialize_workspace(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS drafts (
        id INTEGER PRIMARY KEY, problem_revision INTEGER NOT NULL REFERENCES problem_revisions(id),
        student TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0
    )''')


def insert_draft(db: Connection, revision_id: int, student: str) -> int:
    row = db.execute('INSERT INTO drafts (problem_revision, student) VALUES (?, ?)', (revision_id, student))
    return row.lastrowid


def read_workspace(db: Connection, draft_id: int) -> DraftSnapshot:
    head = db.execute('SELECT * FROM drafts WHERE id = ?', (draft_id,)).fetchone()
    if head is None:
        raise LookupError('找不到草稿。')
    return DraftSnapshot(head['id'], head['problem_revision'], head['student'], head['revision'],
                         {block.id: block for block in list_blocks(db, draft_id)},
                         {step.id: step for step in list_steps(db, draft_id)},
                         {item.id: item for item in list_assumptions(db, draft_id)})


def advance_revision(db: Connection, draft_id: int) -> int:
    db.execute('UPDATE drafts SET revision = revision + 1 WHERE id = ?', (draft_id,))
    return db.execute('SELECT revision FROM drafts WHERE id = ?', (draft_id,)).fetchone()['revision']
