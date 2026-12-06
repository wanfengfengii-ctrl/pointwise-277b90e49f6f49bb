"""证题台教师侧的分条讲评页面：复阅页选步、发行页、按讲评号复领与导出。

这里是可信的教师工作台，页面可以链接回原复阅件；但每张匿名证条卡片
只渲染允许随证条交付的四个字段（讲评号、轮内步号、结论、规则）加上
供独立核验站录入的不透明代码。
"""

from __future__ import annotations

from sqlite3 import Connection

from commentary.rounds import CommentaryRound, load_round, parse_round_number
from commentary.verify import load_manifest
from commentary.tokens import TokenError
from reasoning.rules import RULE_LABELS
from web.layout import Page, h, href, link, post_form, render_layout, render_messages

ROUND_CLAIM_PATH = '/commentary'


def rule_label(rule: str) -> str:
    return RULE_LABELS.get(rule, rule or '未选规则')


def render_round_selection(proof, number: str) -> str:
    options = []
    for paper_order, step in enumerate(proof.steps, 1):
        options.append(
            f'<label class="choice"><input type="checkbox" name="round_steps" '
            f'value="{h(step["id"])}" data-round-step="{h(step["id"])}" '
            f'data-paper-order="{paper_order}"> '
            f'卷内第 {paper_order} 步 · 步骤 #{h(step["id"])} · '
            f'<code>{h(step["formula"])}</code> · {h(rule_label(step["rule"]))}</label>'
        )
    body = (
        '<fieldset><legend>勾选要分成匿名证条的步骤（2–8 步）</legend>'
        + ''.join(options)
        + '</fieldset>'
        '<p class="meta">轮内步号按卷内顺序（块树前序、块内保存次序）编号，'
        '与勾选先后无关；同源关系按交卷冻结时实际采用的声明判定。</p>'
    )
    return (
        f'<section class="panel" data-round-select="{h(number)}">'
        '<h2>开一轮分条讲评</h2>'
        '<p>从这份已交卷选择两至八步，发行一张验单和可分别交付的匿名证条；'
        '证条只含讲评号、轮内步号、结论与规则。</p>'
        + post_form('/review/round', 'teacher', body, '开一轮讲评', number=number)
        + '</section>'
    )


def _slip_card(round_: CommentaryRound, slip) -> str:
    return (
        f'<section class="panel slip" data-slip-round="{h(round_.number)}" '
        f'data-slip-slot="{slip.slot}" data-slip-code="{h(slip.code)}">'
        f'<h3>证条 · {h(round_.number)} · 轮内第 {slip.slot} 条</h3>'
        '<dl class="slip-fields">'
        f'<dt>讲评号</dt><dd data-field="round">{h(round_.number)}</dd>'
        f'<dt>轮内步号</dt><dd data-field="slot">{slip.slot}</dd>'
        f'<dt>结论</dt><dd data-field="conclusion"><code>{h(slip.conclusion)}</code></dd>'
        f'<dt>规则</dt><dd data-field="rule">{h(rule_label(slip.rule))}</dd>'
        '</dl>'
        '<label class="slip-code-label">证条代码（交付讲评员，在独立核验站逐条录入）'
        f'<textarea readonly rows="3" data-slip-code-text maxlength="4000">{h(slip.code)}</textarea></label>'
        + link(href(f'/commentary/{round_.number}/slips/{slip.slot}', role='teacher'),
               '下载此证条代码')
        + '</section>'
    )


def render_round_page(round_: CommentaryRound, *, status: str = '200 OK',
                       notice: str = '') -> Page:
    claim_url = href(f'/commentary/{round_.number}', role='teacher')
    review_url = href('/review', role='teacher', number=round_.receipt_number)
    manifest_url = href(f'/commentary/{round_.number}/manifest', role='teacher')
    parts = [
        f'<section class="panel" data-round="{h(round_.number)}" data-round-count="{round_.count}">'
        f'<h2>讲评轮 {h(round_.number)}</h2>'
        f'<p class="meta">来源提交号 {h(round_.receipt_number)} · 发行内容已冻结，'
        '草稿改稿或服务重启后，按讲评号复领仍得到同一张验单和同一组证条。</p>'
        '<nav class="actions">'
        + link(claim_url, '复领页地址（按讲评号）')
        + link(review_url, '返回原复阅件')
        + link(manifest_url, '下载验单文件')
        + '</nav>'
        + render_messages([notice] if notice else [], code='round_ready')
        + '</section>',
        '<section class="panel" data-manifest-panel>'
        '<h2>验单（请讲评员事先可信保存）</h2>'
        '<p class="meta">验单是独立核验站的信任锚，只含讲评号、证条数量与轮核验密钥；'
        '不含学员、原声明号、块路径、备注，也不含未到证条的内容或来源对照。</p>'
        f'<label>验单全文（可复制保存为 JSON）<textarea readonly rows="8" '
        f'data-manifest-text data-manifest="{h(round_.manifest_text)}" '
        f'maxlength="8000">{h(round_.manifest_text)}</textarea></label>'
        + link(manifest_url, '下载验单 JSON')
        + '</section>',
        '<h2>匿名证条（按卷内顺序编号，可分别带走交付）</h2>',
    ]
    parts.extend(_slip_card(round_, slip) for slip in round_.slips)
    body = render_layout(f'讲评 {round_.number} · 证条发行', ''.join(parts), 'teacher')
    return Page(body, status)


def render_round_not_found(number: str) -> Page:
    message = f'找不到讲评号 {number or "（空）"}。请使用教师发行页给出的讲评号复领。'
    contents = render_messages([message], error=True, code='round_missing')
    contents += link('/', '返回课次入口')
    return Page(render_layout('讲评不存在', contents, 'teacher'), '404 Not Found')


def handle_create_round(db: Connection, request, review_result) -> Page:
    number = request.one('number').strip()
    proof = review_result.proof
    if proof is None:
        from web.submission_pages import render_review
        page = render_review(review_result, request.role,
                             error='找不到该提交号的冻结原卷，无法开讲评。', status='404 Not Found')
        return page
    from commentary.rounds import create_round
    record_id = review_result.record_id
    if record_id is None:
        from web.submission_pages import render_review
        return render_review(review_result, request.role,
                             error='提交号无法对应到冻结原卷，不能开讲评。', status='404 Not Found')
    try:
        round_ = create_round(db, proof, request.many('round_steps'), record_id=record_id)
    except (ValueError, LookupError) as exc:
        from web.submission_pages import render_review
        return render_review(review_result, request.role, error=str(exc),
                             status='422 Unprocessable Entity')
    claim = href(f'/commentary/{round_.number}', role='teacher')
    page = render_round_page(round_, status='201 Created', notice='讲评轮已发行：请保存验单，并分别交付各张证条。')
    return Page(page.body, '201 Created', claim)


def handle_round_claim(db: Connection, request, number: str) -> Page:
    number = (number or request.one('number')).strip()
    if parse_round_number(number) is None:
        return render_round_not_found(number)
    round_ = load_round(db, number)
    if round_ is None:
        return render_round_not_found(number)
    return render_round_page(round_)


def handle_manifest_export(db: Connection, number: str) -> Page:
    round_ = load_round(db, number)
    if round_ is None:
        return render_round_not_found(number)
    # 导出前再做一次载入校验，保证交付的验单可用。
    try:
        load_manifest(round_.manifest_text)
    except TokenError as exc:
        return render_round_not_found(number) if exc.code == 'manifest_invalid' else render_round_not_found(number)
    filename = f'qinghe-yanDan-{round_.number}.json'
    return Page(round_.manifest_text + '\n', '200 OK',
                content_type='application/json; charset=utf-8',
                headers=(('Content-Disposition', f'attachment; filename="{filename}"'),))


def handle_slip_export(db: Connection, number: str, slot: int) -> Page:
    round_ = load_round(db, number)
    if round_ is None:
        return render_round_not_found(number)
    slip = round_.slip(slot)
    if slip is None:
        return render_round_not_found(number)
    filename = f'qinghe-zhengTiao-{round_.number}-{slot}.txt'
    return Page(slip.code + '\n', '200 OK',
                content_type='text/plain; charset=utf-8',
                headers=(('Content-Disposition', f'attachment; filename="{filename}"'),))
