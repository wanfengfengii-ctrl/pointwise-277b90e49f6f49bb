from dataclasses import dataclass
from sqlite3 import Connection


@dataclass(frozen=True)
class Block:
    id: int
    parent_id: int | None
    label: str
    position: int


def initialize_blocks(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS blocks (
        id INTEGER PRIMARY KEY, draft_id INTEGER NOT NULL REFERENCES drafts(id),
        parent_id INTEGER REFERENCES blocks(id), label TEXT NOT NULL, position INTEGER NOT NULL
    )''')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS root_per_draft ON blocks(draft_id) WHERE parent_id IS NULL')
    db.execute('CREATE INDEX IF NOT EXISTS blocks_order ON blocks(draft_id, parent_id, position)')


def create_root(db: Connection, draft_id: int) -> int:
    row = db.execute('INSERT INTO blocks (draft_id, label, position) VALUES (?, ?, 1)', (draft_id, '根'))
    return row.lastrowid


def list_blocks(db: Connection, draft_id: int) -> tuple[Block, ...]:
    rows = db.execute('SELECT id, parent_id, label, position FROM blocks WHERE draft_id = ? ORDER BY position, id',
                      (draft_id,))
    return tuple(Block(*row) for row in rows)


def require_block(db: Connection, draft_id: int, block_id: int) -> Block:
    row = db.execute('SELECT id, parent_id, label, position FROM blocks WHERE draft_id = ? AND id = ?',
                     (draft_id, block_id)).fetchone()
    if row is None:
        raise ValueError('目标块不在这份草稿中。')
    return Block(*row)


def _next_position(db: Connection, draft_id: int, parent_id: int) -> int:
    return db.execute('SELECT COALESCE(MAX(position), 0) + 1 FROM blocks WHERE draft_id = ? AND parent_id = ?',
                      (draft_id, parent_id)).fetchone()[0]


def add_block(db: Connection, draft_id: int, parent_id: int, label: str) -> int:
    require_block(db, draft_id, parent_id)
    label = label.strip()
    if not label or len(label) > 80:
        raise ValueError('块名须填写，最多 80 字。')
    row = db.execute('INSERT INTO blocks (draft_id, parent_id, label, position) VALUES (?, ?, ?, ?)',
                     (draft_id, parent_id, label, _next_position(db, draft_id, parent_id)))
    return row.lastrowid


def move_block(db: Connection, draft_id: int, block_id: int, parent_id: int) -> None:
    block = require_block(db, draft_id, block_id)
    if block.parent_id is None:
        raise ValueError('根块不能移动。')
    ancestor = require_block(db, draft_id, parent_id)
    parents = {item.id: item.parent_id for item in list_blocks(db, draft_id)}
    cursor = ancestor.id
    while cursor is not None:
        if cursor == block_id:
            raise ValueError('不能将块移入自身或后代块。')
        cursor = parents[cursor]
    if block.parent_id != parent_id:
        db.execute('UPDATE blocks SET parent_id = ?, position = ? WHERE id = ?',
                   (parent_id, _next_position(db, draft_id, parent_id), block_id))
