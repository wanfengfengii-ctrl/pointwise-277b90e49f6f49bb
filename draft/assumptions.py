from dataclasses import dataclass
from sqlite3 import Connection

from draft.blocks import require_block
from reasoning.formulas import parse_formula


@dataclass(frozen=True)
class Assumption:
    id: int
    block_id: int
    position: int
    name: str
    formula: str


def initialize_assumptions(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS assumptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, draft_id INTEGER NOT NULL REFERENCES drafts(id),
        block_id INTEGER NOT NULL REFERENCES blocks(id), position INTEGER NOT NULL,
        name TEXT NOT NULL, formula TEXT NOT NULL, active INTEGER NOT NULL CHECK (active IN (0, 1))
    )''')
    db.execute('''CREATE UNIQUE INDEX IF NOT EXISTS active_assumption_position
                  ON assumptions(block_id, position) WHERE active = 1''')
    db.execute('CREATE INDEX IF NOT EXISTS assumptions_by_draft ON assumptions(draft_id, active, position)')


def list_assumptions(db: Connection, draft_id: int) -> tuple[Assumption, ...]:
    rows = db.execute('''SELECT id, block_id, position, name, formula FROM assumptions
                         WHERE draft_id = ? AND active = 1 ORDER BY position, id''', (draft_id,))
    return tuple(Assumption(*row) for row in rows)


def _get_active(db: Connection, draft_id: int, assumption_id: int) -> Assumption:
    row = db.execute('''SELECT id, block_id, position, name, formula FROM assumptions
                         WHERE draft_id = ? AND id = ? AND active = 1''', (draft_id, assumption_id)).fetchone()
    if row is None:
        raise ValueError('这份草稿中找不到该活动声明。')
    return Assumption(*row)


def _name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > 80:
        raise ValueError('声明名称须填写，最多 80 字。')
    return name


def _insert(db: Connection, draft_id: int, block_id: int, position: int, name: str, formula: str) -> int:
    row = db.execute('''INSERT INTO assumptions (draft_id, block_id, position, name, formula, active)
                         VALUES (?, ?, ?, ?, ?, 1)''', (draft_id, block_id, position, name, formula))
    return row.lastrowid


def add_assumption(db: Connection, draft_id: int, block_id: int, name: str, formula: str) -> int:
    require_block(db, draft_id, block_id)
    name = _name(name)
    parse_formula(formula)
    position = db.execute('''SELECT COALESCE(MAX(position), 0) + 1 FROM assumptions
                             WHERE block_id = ? AND active = 1''', (block_id,)).fetchone()[0]
    return _insert(db, draft_id, block_id, position, name, formula)


def rename_assumption(db: Connection, draft_id: int, assumption_id: int, name: str) -> None:
    original = _get_active(db, draft_id, assumption_id)
    db.execute('UPDATE assumptions SET name = ? WHERE id = ?', (_name(name), original.id))


def remove_assumption(db: Connection, draft_id: int, assumption_id: int) -> None:
    original = _get_active(db, draft_id, assumption_id)
    db.execute('UPDATE assumptions SET active = 0 WHERE id = ?', (original.id,))


def replace_assumption(db: Connection, draft_id: int, assumption_id: int, name: str, formula: str) -> int:
    original = _get_active(db, draft_id, assumption_id)
    name = _name(name)
    parse_formula(formula)
    db.execute('UPDATE assumptions SET active = 0 WHERE id = ?', (original.id,))
    return _insert(db, draft_id, original.block_id, original.position, name, formula)
