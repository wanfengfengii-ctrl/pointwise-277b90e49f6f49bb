import re
from sqlite3 import Connection

from lesson.problems import ProblemSpec, validate_problem
from lesson.versions import ProblemRevision, load_revision, store_revision

SESSION_KEY = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}')


def initialize_sessions(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS lesson_sessions (
        session TEXT PRIMARY KEY, revision_id INTEGER NOT NULL REFERENCES problem_revisions(id)
    )''')


def validate_session_key(session: str) -> None:
    if not SESSION_KEY.fullmatch(session):
        raise ValueError('课次号须使用 1–40 个字母、数字、下划线或连字符，并以字母或数字开头。')


def open_session(db: Connection, session: str, spec: ProblemSpec) -> ProblemRevision:
    validate_session_key(session)
    validate_problem(spec)
    revision = store_revision(db, session, spec)
    db.execute('''INSERT INTO lesson_sessions (session, revision_id) VALUES (?, ?)
        ON CONFLICT(session) DO UPDATE SET revision_id = excluded.revision_id''',
        (session, revision.id))
    return revision


def get_open_session(db: Connection, session: str) -> ProblemRevision | None:
    row = db.execute('SELECT revision_id FROM lesson_sessions WHERE session = ?', (session,)).fetchone()
    return None if row is None else load_revision(db, row['revision_id'])
