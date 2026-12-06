from contextlib import closing
from dataclasses import dataclass
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlencode, urlsplit
from wsgiref.util import setup_testing_defaults

from web.application import create_app, initialize_database


class Tags(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.elements = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))


@dataclass
class Response:
    status: int
    headers: dict
    body: str

    def elements(self, tag, **attrs):
        return [item for name, item in Tags(self.body).elements
                if name == tag and all(key in item and (value is None or item[key] == str(value))
                                       for key, value in attrs.items())]

    def one(self, tag, **attrs):
        matches = self.elements(tag, **attrs)
        if len(matches) != 1:
            raise AssertionError(f'Expected one {tag} {attrs}, found {len(matches)}')
        return matches[0]


@dataclass
class OpenChoice:
    path: str
    values: dict[int, str]
    page: Response


class Browser:
    def __init__(self, app, role):
        self.app = app
        self.role = role

    def request(self, method, url, **fields):
        split = urlsplit(url)
        env = {}
        setup_testing_defaults(env)
        env['REQUEST_METHOD'] = method
        env['PATH_INFO'] = split.path
        if method == 'POST':
            payload = urlencode({'role': self.role, **fields}, doseq=True).encode('ascii')
            env['CONTENT_TYPE'] = 'application/x-www-form-urlencoded'
            env['CONTENT_LENGTH'] = str(len(payload))
            env['wsgi.input'] = BytesIO(payload)
            env['QUERY_STRING'] = split.query
        else:
            env['QUERY_STRING'] = split.query or urlencode({'role': self.role, **fields})
        response = {}

        def start(status, headers):
            response['status'] = int(status.split()[0])
            response['headers'] = dict(headers)

        body = b''.join(self.app(env, start)).decode('utf-8')
        return Response(body=body, **response)

    def get(self, url, **fields):
        return self.request('GET', url, **fields)

    def post(self, url, **fields):
        return self.request('POST', url, **fields)


class WorkshopCase(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'proof.sqlite3'
        initialize_database(self.path)
        app = create_app(self.path)
        self.teacher = Browser(app, 'teacher')
        self.student = Browser(app, 'student')

    def rows(self, sql, *parameters):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(sql, parameters).fetchall()

    def publish(self, *, session='class', title='合取练习', premises='Q & P', conclusion='Q',
                rules=('reiterate', 'and-elim'), status=200):
        page = self.teacher.post('/open', session=session, title=title, premises=premises,
                                 conclusion=conclusion, rules=rules)
        self.assertEqual(page.status, status, page.body)
        return page

    def enter(self, name='小禾', session='class'):
        response = self.student.post('/enter', session=session, student=name)
        self.assertEqual(response.status, 303, response.body)
        self.editor = urlsplit(response.headers['Location']).path
        page = self.student.get(response.headers['Location'])
        self.assertEqual(page.status, 200)
        self.head = page.one('div', **{'data-draft': None})
        self.root = int(page.one('section', **{'data-block': None, 'data-parent': ''})['data-block'])
        self.premise = int(page.one('li', **{'data-assumption-block': self.root})['data-assumption'])
        return page

    def document(self):
        self.publish()
        return self.enter()

    def edit(self, action, *, status=200, browser=None, **fields):
        response = (browser or self.teacher).post(self.editor + '/edit', action_name=action, **fields)
        self.assertEqual(response.status, status, response.body)
        return response

    def open_block(self, parent, label):
        page = self.edit('add_block', parent=parent, label=label, browser=self.student)
        return int(page.one('section', **{'data-label': label, 'data-parent': parent})['data-block'])

    def assumption(self, block, name, formula='P'):
        page = self.edit('add_assumption', block=block, name=name, formula=formula, browser=self.student)
        items = page.elements('li', **{'data-assumption-block': block, 'data-assumption-name': name})
        return int(items[-1]['data-assumption'])

    def step(self, block, formula, rule, note=''):
        page = self.edit('add_step', block=block, formula=formula, rule=rule, note=note, browser=self.student)
        items = page.elements('article', **{'data-step-block': block})
        return int(items[-1]['data-step'])

    def exercise(self, inside_name='k'):
        self.outer = self.open_block(self.root, 'A')
        self.inner = self.open_block(self.outer, 'B')
        self.outer_source = self.assumption(self.outer, 'h')
        self.inner_source = self.assumption(self.inner, inside_name)
        self.root_step = self.step(self.root, 'Q', 'and-elim', '根块结论')
        self.inner_step = self.step(self.inner, 'P', 'reiterate', '待核的课堂说明')
        self.choose(self.choices(self.root_step), self.premise)

    def choices(self, step):
        path = f'{self.editor}/steps/{step}/choose'
        response = self.student.get(path)
        self.assertEqual(response.status, 200)
        form = response.one('form', method='post')
        self.assertEqual(form['action'], path)
        inputs = response.elements('input', name='choice', type='radio')
        return OpenChoice(form['action'], {int(item['data-choice-source']): item['value'] for item in inputs}, response)

    def choose(self, opened, source, *, status=200):
        response = self.student.post(opened.path, choice=opened.values[source])
        self.assertEqual(response.status, status, response.body)
        return response

    def check(self):
        return self.student.get(self.editor + '/check')

    def submit(self, expected=201):
        response = self.student.post(self.editor + '/submit')
        self.assertEqual(response.status, expected, response.body)
        return response

    def review(self, receipt):
        page = self.teacher.get(receipt.headers['Location'])
        self.assertEqual(page.status, 200, page.body)
        return page
