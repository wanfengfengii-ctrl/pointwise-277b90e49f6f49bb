from collections import defaultdict

from draft.revisions import apply_edit, list_edits
from draft.workspace import read_workspace
from lesson.versions import load_revision
from reasoning.checking import check_draft
from reasoning.references import read_references
from reasoning.rules import RULE_LABELS
from reasoning.scope import block_path
from web.layout import Page, field, h, href, identifier, link, post_form, render_layout, render_messages, select, textarea

EDIT_FIELDS = {
    'add_block': ('parent', 'label'), 'move_block': ('block', 'parent'),
    'add_assumption': ('block', 'name', 'formula'), 'rename_assumption': ('assumption', 'name'),
    'remove_assumption': ('assumption',), 'replace_assumption': ('assumption', 'name', 'formula'),
    'add_step': ('block', 'formula', 'rule', 'note'), 'update_step': ('step', 'formula', 'rule', 'note'),
    'move_step': ('step', 'block'),
}
ID_FIELDS = {'parent', 'block', 'step', 'assumption'}


def _details(label: str, body: str) -> str:
    return f'<details><summary>{h(label)}</summary>{body}</details>'


def _step_fields(rule_ids, step=None) -> str:
    entries = [('', '选择规则'), *((rule, RULE_LABELS[rule]) for rule in rule_ids)]
    rule = '' if step is None else step.rule
    if rule and rule not in rule_ids:
        entries.append((rule, f'{rule}（未启用）'))
    formula = '' if step is None else step.formula
    note = '' if step is None else step.note
    return field('formula', '公式', formula) + select('rule', '规则', entries, rule) + textarea('note', '草稿说明', note)


def _render_report(report) -> str:
    state = 'ready' if report.proof is not None else 'incomplete'
    summary = '检查通过，可以交卷。' if report.proof is not None else '证明还有缺口。'
    parts = [f'<section class="panel" data-check="{state}"><h2>检查结果</h2><p>{summary}</p>']
    parts.append('<ol>')
    for result in report.steps:
        step = result.step
        state = 'needs-work' if result.issues else 'passed'
        name = h(step.formula) if step.formula.strip() else '空公式'
        parts.append(f'<li data-checked-step="{step.id}" data-step-result="{state}">'
                     f'<a href="#step-{step.id}">步骤 #{step.id}</a> · <code>{name}</code> · '
                     + ('待修' if result.issues else '通过') + '</li>')
    parts.append('</ol><ul>')
    for issue in report.issues:
        step = '' if issue.step_id is None else f'步骤 #{issue.step_id} · '
        source = '' if issue.assumption_id is None else f'声明 #{issue.assumption_id} · '
        parts.append(f'<li data-issue="{h(issue.code)}" data-issue-step="{issue.step_id or ""}" '
                     f'data-issue-assumption="{issue.assumption_id or ""}">{step}{source}{h(issue.message)}</li>')
    parts.append('</ul></section>')
    return ''.join(parts)


def render_proof_editor(db, draft, role: str, *, report=None, error: str = '', notice: str = '') -> Page:
    problem = load_revision(db, draft.problem_revision)
    spec = problem.spec
    path = f'/draft/{draft.id}'
    edit_url = path + '/edit'
    checked_url = href(path + '/check', role=role)
    other_role = 'teacher' if role == 'student' else 'student'
    other_label = '教师协助视图' if other_role == 'teacher' else '学员作答视图'
    navigation = link(checked_url, '检查证明') + link(href(path, role=other_role), other_label)
    if role == 'student':
        navigation += post_form(path + '/submit', role, '', '交卷')
    parts = [f'<div data-draft="{draft.id}" data-revision="{draft.revision}" data-problem="{problem.id}">',
             f'<p class="meta">{h(problem.session)} · {h(draft.student)} · 题版 #{problem.id} · 草稿修订 {draft.revision}</p>',
             '<section class="panel"><h2>题单</h2>',
             '<p>前提 ' + ('，'.join(f'<code>{h(item)}</code>' for item in spec.premises) or '无') + '</p>',
             f'<p>结论 <code>{h(spec.conclusion)}</code></p>',
             '<p>规则 ' + '、'.join(RULE_LABELS[rule] for rule in spec.rules) + '</p></section>',
             f'<nav class="actions" aria-label="草稿操作">{navigation}</nav>',
             render_messages([error] if error else [], error=True, code='invalid_edit'),
             render_messages([notice] if notice else [], code='edit_saved')]
    if report is not None:
        parts.append(_render_report(report))
    paths = {block.id: ' / '.join(block_path(draft, block.id)) for block in draft.ordered_blocks()}
    options = [(key, f'{name}（#{key}）') for key, name in paths.items()]
    steps = defaultdict(list)
    assumptions = defaultdict(list)
    for step in draft.steps.values():
        steps[step.block_id].append(step)
    for item in draft.assumptions.values():
        assumptions[item.block_id].append(item)
    references = read_references(db, draft.id)
    for block in draft.ordered_blocks():
        parts.append(f'<section class="panel block" data-block="{block.id}" data-label="{h(block.label)}" '
                     f'data-parent="{block.parent_id or ""}" data-path="{h(paths[block.id])}">'
                     f'<h2>{h(paths[block.id])} <small class="meta">#{block.id}</small></h2>')
        if assumptions[block.id]:
            parts.append('<h3>声明</h3><ul>')
        for item in assumptions[block.id]:
            fields = field('name', '声明名称', item.name, required=True, limit=80)
            adjust = post_form(edit_url, role, fields, '保存名称', action_name='rename_assumption', assumption=item.id)
            adjust += post_form(edit_url, role, fields + field('formula', '新公式', item.formula, required=True),
                                '替换声明', action_name='replace_assumption', assumption=item.id)
            adjust += post_form(edit_url, role, '', '删除声明', action_name='remove_assumption', assumption=item.id)
            parts.append(f'<li data-assumption="{item.id}" data-assumption-block="{block.id}" '
                         f'data-assumption-name="{h(item.name)}" data-position="{item.position}">'
                         f'{h(item.name)} · <code>{h(item.formula)}</code> · #{item.id}'
                         + _details('编辑声明', adjust) + '</li>')
        if assumptions[block.id]:
            parts.append('</ul>')
        if steps[block.id]:
            parts.append('<h3>步骤</h3>')
        for step in steps[block.id]:
            target = href(f'{path}/steps/{step.id}/choose', role=role)
            adjust = post_form(edit_url, role, _step_fields(spec.rules, step), '保存步骤',
                               action_name='update_step', step=step.id)
            adjust += post_form(edit_url, role, select('block', '移至块', options, block.id), '移动步骤',
                                action_name='move_step', step=step.id)
            origin = references.get(step.id)
            reference = '尚未选据' if origin is None else f'正式依据 #{origin}'
            parts.append(f'<article id="step-{step.id}" class="step" data-step="{step.id}" '
                         f'data-step-block="{block.id}" data-reference="{origin or ""}">'
                         f'<strong>步骤 #{step.id}</strong> · <code>{h(step.formula or "未填写")}</code> '
                         f'· {h(RULE_LABELS.get(step.rule, step.rule or "未选规则"))}'
                         f'<p class="note">{h(step.note)}</p><p>{link(target, "查看或选择依据")} · {reference}</p>'
                         + _details('编辑步骤', adjust) + '</article>')
        actions = post_form(edit_url, role, field('label', '子块名称', required=True, limit=80), '新增子块',
                            action_name='add_block', parent=block.id)
        fields = field('name', '声明名称', required=True, limit=80) + field('formula', '声明公式', required=True)
        actions += post_form(edit_url, role, fields, '录入声明', action_name='add_assumption', block=block.id)
        actions += post_form(edit_url, role, _step_fields(spec.rules), '新增步骤', action_name='add_step', block=block.id)
        if block.parent_id is not None:
            actions += post_form(edit_url, role, select('parent', '新父块', options, block.parent_id), '移动此块',
                                 action_name='move_block', block=block.id)
        parts.append(_details('新增内容或移动此块', actions) + '</section>')
    edits = list_edits(db, draft.id)
    if edits:
        history = ''.join(f'<li>修订 {item.revision} · {h(item.editor)} · {h(item.description)}</li>' for item in edits)
        parts.append(_details('编辑记录', '<ol>' + history + '</ol>'))
    parts.append('</div>')
    body = render_layout(spec.title, ''.join(parts), role)
    return Page(body, '422 Unprocessable Entity' if error else '200 OK')


def handle_edit(db, request, draft_id: int) -> Page:
    draft = read_workspace(db, draft_id)
    action = request.one('action_name')
    try:
        fields = {name: identifier(request.one(name), name) if name in ID_FIELDS else request.one(name)
                  for name in EDIT_FIELDS.get(action, ())}
        editor = '教师' if request.role == 'teacher' else draft.student
        record = apply_edit(db, draft_id, editor, action, **fields)
    except ValueError as exc:
        return render_proof_editor(db, draft, request.role, error=str(exc))
    snapshot = read_workspace(db, draft_id)
    return render_proof_editor(db, snapshot, request.role, notice=record.description + '已保存。')


def handle_check(db, request, draft_id: int) -> Page:
    draft = read_workspace(db, draft_id)
    return render_proof_editor(db, draft, request.role, report=check_draft(db, draft))
