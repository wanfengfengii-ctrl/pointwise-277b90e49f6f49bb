from lesson.enrollment import enter_session
from lesson.problems import ProblemSpec, SUPPORTED_RULE_IDS
from lesson.sessions import get_open_session, open_session
from reasoning.rules import RULE_LABELS
from web.layout import Page, field, h, href, link, post_form, render_layout, render_messages, textarea


def render_lesson_page(session: str = '', *, title: str = '', premises: str = '', conclusion: str = '',
                       rules=SUPPORTED_RULE_IDS, student: str = '', error: str = '',
                       opened=None, role: str = 'student') -> Page:
    content = render_messages([error] if error else [], error=True, code='lesson_input')
    if opened is not None:
        content += (f'<div class="notice" data-open-revision="{opened.id}">'
                    f'课次 {h(opened.session)} 已开放题版 #{opened.id} · {h(opened.spec.title)}</div>')
    rule_options = []
    for rule in SUPPORTED_RULE_IDS:
        flag = ' checked' if rule in rules else ''
        rule_options.append(f'<label><input name="rules" type="checkbox" value="{rule}"{flag}> '
                            f'{RULE_LABELS[rule]}</label>')
    publish = field('session', '课次号', session, required=True, limit=40)
    publish += field('title', '题名', title, required=True, limit=120) + textarea('premises', '前提（每行一条）', premises)
    publish += field('conclusion', '结论', conclusion, required=True)
    publish += '<fieldset><legend>课内规则</legend>' + ''.join(rule_options) + '</fieldset>'
    enter = field('session', '课次号', session, required=True, limit=40)
    enter += field('student', '学员姓名', student, required=True, limit=80)
    review = ('<form method="get" action="/review"><input type="hidden" name="role" value="teacher">'
              + field('number', '提交号', required=True, limit=24) + '<button>查阅固定件</button></form>')
    round_claim = ('<form method="get" action="/commentary"><input type="hidden" name="role" value="teacher">'
                   + field('number', '讲评号（J-000001）', required=True, limit=24)
                   + '<button>复领验单与证条</button></form>')
    content += ('<div class="grid"><section class="panel"><h2>教师开题</h2>'
                + post_form('/open', 'teacher', publish, '开放题版') + '</section>'
                + '<section class="panel"><h2>学员领题</h2>'
                + post_form('/enter', 'student', enter, '进入草稿')
                + '<h2>按号复阅</h2>' + review
                + '<h2>按讲评号复领分条</h2>' + round_claim + '</section></div>')
    return Page(render_layout('数学讲习班', content, role), '422 Unprocessable Entity' if error else '200 OK')


def handle_open(db, request) -> Page:
    session = request.one('session').strip()
    title = request.one('title').strip()
    premises = request.one('premises')
    conclusion = request.one('conclusion').strip()
    rules = request.many('rules')
    spec = ProblemSpec(title, tuple(line.strip() for line in premises.splitlines() if line.strip()), conclusion, rules)
    try:
        revision = open_session(db, session, spec)
    except ValueError as exc:
        return render_lesson_page(session, title=title, premises=premises, conclusion=conclusion, rules=rules,
                                  error=str(exc), opened=get_open_session(db, session), role=request.role)
    return render_lesson_page(session, title=title, premises=premises, conclusion=conclusion,
                              rules=rules, opened=revision, role=request.role)


def handle_enter(db, request) -> Page:
    session = request.one('session').strip()
    student = request.one('student').strip()
    try:
        draft_id = enter_session(db, session, student)
    except ValueError as exc:
        return render_lesson_page(session, student=student, error=str(exc), role=request.role)
    target = href(f'/draft/{draft_id}', role=request.role)
    return Page(render_layout('继续作答', link(target, '进入草稿'), request.role), '303 See Other', target)
