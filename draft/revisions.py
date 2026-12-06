from dataclasses import dataclass
from sqlite3 import Connection

from draft.assumptions import add_assumption, remove_assumption, rename_assumption, replace_assumption
from draft.blocks import add_block, create_root, move_block
from draft.steps import add_step, move_step, update_step
from draft.workspace import advance_revision, insert_draft
from lesson.versions import ProblemRevision


@dataclass(frozen=True)
class EditRecord:
    revision: int
    editor: str
    action: str
    description: str


def initialize_revisions(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS draft_edits (
        draft_id INTEGER NOT NULL REFERENCES drafts(id), revision INTEGER NOT NULL,
        editor TEXT NOT NULL, action TEXT NOT NULL, description TEXT NOT NULL,
        PRIMARY KEY (draft_id, revision)
    )''')


def create_draft(db: Connection, revision: ProblemRevision, student: str) -> int:
    draft_id = insert_draft(db, revision.id, student)
    root = create_root(db, draft_id)
    for index, formula in enumerate(revision.spec.premises, 1):
        add_assumption(db, draft_id, root, f'前提 {index}', formula)
    return draft_id


def apply_edit(db: Connection, draft_id: int, editor: str, action: str, **fields) -> EditRecord:
    if action == 'add_block':
        add_block(db, draft_id, fields['parent'], fields['label'])
        description = f"新增块 {fields['label'].strip()}"
    elif action == 'move_block':
        move_block(db, draft_id, fields['block'], fields['parent'])
        description = f"移动块 #{fields['block']}"
    elif action == 'add_step':
        step_id = add_step(db, draft_id, fields['block'], fields['formula'], fields['rule'], fields['note'])
        description = f'新增步骤 #{step_id}'
    elif action == 'update_step':
        update_step(db, draft_id, fields['step'], fields['formula'], fields['rule'], fields['note'])
        description = f"更新步骤 #{fields['step']}"
    elif action == 'move_step':
        move_step(db, draft_id, fields['step'], fields['block'])
        description = f"移动步骤 #{fields['step']}"
    elif action == 'add_assumption':
        add_assumption(db, draft_id, fields['block'], fields['name'], fields['formula'])
        description = f"录入声明 {fields['name'].strip()}"
    elif action == 'rename_assumption':
        rename_assumption(db, draft_id, fields['assumption'], fields['name'])
        description = f"将声明改名为 {fields['name'].strip()}"
    elif action == 'remove_assumption':
        remove_assumption(db, draft_id, fields['assumption'])
        description = '删除声明'
    elif action == 'replace_assumption':
        replace_assumption(db, draft_id, fields['assumption'], fields['name'], fields['formula'])
        description = f"替换声明为 {fields['name'].strip()}"
    else:
        raise ValueError('未知编辑动作。')
    record = EditRecord(advance_revision(db, draft_id), editor, action, description)
    db.execute('INSERT INTO draft_edits VALUES (?, ?, ?, ?, ?)',
               (draft_id, record.revision, record.editor, record.action, record.description))
    return record


def list_edits(db: Connection, draft_id: int) -> tuple[EditRecord, ...]:
    rows = db.execute('''SELECT revision, editor, action, description FROM draft_edits
                           WHERE draft_id = ? ORDER BY revision''', (draft_id,))
    return tuple(EditRecord(*row) for row in rows)
