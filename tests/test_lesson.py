from tests.support import WorkshopCase
from web.application import initialize_database, seed_workshop


class LessonTests(WorkshopCase):
    def test_reenter_same_problem(self):
        first = self.document()
        original = dict(self.head)
        self.step(self.root, 'Q', 'and-elim', '带回原草稿')
        resumed = self.enter()
        self.assertEqual(self.head['data-draft'], original['data-draft'])
        self.assertEqual(self.head['data-problem'], original['data-problem'])
        self.assertIn('带回原草稿', resumed.body)
        self.assertEqual(len(self.rows('SELECT id FROM drafts')), 1)
        self.assertIn('Q &amp; P', first.body)

    def test_invalid_open_keeps_revision(self):
        opened = self.publish()
        before = self.rows('SELECT * FROM problem_revisions')
        bad = self.publish(title='无效新版', rules=('unlisted',), status=422)
        self.assertIn('不支持的规则', bad.body)
        self.assertEqual(bad.one('div', **{'data-open-revision': None}),
                         opened.one('div', **{'data-open-revision': None}))
        self.assertEqual(self.rows('SELECT * FROM problem_revisions'), before)
        malformed = self.publish(conclusion='(P', status=422)
        self.assertIn('缺少右括号', malformed.body)
        self.assertEqual(self.rows('SELECT * FROM problem_revisions'), before)
        self.enter('后来学员')
        self.assertEqual(self.head['data-problem'], str(before[0][0]))

    def test_new_revision_only_for_new_enrollments(self):
        self.document()
        original = dict(self.head)
        self.step(self.root, 'Q', 'and-elim', '先完成的证明段')
        new = self.publish(title='新版', conclusion='P')
        revision = new.one('div', **{'data-open-revision': None})['data-open-revision']
        old_view = self.enter()
        self.assertIn('先完成的证明段', old_view.body)
        self.assertEqual(self.head['data-draft'], original['data-draft'])
        self.assertEqual(self.head['data-problem'], original['data-problem'])
        fresh = self.enter('后来学员')
        self.assertIn('新版', fresh.body)
        self.assertNotIn('先完成的证明段', fresh.body)
        self.assertEqual(self.head['data-problem'], revision)
        self.assertNotEqual(self.head['data-draft'], original['data-draft'])

    def test_seed_is_idempotent(self):
        draft_id = seed_workshop(self.path)
        self.enter('林禾', 'qinghe-sat')
        step = self.step(self.root, 'Q', 'and-elim', '初始化后的学员修改')
        self.choose(self.choices(step), self.premise)
        receipt = self.submit()
        before_review = self.review(receipt).body
        self.edit('rename_assumption', assumption=self.premise, name='课内前提')
        self.publish(session='qinghe-sat', title='教师后来开放的题版', conclusion='P')
        tables = ('lesson_sessions', 'problem_revisions', 'enrollments', 'drafts', 'assumptions',
                  'draft_edits', 'steps', 'step_references', 'proof_records', 'seed_samples')
        before = {table: self.rows(f'SELECT * FROM {table}') for table in tables}
        initialize_database(self.path)
        self.assertEqual(seed_workshop(self.path), draft_id)
        self.assertEqual({table: self.rows(f'SELECT * FROM {table}') for table in tables}, before)
        current = self.enter('林禾', 'qinghe-sat')
        self.assertIn('初始化后的学员修改', current.body)
        self.assertIn('课内前提', current.body)
        self.assertEqual(self.review(receipt).body, before_review)
