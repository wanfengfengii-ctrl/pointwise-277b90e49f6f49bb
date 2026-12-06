from dataclasses import dataclass
from html import escape
import re
from urllib.parse import urlencode

STYLE = '''
:root { color-scheme: light; --ink:#202b28; --paper:#f7f5ef; --edge:#d9ded5; --accent:#245e4a; }
* { box-sizing:border-box; } body { margin:0; background:var(--paper); color:var(--ink); font:16px/1.55 system-ui,sans-serif; }
header { background:#e4ece1; border-bottom:1px solid var(--edge); }
header div, main { max-width:67rem; margin:auto; padding:1rem 1.4rem; }
header div, .actions { display:flex; align-items:center; flex-wrap:wrap; gap:.75rem 1.4rem; }
.brand { color:var(--ink); text-decoration:none; font-weight:750; }
main { padding-bottom:4rem; } h1,h2,h3 { line-height:1.25; margin:.8em 0 .5em; } a { color:var(--accent); }
.grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,24rem),1fr)); gap:1rem; }
.panel { background:white; border:1px solid var(--edge); border-radius:.65rem; padding:1rem 1.25rem; margin:1rem 0; }
.block { border-left:.32rem solid #8fac93; } .meta, .path { color:#4d6259; overflow-wrap:anywhere; }
form { margin:.55rem 0; } label { display:block; margin:.45rem 0; }
input:not([type=radio]):not([type=checkbox]), textarea, select { width:100%; padding:.45rem; }
input, select, textarea, button { font:inherit; } textarea { min-height:3rem; resize:vertical; }
fieldset { border:1px solid var(--edge); border-radius:.4rem; }
button { background:var(--accent); border:0; color:white; padding:.45rem .85rem; border-radius:.35rem; cursor:pointer; }
:focus-visible { outline:3px solid #9a632e; outline-offset:2px; }
.notice { padding:.7rem 1rem; background:#e6f0e6; border-left:4px solid #497453; }
.error { background:#fff1e9; border-left-color:#a34729; }
.provenance { background:#edf3ee; border-radius:.3rem; padding:.12rem .35rem; overflow-wrap:anywhere; }
.choice { padding:.5rem; border-bottom:1px solid var(--edge); } .choice input { margin-right:.6rem; }
details { margin:.4rem 0; } summary { cursor:pointer; } code { overflow-wrap:anywhere; white-space:pre-wrap; }
.step { padding:.65rem 0; border-top:1px solid var(--edge); } .note { white-space:pre-wrap; overflow-wrap:anywhere; }
'''


@dataclass(frozen=True)
class Page:
    body: str
    status: str = '200 OK'
    location: str | None = None
    content_type: str = 'text/html; charset=utf-8'
    headers: tuple[tuple[str, str], ...] = ()


def h(value) -> str:
    return escape(str(value), quote=True)


def href(path: str, **params) -> str:
    return path + ('?' + urlencode(params) if params else '')


def render_layout(title: str, body: str, role: str = 'student') -> str:
    mode = '教师视图' if role == 'teacher' else '学员视图'
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{h(title)} · 青禾证题台</title>
<style>{STYLE}</style></head><body><header><div><a class="brand" href="/">青禾证题台</a>
<span class="meta">{mode}</span></div></header><main><h1>{h(title)}</h1>{body}</main></body></html>'''


def render_messages(messages, *, error: bool = False, code: str = '') -> str:
    if not messages:
        return ''
    css = 'notice error' if error else 'notice'
    role = 'alert' if error else 'status'
    return (f'<div class="{css}" role="{role}" data-result="{h(code)}">'
            + ''.join(f'<p>{h(message)}</p>' for message in messages) + '</div>')


def render_provenance(occurrence_id: int, block_id: int, path, name: str, formula: str) -> str:
    location = ' / '.join(path)
    return (f'<span class="provenance" data-origin="{occurrence_id}" data-origin-block="{block_id}" '
            f'data-origin-path="{h(location)}" data-origin-name="{h(name)}" data-origin-formula="{h(formula)}">'
            f'{h(location)}（块 #{block_id}） · {h(name)} · <code>{h(formula)}</code> · 声明 #{occurrence_id}</span>')


def link(path: str, label: str) -> str:
    return f'<a href="{h(path)}">{h(label)}</a>'


def field(name: str, label: str, value: str = '', *, required: bool = False, limit: int = 4000) -> str:
    flag = ' required' if required else ''
    return (f'<label>{h(label)}<input name="{h(name)}" value="{h(value)}" '
            f'maxlength="{limit}"{flag}></label>')


def textarea(name: str, label: str, value: str = '') -> str:
    return f'<label>{h(label)}<textarea name="{h(name)}">\n{h(value)}</textarea></label>'


def select(name: str, label: str, entries, current) -> str:
    options = []
    for value, text in entries:
        flag = ' selected' if value == current else ''
        options.append(f'<option value="{h(value)}"{flag}>{h(text)}</option>')
    return f'<label>{h(label)}<select name="{h(name)}">' + ''.join(options) + '</select></label>'


def post_form(action: str, role: str, content: str, button: str, **fixed) -> str:
    values = {'role': role, **fixed}
    hidden = ''.join(f'<input type="hidden" name="{h(name)}" value="{h(value)}">' for name, value in values.items())
    return f'<form method="post" action="{h(action)}">{hidden}{content}<button>{h(button)}</button></form>'


def identifier(value: str, label: str) -> int:
    if re.fullmatch(r'[1-9][0-9]{0,18}', value) and int(value) <= 2**63 - 1:
        return int(value)
    raise ValueError(f'{label}须为有效编号。')
