from sqlite3 import Connection

from draft.revisions import create_draft
from lesson.sessions import get_open_session, validate_session_key


def initialize_enrollments(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS enrollments (
        session TEXT NOT NULL REFERENCES lesson_sessions(session), student TEXT NOT NULL,
        draft_id INTEGER NOT NULL UNIQUE REFERENCES drafts(id), PRIMARY KEY (session, student)
    )''')


def find_enrollment(db: Connection, session: str, student: str) -> int | None:
    row = db.execute('SELECT draft_id FROM enrollments WHERE session = ? AND student = ?',
                     (session, student)).fetchone()
    return None if row is None else row['draft_id']


def enter_session(db: Connection, session: str, student: str) -> int:
    validate_session_key(session)
    if not student.strip() or len(student) > 80:
        raise ValueError('学员姓名须填写，最多 80 字。')
    existing = find_enrollment(db, session, student)
    if existing is not None:
        return existing
    revision = get_open_session(db, session)
    if revision is None:
        raise ValueError('该课次尚未开放。')
    draft_id = create_draft(db, revision, student)
    db.execute('INSERT INTO enrollments VALUES (?, ?, ?)', (session, student, draft_id))
    return draft_id
