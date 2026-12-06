from dataclasses import dataclass
from sqlite3 import Connection

from draft.blocks import require_block


@dataclass(frozen=True)
class Step:
    id: int
    block_id: int
    position: int
    formula: str
    rule: str
    note: str


def initialize_steps(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS steps (
        id INTEGER PRIMARY KEY, draft_id INTEGER NOT NULL REFERENCES drafts(id),
        block_id INTEGER NOT NULL REFERENCES blocks(id), position INTEGER NOT NULL,
        formula TEXT NOT NULL, rule TEXT NOT NULL, note TEXT NOT NULL
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS step_order ON steps(draft_id, block_id, position)')


def list_steps(db: Connection, draft_id: int) -> tuple[Step, ...]:
    rows = db.execute('''SELECT id, block_id, position, formula, rule, note FROM steps
                          WHERE draft_id = ? ORDER BY position, id''', (draft_id,))
    return tuple(Step(*row) for row in rows)


def _get_step(db: Connection, draft_id: int, step_id: int) -> Step:
    row = db.execute('''SELECT id, block_id, position, formula, rule, note FROM steps
                          WHERE id = ? AND draft_id = ?''', (step_id, draft_id)).fetchone()
    if row is None:
        raise ValueError('目标步骤不在这份草稿中。')
    return Step(*row)


def _next_position(db: Connection, block_id: int) -> int:
    return db.execute('SELECT COALESCE(MAX(position), 0) + 1 FROM steps WHERE block_id = ?', (block_id,)).fetchone()[0]


def _validate_content(formula: str, rule: str, note: str) -> None:
    if len(formula) > 4000 or len(rule) > 80 or len(note) > 4000:
        raise ValueError('步骤公式或说明最多 4000 字，规则标识最多 80 字。')


def add_step(db: Connection, draft_id: int, block_id: int, formula: str, rule: str, note: str) -> int:
    require_block(db, draft_id, block_id)
    _validate_content(formula, rule, note)
    row = db.execute('''INSERT INTO steps (draft_id, block_id, position, formula, rule, note)
        VALUES (?, ?, ?, ?, ?, ?)''', (draft_id, block_id, _next_position(db, block_id), formula, rule, note))
    return row.lastrowid


def update_step(db: Connection, draft_id: int, step_id: int, formula: str, rule: str, note: str) -> None:
    _get_step(db, draft_id, step_id)
    _validate_content(formula, rule, note)
    db.execute('UPDATE steps SET formula = ?, rule = ?, note = ? WHERE id = ?', (formula, rule, note, step_id))


def move_step(db: Connection, draft_id: int, step_id: int, block_id: int) -> None:
    step = _get_step(db, draft_id, step_id)
    require_block(db, draft_id, block_id)
    if step.block_id != block_id:
        db.execute('UPDATE steps SET block_id = ?, position = ? WHERE id = ?',
                   (block_id, _next_position(db, block_id), step_id))
