from dataclasses import dataclass
import json
from sqlite3 import Connection

from reasoning.checking import CheckedProof
from reasoning.scope import block_path
from submission.receipts import Receipt, make_receipt


@dataclass(frozen=True)
class FrozenProof:
    draft_id: int
    revision: int
    student: str
    problem: dict
    blocks: tuple[dict, ...]
    steps: tuple[dict, ...]


def initialize_records(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS proof_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        draft_id INTEGER NOT NULL REFERENCES drafts(id), payload TEXT NOT NULL
    )''')


def freeze_proof(checked: CheckedProof) -> FrozenProof:
    draft = checked.draft
    problem = checked.problem
    blocks = []
    for block in draft.ordered_blocks():
        assumptions = [
            {'id': item.id, 'position': item.position, 'name': item.name, 'formula': item.formula}
            for item in draft.assumptions.values() if item.block_id == block.id
        ]
        blocks.append({'id': block.id, 'parent_id': block.parent_id, 'position': block.position,
                       'path': block_path(draft, block.id), 'assumptions': assumptions})
    steps = []
    for result in checked.steps:
        step = result.step
        source = result.source
        if source is None:
            raise ValueError('已查证明的步骤缺少出处。')
        origin = {'id': source.id, 'block_id': source.block_id, 'name': source.name,
                  'formula': source.formula, 'path': block_path(draft, source.block_id)}
        steps.append({'id': step.id, 'block_id': step.block_id, 'position': step.position,
                      'formula': step.formula, 'rule': step.rule, 'note': step.note, 'origin': origin})
    frozen_problem = {'id': problem.id, 'session': problem.session, 'title': problem.spec.title,
                      'premises': problem.spec.premises, 'conclusion': problem.spec.conclusion,
                      'rules': problem.spec.rules}
    return FrozenProof(draft.id, draft.revision, draft.student, frozen_problem, tuple(blocks), tuple(steps))


def store_record(db: Connection, proof: FrozenProof) -> Receipt:
    payload = {'draft_id': proof.draft_id, 'revision': proof.revision, 'student': proof.student,
               'problem': proof.problem, 'blocks': proof.blocks, 'steps': proof.steps}
    row = db.execute('INSERT INTO proof_records (draft_id, payload) VALUES (?, ?)',
                     (proof.draft_id, json.dumps(payload, ensure_ascii=False)))
    origins = tuple({'step_id': step['id'], **step['origin']} for step in proof.steps)
    return make_receipt(row.lastrowid, origins)


def load_record(db: Connection, record_id: int) -> FrozenProof | None:
    row = db.execute('SELECT payload FROM proof_records WHERE id = ?', (record_id,)).fetchone()
    if row is None:
        return None
    data = json.loads(row['payload'])
    return FrozenProof(data['draft_id'], data['revision'], data['student'], data['problem'],
                       tuple(data['blocks']), tuple(data['steps']))
