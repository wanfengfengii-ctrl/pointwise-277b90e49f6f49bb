"""独立的分条讲评核验网页。

该站点只使用讲评员事先可信保存的验单文本和逐条录入的证条代码，
拥有自己的核验台数据库，不导入证题台应用、不打开 workshop 数据库，
因此原证题台停用后仍可单独运行：

    python3 -B -m commentary.verify_server serve --host 127.0.0.1 --port 8010

首页为 ``http://127.0.0.1:8010/``。
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
import re
import secrets
import sqlite3
from urllib.parse import parse_qs

from commentary.verify import (
    DUPLICATE_SLIP,
    MANIFEST_INVALID,
    PAIR_COMPARED,
    WAITING_SECOND,
    EntryOutcome,
    compare_slips,
    inspect_slip,
    is_duplicate,
    load_manifest,
)
from commentary.tokens import TokenError
from reasoning.rules import RULE_LABELS
from web.layout import Page, STYLE, h, render_messages

MAX_VERIFY_FORM_BYTES = 65536
BENCH_TOKEN_RE = r'[A-Za-z0-9_-]{12,64}'
BENCH_PAGE_ROUTE = re.compile(r'/verify/bench/(' + BENCH_TOKEN_RE + r')')
BENCH_CHECK_ROUTE = re.compile(r'/verify/bench/(' + BENCH_TOKEN_RE + r')/check')
BENCH_TOKEN_FULL = re.compile(BENCH_TOKEN_RE)


@dataclass(frozen=True)
class VerifyRequest:
    method: str
    path: str
    fields: dict[str, list[str]]

    def one(self, key: str) -> str:
        values = self.fields.get(key)
        return values[0] if values else ''


def verify_connection(path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_verify_database(path) -> None:
    with closing(verify_connection(path)) as db:
        db.execute('''CREATE TABLE IF NOT EXISTS verify_benches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token TEXT NOT NULL UNIQUE,
            round_no TEXT NOT NULL,
            manifest_count INTEGER NOT NULL,
            manifest_text TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS verify_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bench_id INTEGER NOT NULL REFERENCES verify_benches(id),
            seq INTEGER NOT NULL,
            code TEXT NOT NULL,
            round_no TEXT NOT NULL,
            slot INTEGER NOT NULL,
            conclusion TEXT NOT NULL,
            rule TEXT NOT NULL,
            source_tag TEXT NOT NULL,
            nonce TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE (bench_id, seq)
        )''')
        db.commit()


def _read_request(environ) -> VerifyRequest:
    method = environ['REQUEST_METHOD'].upper()
    if method == 'POST':
        content_type = environ.get('CONTENT_TYPE', '').split(';', 1)[0].strip().lower()
        if content_type != 'application/x-www-form-urlencoded':
            raise ValueError('请提交网页表单。')
        length = int(environ.get('CONTENT_LENGTH') or '0')
        if not 0 <= length <= MAX_VERIFY_FORM_BYTES:
            raise ValueError('表单大小超出限制。')
        data = environ['wsgi.input'].read(length).decode('utf-8')
    else:
        data = environ.get('QUERY_STRING', '')
    fields = parse_qs(data, keep_blank_values=True, errors='strict', max_num_fields=200)
    return VerifyRequest(method, environ['PATH_INFO'], fields)


def render_verify_layout(title: str, body: str) -> str:
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{h(title)} · 分条讲评核验站</title>
<style>{STYLE}</style></head><body><header><div><a class="brand" href="/">青禾分条讲评核验站</a>
<span class="meta">独立核验 · 不连接证题台或原卷</span></div></header><main><h1>{h(title)}</h1>{body}</main></body></html>'''


def _error_page(message: str, status: str = '400 Bad Request', code: str = '') -> Page:
    body = render_messages([message], error=True, code=code) + '<p><a href="/">返回核验站首页</a></p>'
    return Page(render_verify_layout('无法办理', body), status)


def render_home(db, *, manifest_text: str = '', error: str = '', code: str = '') -> Page:
    benches = db.execute('''SELECT b.token, b.round_no, b.manifest_count,
                                   (SELECT COUNT(*) FROM verify_entries e WHERE e.bench_id = b.id) AS entry_count
                              FROM verify_benches b ORDER BY b.id DESC LIMIT 20''').fetchall()
    bench_items = ''.join(
        f'<li><a href="/verify/bench/{h(row["token"])}">讲评 {h(row["round_no"])}</a> · '
        f'验单 {row["manifest_count"]} 条 · 已验真录入 {row["entry_count"]} 条</li>'
        for row in benches) or '<li class="meta">还没有核验台。</li>'
    load_form = (
        '<form method="post" action="/verify/load">'
        '<label>验单材料（事先可信保存的验单 JSON 全文）'
        f'<textarea name="manifest" rows="8" required maxlength="8000" '
        f'placeholder="粘贴验单 JSON">{h(manifest_text)}</textarea></label>'
        '<button>载入验单，开核验台</button></form>'
    )
    body = (
        '<section class="panel"><h2>逐条核验实收证条</h2>'
        '<p>本页只使用你事先可信保存的验单和收到的证条代码，不需要访问证题台或原卷。'
        '先载入验单，再逐条录入证条：单条验真后显示“待第二条”；两张不同的同轮证条'
        '均验过后，按交卷时实际使用的声明判同源或异源。错轮、篡改、同一条充作两条均拒绝比较。</p>'
        + render_messages([error], error=True, code=code)
        + load_form + '</section>'
        f'<section class="panel"><h2>已有核验台</h2><ul data-bench-list>{bench_items}</ul></section>'
        '<section class="panel"><h2>材料边界</h2><p class="meta">验单与证条只含讲评号、轮内步号、'
        '结论、规则和核验材料；页面不会出现学员、原声明号、块路径、备注或未到证条的内容。</p></section>'
    )
    status = '422 Unprocessable Entity' if error else '200 OK'
    return Page(render_verify_layout('分条讲评核验', body), status)


def _entry_info_rows(entries) -> str:
    items = []
    for row in entries:
        label = RULE_LABELS.get(row['rule'], row['rule'])
        items.append(
            f'<li data-verified-slip="{row["slot"]}" data-entry-id="{row["id"]}" '
            f'data-slip-code="{h(row["code"])}">'
            f'<p><strong>讲评号</strong> <span data-field="round">{h(row["round_no"])}</span> · '
            f'<strong>轮内步号</strong> <span data-field="slot">{row["slot"]}</span> · '
            f'<strong>结论</strong> <code data-field="conclusion">{h(row["conclusion"])}</code> · '
            f'<strong>规则</strong> <span data-field="rule">{h(label)}</span></p>'
            f'<details><summary>查看证条代码</summary><code class="slip-code">{h(row["code"])}</code></details>'
            '</li>'
        )
    return '<ol data-verified-list>' + ''.join(items) + '</ol>'


def _pair_rows(entries) -> str:
    rows = []
    infos = [_row_to_info(row) for row in entries]
    for i in range(len(infos)):
        for j in range(i + 1, len(infos)):
            verdict = compare_slips(infos[i], infos[j])
            css = 'notice' if verdict.code == 'same_source' else 'error'
            rows.append(
                f'<li class="pair-row {verdict.code}" data-pair-a="{verdict.slot_a}" '
                f'data-pair-b="{verdict.slot_b}" data-verdict="{verdict.code}">'
                f'<div class="{css}" role="status">{h(verdict.message)}'
                f'<p><strong>比对结论：{h(verdict.label)}</strong></p></div></li>'
            )
    if not rows:
        return '<p class="meta" data-pair-empty>已验真证条不足两张，尚不能比较；请录入第二条不同的同轮证条。</p>'
    return '<ul data-pair-list>' + ''.join(rows) + '</ul>'


def _row_to_info(row):
    from commentary.verify import SlipInfo
    return SlipInfo(code=row['code'], number=row['round_no'], slot=row['slot'],
                    conclusion=row['conclusion'], rule=row['rule'],
                    source_tag=row['source_tag'], nonce=row['nonce'])


def _feedback_banner(feedback: EntryOutcome | None, entries) -> str:
    if feedback is None:
        return ''
    if feedback.ok and feedback.code == WAITING_SECOND:
        return (f'<div class="notice" role="status" data-verify-result="{WAITING_SECOND}" '
                f'data-slip-slot="{feedback.info.slot}"><p>{h(feedback.message)}</p>'
                '<p><strong>状态：验真通过，待第二条。</strong></p></div>')
    if feedback.ok:
        newest = feedback.info
        prior = [_row_to_info(row) for row in entries if row['slot'] != newest.slot]
        lines = []
        for prior_info in prior:
            verdict = compare_slips(newest, prior_info)
            lines.append(
                f'<p data-new-pair data-pair-a="{verdict.slot_a}" data-pair-b="{verdict.slot_b}" '
                f'data-verdict="{verdict.code}">第 {newest.slot} 条与第 {prior_info.slot} 条：'
                f'<strong>{h(verdict.label)}</strong>（{h(verdict.message)}）</p>'
            )
        return (f'<div class="notice" role="status" data-verify-result="{PAIR_COMPARED}" '
                f'data-slip-slot="{newest.slot}">{"".join(lines)}</div>')
    return (f'<div class="error" role="alert" data-verify-result="{h(feedback.code)}">'
            f'<p>{h(feedback.message)}</p></div>')


def render_bench(db, bench_row, *, feedback: EntryOutcome | None = None,
                 status: str = '200 OK') -> Page:
    entries = db.execute('SELECT * FROM verify_entries WHERE bench_id = ? ORDER BY seq, id',
                         (bench_row['id'],)).fetchall()
    body = (
        f'<section class="panel" data-bench="{h(bench_row["token"])}" '
        f'data-round="{h(bench_row["round_no"])}" data-manifest-count="{bench_row["manifest_count"]}">'
        f'<h2>讲评 {h(bench_row["round_no"])} 核验台</h2>'
        f'<p class="meta">验单已可信载入 · 本轮证条共 {bench_row["manifest_count"]} 张 · '
        f'已验真录入 {len(entries)} 张</p>'
        + _feedback_banner(feedback, entries)
        + '<form method="post" action="/verify/bench/' + h(bench_row['token']) + '/check">'
        '<label>录入实收证条代码'
        '<input name="slip" required maxlength="4000" autocomplete="off" '
        'placeholder="粘贴证条上的 QHSLIP1 代码"></label>'
        '<button>验真并录入</button></form>'
        '<p><a href="/">返回首页 / 载入另一张验单</a></p></section>'
        f'<section class="panel"><h2>已验真证条（只显示允许字段）</h2>{_entry_info_rows(entries)}</section>'
        f'<section class="panel"><h2>同源 / 异源比对</h2>{_pair_rows(entries)}</section>'
    )
    return Page(render_verify_layout(f'核验台 {bench_row["round_no"]}', body), status)


def _get_bench(db, token: str):
    if not token or BENCH_TOKEN_FULL.fullmatch(token) is None:
        return None
    return db.execute('SELECT * FROM verify_benches WHERE token = ?', (token,)).fetchone()


def handle_load(db, request: VerifyRequest) -> Page:
    manifest_text = request.one('manifest')
    try:
        manifest = load_manifest(manifest_text)
    except TokenError as exc:
        return render_home(db, manifest_text=manifest_text, error=str(exc), code=exc.code)
    token = secrets.token_urlsafe(18)
    db.execute('''INSERT INTO verify_benches (token, round_no, manifest_count, manifest_text)
                  VALUES (?, ?, ?, ?)''',
               (token, manifest.number, manifest.count, manifest_text))
    db.commit()
    return Page('', '303 See Other', f'/verify/bench/{token}')


def handle_bench_get(db, token: str) -> Page:
    bench = _get_bench(db, token)
    if bench is None:
        return _error_page('找不到这个核验台，请重新载入事先保存的验单。', '404 Not Found', 'bench_missing')
    return render_bench(db, bench)


def handle_check(db, token: str, request: VerifyRequest, *, bench_field: str = '') -> Page:
    bench_token = token or request.one(bench_field or 'bench')
    bench = _get_bench(db, bench_token)
    if bench is None:
        return _error_page('找不到这个核验台，请重新载入验单。', '404 Not Found', 'bench_missing')
    try:
        manifest = load_manifest(bench['manifest_text'])
    except TokenError:
        return _error_page('核验台保存的验单已损坏，请重新载入验单。', '422 Unprocessable Entity',
                           MANIFEST_INVALID)
    outcome = inspect_slip(manifest, request.one('slip'))
    if not outcome.ok:
        status = '409 Conflict' if outcome.code in {DUPLICATE_SLIP, 'wrong_round'} else '422 Unprocessable Entity'
        return render_bench(db, bench, feedback=outcome, status=status)
    info = outcome.info
    entries = db.execute('SELECT * FROM verify_entries WHERE bench_id = ? ORDER BY seq, id',
                         (bench['id'],)).fetchall()
    existing = [_row_to_info(row) for row in entries]
    if is_duplicate(info, existing):
        duplicate = EntryOutcome(False, DUPLICATE_SLIP,
                                 f'第 {info.slot} 条证条已经录入过；不能拿同一条证条充作两条，'
                                 '本次不产生比对。请录入另一张不同的同轮证条。', info)
        return render_bench(db, bench, feedback=duplicate, status='409 Conflict')
    next_seq = (db.execute('SELECT COALESCE(MAX(seq), 0) + 1 FROM verify_entries WHERE bench_id = ?',
                            (bench['id'],)).fetchone()[0])
    db.execute('''INSERT INTO verify_entries
                  (bench_id, seq, code, round_no, slot, conclusion, rule, source_tag, nonce)
                  VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
               (bench['id'], next_seq, info.code, info.number, info.slot, info.conclusion,
                info.rule, info.source_tag, info.nonce))
    db.commit()
    entries = db.execute('SELECT * FROM verify_entries WHERE bench_id = ? ORDER BY seq, id',
                         (bench['id'],)).fetchall()
    if len(entries) == 1:
        feedback = EntryOutcome(True, WAITING_SECOND,
                                f'第 {info.slot} 条证条验真通过，显示的结论与规则与验单绑定材料一致。',
                                info)
    else:
        feedback = EntryOutcome(True, PAIR_COMPARED, '两张不同的同轮证条均已验真，已按冻结的实际声明比对。', info)
    return render_bench(db, bench, feedback=feedback, status='200 OK')


def create_verify_app(db_path):
    def application(environ, start_response):
        try:
            request = _read_request(environ)
        except (ValueError, UnicodeError):
            page = _error_page('请求参数或表单格式无法读取。', '400 Bad Request', 'bad_request')
        else:
            try:
                with closing(verify_connection(db_path)) as db:
                    page = _dispatch(db, request)
            except sqlite3.OperationalError as exc:
                if getattr(exc, 'sqlite_errorcode', 0) & 255 not in (
                        sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
                page = _error_page('核验库正忙，请稍后重试。', '503 Service Unavailable', 'busy')
        payload = page.body.encode('utf-8')
        headers = [('Content-Type', page.content_type), ('Content-Length', str(len(payload))),
                   ('Cache-Control', 'no-store')]
        if page.location is not None:
            headers.append(('Location', page.location))
        start_response(page.status, headers)
        return [payload]

    return application


def _dispatch(db, request: VerifyRequest) -> Page:
    path, method = request.path, request.method
    if path == '/' and method == 'GET':
        return render_home(db)
    if path in {'/verify/load', '/load'} and method == 'POST':
        return handle_load(db, request)
    bench_match = BENCH_PAGE_ROUTE.fullmatch(path)
    if bench_match and method == 'GET':
        return handle_bench_get(db, bench_match.group(1))
    check_match = BENCH_CHECK_ROUTE.fullmatch(path)
    if check_match and method == 'POST':
        return handle_check(db, check_match.group(1), request)
    if path in {'/verify/check', '/verify/entry', '/check'} and method == 'POST':
        return handle_check(db, '', request, bench_field='bench')
    if path == '/health' and method == 'GET':
        return Page('ok', '200 OK', content_type='text/plain; charset=utf-8')
    return _error_page('找不到这个核验页面。', '404 Not Found', 'not_found')
