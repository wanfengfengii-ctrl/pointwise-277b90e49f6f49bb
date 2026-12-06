import argparse
from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server

from draft.assumptions import initialize_assumptions
from draft.blocks import initialize_blocks
from draft.revisions import initialize_revisions
from draft.steps import initialize_steps
from draft.workspace import initialize_workspace, read_workspace
from commentary.rounds import initialize_commentary
from lesson.enrollment import enter_session, initialize_enrollments
from lesson.problems import ProblemSpec
from lesson.sessions import get_open_session, initialize_sessions, open_session
from lesson.versions import initialize_versions
from reasoning.references import initialize_references
from submission.records import initialize_records
from submission.review import review_submission
from web.commentary_pages import (
    handle_manifest_export,
    handle_round_claim,
    handle_create_round,
    handle_slip_export,
)
from web.layout import Page, href, identifier, link, render_layout, render_messages
from web.lesson_pages import handle_enter, handle_open, render_lesson_page
from web.proof_editor import handle_check, handle_edit, render_proof_editor
from web.reference_forms import handle_choose
from web.submission_pages import handle_review, handle_submit

SAMPLE = Path(__file__).resolve().parents[1] / 'sample' / 'workshop.json'
DRAFT_ROUTE = re.compile(r'/draft/([0-9]+)(?:/(edit|check|submit)|/steps/([0-9]+)/choose)?')
COMMENTARY_ROUTE = re.compile(
    r'/commentary(?:/(J-[0-9]{6,19})?(?:/(manifest)|/slips/([0-9]{1,2}))?)?$'
)
MAX_FORM_BYTES = 262144


@dataclass(frozen=True)
class RequestContext:
    method: str
    path: str
    role: str
    fields: dict[str, list[str]]

    def many(self, key: str) -> tuple[str, ...]:
        return tuple(self.fields.get(key, ()))

    def one(self, key: str) -> str:
        values = self.fields.get(key)
        return values[0] if values else ''


def _connection(path) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


@contextmanager
def _transaction(db, *, write: bool):
    db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize_database(path) -> None:
    with closing(_connection(path)) as db, _transaction(db, write=True):
        for initialize in (initialize_versions, initialize_sessions, initialize_workspace, initialize_blocks,
                           initialize_assumptions, initialize_steps, initialize_revisions, initialize_enrollments,
                           initialize_references, initialize_records, initialize_commentary):
            initialize(db)
        db.execute('''CREATE TABLE IF NOT EXISTS seed_samples (
            sample_key TEXT PRIMARY KEY, draft_id INTEGER NOT NULL REFERENCES drafts(id)
        )''')


def seed_workshop(path) -> int:
    initialize_database(path)
    sample = json.loads(SAMPLE.read_text(encoding='utf-8'))
    with closing(_connection(path)) as db, _transaction(db, write=True):
        prior = db.execute('SELECT draft_id FROM seed_samples WHERE sample_key = ?', (sample['key'],)).fetchone()
        if prior is not None:
            return prior['draft_id']
        session = sample['session']
        if get_open_session(db, session) is None:
            spec = ProblemSpec(sample['title'], tuple(sample['premises']), sample['conclusion'], tuple(sample['rules']))
            open_session(db, session, spec)
        draft_id = enter_session(db, session, sample['student'])
        db.execute('INSERT INTO seed_samples VALUES (?, ?)', (sample['key'], draft_id))
        return draft_id


def _request(environ) -> RequestContext:
    method = environ['REQUEST_METHOD'].upper()
    if method == 'POST':
        content_type = environ.get('CONTENT_TYPE', '').split(';', 1)[0].strip().lower()
        if content_type != 'application/x-www-form-urlencoded':
            raise ValueError('请提交原网页表单。')
        length = int(environ.get('CONTENT_LENGTH') or '0')
        if not 0 <= length <= MAX_FORM_BYTES:
            raise ValueError('表单大小超出限制。')
        data = environ['wsgi.input'].read(length).decode('utf-8')
    else:
        data = environ.get('QUERY_STRING', '')
    fields = parse_qs(data, keep_blank_values=True, errors='strict', max_num_fields=1000)
    role = fields.get('role', ['student'])[0]
    if role not in {'teacher', 'student'}:
        raise ValueError('课堂视图须为学员或教师。')
    return RequestContext(method, environ['PATH_INFO'], role, fields)


def _error(status: str, message: str, role: str = 'student') -> Page:
    contents = render_messages([message], error=True) + link('/', '返回课次入口')
    return Page(render_layout('无法办理', contents, role), status)


def _dispatch(db, request: RequestContext) -> Page:
    path, method, role = request.path, request.method, request.role
    if path == '/' and method == 'GET':
        session = request.one('session')
        return render_lesson_page(session, opened=get_open_session(db, session), role=role)
    if path in {'/open', '/enter', '/review'}:
        methods = {'/open': 'POST', '/enter': 'POST', '/review': 'GET'}
        roles = {'/open': 'teacher', '/enter': 'student', '/review': 'teacher'}
        handlers = {'/open': handle_open, '/enter': handle_enter, '/review': handle_review}
        if method != methods[path]:
            return _error('405 Method Not Allowed', '此操作的请求方法不正确。', role)
        if role != roles[path]:
            return _error('403 Forbidden', '请切换到该操作对应的课堂视图。', role)
        return handlers[path](db, request)
    if path == '/review/round' and method == 'POST':
        if role != 'teacher':
            return _error('403 Forbidden', '请切换到教师视图开讲评。', role)
        review_result = review_submission(db, request.one('number'))
        return handle_create_round(db, request, review_result)
    commentary_route = COMMENTARY_ROUTE.fullmatch(path)
    if commentary_route is not None:
        if method != 'GET':
            return _error('405 Method Not Allowed', '此操作的请求方法不正确。', role)
        if role != 'teacher':
            return _error('403 Forbidden', '请切换到教师视图复领讲评件。', role)
        round_text = commentary_route.group(1) or ''
        export_kind = commentary_route.group(2)
        slot_text = commentary_route.group(3)
        if export_kind == 'manifest':
            return handle_manifest_export(db, round_text)
        if slot_text is not None:
            return handle_slip_export(db, round_text, int(slot_text))
        return handle_round_claim(db, request, round_text)
    route = DRAFT_ROUTE.fullmatch(path)
    if route is None:
        return _error('404 Not Found', '找不到这个页面。', role)
    try:
        draft_id = identifier(route[1], '草稿号')
        step_id = None if route[3] is None else identifier(route[3], '步骤号')
    except ValueError as exc:
        return _error('404 Not Found', str(exc), role)
    if step_id is not None and method in {'GET', 'POST'}:
        if method == 'POST' and role != 'student':
            return _error('403 Forbidden', '请在学员视图选择依据。', role)
        return handle_choose(db, request, draft_id, step_id)
    action = route[2]
    if step_id is None and action is None and method == 'GET':
        return render_proof_editor(db, read_workspace(db, draft_id), role)
    if action == 'check' and method == 'GET':
        return handle_check(db, request, draft_id)
    if action == 'edit' and method == 'POST':
        return handle_edit(db, request, draft_id)
    if action == 'submit' and method == 'POST':
        if role != 'student':
            return _error('403 Forbidden', '请在学员视图交卷。', role)
        return handle_submit(db, request, draft_id)
    return _error('405 Method Not Allowed', '此操作的请求方法不正确。', role)


def create_app(path):
    def application(environ, start_response):
        try:
            request = _request(environ)
        except (ValueError, UnicodeError):
            page = _error('400 Bad Request', '请求参数、表单格式或大小无法读取。')
        else:
            try:
                with closing(_connection(path)) as db, _transaction(db, write=request.method == 'POST'):
                    page = _dispatch(db, request)
            except LookupError as exc:
                page = _error('404 Not Found', str(exc), request.role)
            except sqlite3.OperationalError as exc:
                if getattr(exc, 'sqlite_errorcode', 0) & 255 not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
                page = _error('503 Service Unavailable', '工作台正忙，请保留此页并稍后重试。', request.role)
        payload = page.body.encode('utf-8')
        headers = [('Content-Type', page.content_type), ('Content-Length', str(len(payload))),
                   ('Cache-Control', 'no-store')]
        for name, value in page.headers:
            headers.append((name, value))
        if page.location is not None:
            headers.append(('Location', page.location))
        start_response(page.status, headers)
        return [payload]
    return application


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='青禾社区数学讲习班证题台')
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init', help='建表并装入课堂样例')
    serve = commands.add_parser('serve', help='启动本地网页服务')
    for command in (init, serve):
        command.add_argument('--db', type=Path, default=Path('workshop.sqlite3'))
    serve.add_argument('--port', type=int, default=8000)
    args = parser.parse_args(argv)
    if args.command == 'init':
        draft_id = seed_workshop(args.db)
        print(f'课堂样例已就绪。草稿入口 {href(f"/draft/{draft_id}", role="student")}')
        return 0
    initialize_database(args.db)
    with make_server('127.0.0.1', args.port, create_app(args.db)) as server:
        print(f'青禾证题台 http://127.0.0.1:{server.server_port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
