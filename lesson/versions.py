import json
from dataclasses import dataclass
from sqlite3 import Connection

from lesson.problems import ProblemSpec


@dataclass(frozen=True)
class ProblemRevision:
    id: int
    session: str
    spec: ProblemSpec


def initialize_versions(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS problem_revisions (
        id INTEGER PRIMARY KEY, session TEXT NOT NULL, title TEXT NOT NULL,
        premises TEXT NOT NULL, conclusion TEXT NOT NULL, rules TEXT NOT NULL
    )''')


def store_revision(db: Connection, session: str, spec: ProblemSpec) -> ProblemRevision:
    row = db.execute('''INSERT INTO problem_revisions
        (session, title, premises, conclusion, rules) VALUES (?, ?, ?, ?, ?)''',
        (session, spec.title, json.dumps(spec.premises), spec.conclusion, json.dumps(spec.rules)))
    return ProblemRevision(row.lastrowid, session, spec)


def load_revision(db: Connection, revision_id: int) -> ProblemRevision:
    row = db.execute('SELECT * FROM problem_revisions WHERE id = ?', (revision_id,)).fetchone()
    if row is None:
        raise LookupError('找不到题版。')
    spec = ProblemSpec(row['title'], tuple(json.loads(row['premises'])),
                       row['conclusion'], tuple(json.loads(row['rules'])))
    return ProblemRevision(row['id'], row['session'], spec)
