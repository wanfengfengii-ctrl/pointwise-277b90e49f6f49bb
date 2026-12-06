from collections import defaultdict

from reasoning.rules import RULE_LABELS
from submission.eligibility import submit_draft
from submission.review import review_submission
from web.commentary_pages import render_round_selection
from web.layout import Page, field, h, href, link, render_layout, render_messages, render_provenance
from web.proof_editor import render_proof_editor


def _origin(data: dict) -> str:
    return render_provenance(data['id'], data['block_id'], data['path'], data['name'], data['formula'])


def render_receipt(receipt, draft_id: int, role: str) -> Page:
    number = receipt.number
    review_url = href('/review', role='teacher', number=number)
    items = ''.join(f'<li data-receipt-step="{item["step_id"]}">步骤 #{item["step_id"]} · {_origin(item)}</li>'
                    for item in receipt.origins)
    body = (f'<section class="panel" data-receipt="{h(number)}"><h2>提交号 {h(number)}</h2>'
            f'<ol>{items}</ol><div class="actions">{link(review_url, "复阅固定件")}'
            + link(href(f'/draft/{draft_id}', role=role), '返回草稿') + '</div></section>')
    return Page(render_layout('已交卷', body, role), '201 Created', review_url)


def render_review(result, role: str, *, error: str = '', status: str = '200 OK') -> Page:
    search = ('<form method="get" action="/review"><input type="hidden" name="role" value="teacher">'
              + field('number', '提交号', result.number, required=True, limit=24) + '<button>复阅</button></form>')
    proof = result.proof
    if proof is None:
        if error:
            missing = render_messages([error], error=True, code='round_create_failed')
            return Page(render_layout('复阅交卷件', search + missing, role), status)
        if result.number:
            missing = render_messages(['找不到该提交号。'], error=True, code='receipt_missing')
            return Page(render_layout('复阅交卷件', search + missing, role), '404 Not Found')
        return Page(render_layout('复阅交卷件', search, role), '200 OK')
    problem = proof.problem
    parts = [f'<section class="panel" data-review="{h(result.number)}" data-frozen-revision="{proof.revision}" '
             f'data-frozen-problem="{problem["id"]}"><h2>{h(problem["title"])}</h2>',
             f'<p>{h(problem["session"])} · {h(proof.student)} · 题版 #{problem["id"]} · 草稿修订 {proof.revision}</p>',
             '<p>前提 ' + ('，'.join(f'<code>{h(value)}</code>' for value in problem['premises']) or '无') + '</p>',
             f'<p>结论 <code>{h(problem["conclusion"])}</code></p>',
             '<p>规则 ' + '、'.join(h(RULE_LABELS[rule]) for rule in problem['rules']) + '</p></section>']
    if error:
        parts.append(render_messages([error], error=True, code='round_create_failed'))
    parts.append(render_round_selection(proof, result.number))
    by_block = defaultdict(list)
    for step in proof.steps:
        by_block[step['block_id']].append(step)
    for block in proof.blocks:
        path = ' / '.join(block['path'])
        parts.append(f'<section class="panel block" data-frozen-block="{block["id"]}" '
                     f'data-frozen-parent="{block["parent_id"] or ""}" data-path="{h(path)}"><h2>{h(path)}</h2>')
        if block['assumptions']:
            parts.append('<h3>声明</h3><ul>')
            for item in block['assumptions']:
                parts.append(f'<li data-frozen-assumption="{item["id"]}">{h(item["name"])} · '
                             f'<code>{h(item["formula"])}</code> · #{item["id"]}</li>')
            parts.append('</ul>')
        for step in by_block[block['id']]:
            origin = _origin(step['origin'])
            parts.append(f'<article class="step" data-frozen-step="{step["id"]}" '
                         f'data-frozen-formula="{h(step["formula"])}" data-frozen-origin="{step["origin"]["id"]}">'
                         f'<h3>步骤 #{step["id"]} · <code>{h(step["formula"])}</code></h3>'
                         f'<p>{h(RULE_LABELS[step["rule"]])} · {origin}</p>'
                         f'<p class="note">{h(step["note"])}</p></article>')
        parts.append('</section>')
    return Page(render_layout(f'复阅 {result.number}', search + ''.join(parts), role), status)


def handle_submit(db, request, draft_id: int) -> Page:
    decision = submit_draft(db, draft_id)
    if decision.receipt is None:
        return render_proof_editor(db, decision.draft, request.role, report=decision.report,
                                   error='证明尚未通过完整检查，草稿仍可继续编辑。')
    return render_receipt(decision.receipt, draft_id, request.role)


def handle_review(db, request) -> Page:
    return render_review(review_submission(db, request.one('number')), request.role)
