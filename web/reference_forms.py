from draft.workspace import read_workspace
from reasoning.references import accept_reference, choice_value, read_references
from reasoning.scope import block_path, visible_assumptions
from web.layout import Page, h, href, link, post_form, render_layout, render_messages, render_provenance


def _source(draft, item) -> str:
    return render_provenance(item.id, item.block_id, block_path(draft, item.block_id), item.name, item.formula)


def render_reference_form(db, draft, step_id: int, role: str, *, decision=None, status: str = '200 OK') -> Page:
    back = link(href(f'/draft/{draft.id}', role=role) + f'#step-{step_id}', '返回草稿')
    step = draft.steps.get(step_id)
    if step is None:
        feedback = render_messages(['找不到目标步骤。'], error=True, code='step_missing')
        return Page(render_layout('步骤不可用', feedback + back, role), '404 Not Found')
    parts = [f'<section class="panel" data-choice-draft="{draft.id}" data-choice-step="{step.id}" '
             f'data-choice-revision="{draft.revision}">',
             f'<p class="path">{h(" / ".join(block_path(draft, step.block_id)))}</p>',
             f'<p>步骤 #{step.id} · <code>{h(step.formula or "未填写")}</code></p>',
             f'<p class="note">{h(step.note)}</p>']
    if decision is not None:
        parts.append(render_messages([decision.message], error=decision.source is None, code=decision.code))
    saved_id = read_references(db, draft.id).get(step.id)
    if saved_id is None:
        parts.append('<p>尚未保存正式依据。</p>')
    else:
        saved = draft.assumptions.get(saved_id)
        current = _source(draft, saved) if saved else f'声明 #{saved_id} 已终止'
        parts.append(f'<p data-saved-reference="{saved_id}">正式依据 {current}</p>')
    options = []
    for item in visible_assumptions(draft, step.id):
        token = choice_value(draft.id, step.id, item.id)
        options.append(f'<label class="choice"><input type="radio" name="choice" value="{h(token)}" '
                       f'data-choice-source="{item.id}" required> {_source(draft, item)}</label>')
    if not options:
        parts.append('<p>当前作用域没有可选声明。</p>')
    elif role == 'student':
        options_html = '<fieldset><legend>请选择一条声明</legend>' + ''.join(options) + '</fieldset>'
        parts.append(post_form(f'/draft/{draft.id}/steps/{step.id}/choose', role, options_html, '保存所选依据'))
    else:
        parts.append('<ul>' + ''.join(f'<li>{_source(draft, item)}</li>'
                                     for item in visible_assumptions(draft, step.id)) + '</ul>')
    parts.append(back + '</section>')
    title = '重新选择依据' if decision is not None and decision.source is None else '选择步骤依据'
    return Page(render_layout(title, ''.join(parts), role), status)


def render_reselection(db, draft, step_id: int, role: str, decision) -> Page:
    status = '409 Conflict' if decision.code in {'source_ended', 'source_out_of_scope'} else '422 Unprocessable Entity'
    return render_reference_form(db, draft, step_id, role, decision=decision, status=status)


def handle_choose(db, request, draft_id: int, step_id: int) -> Page:
    if request.method == 'GET':
        return render_reference_form(db, read_workspace(db, draft_id), step_id, request.role)
    decision = accept_reference(db, draft_id, step_id, request.one('choice'))
    draft = read_workspace(db, draft_id)
    if decision.source is None:
        return render_reselection(db, draft, step_id, request.role, decision)
    return render_reference_form(db, draft, step_id, request.role, decision=decision)
