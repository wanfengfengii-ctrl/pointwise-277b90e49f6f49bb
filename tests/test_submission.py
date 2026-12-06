from tests.support import WorkshopCase
from web.application import create_app
from tests.support import Browser


class SubmissionTests(WorkshopCase):
    def test_frozen_proof(self):
        self.document()
        self.exercise()
        self.choose(self.choices(self.inner_step), self.outer_source)
        receipt = self.submit()
        old = self.review(receipt)
        self.edit('rename_assumption', assumption=self.outer_source, name='后来名称')
        self.edit('update_step', step=self.inner_step, formula='R', rule='reiterate', note='后写说明')
        self.publish(title='课后新版', conclusion='P')
        reopened = Browser(create_app(self.path), 'teacher').get(receipt.headers['Location'])
        self.assertEqual(reopened.status, 200)
        self.assertEqual(reopened.body, old.body)
        frozen = reopened.one('article', **{'data-frozen-step': self.inner_step})
        self.assertEqual(frozen['data-frozen-formula'], 'P')
        self.assertEqual(reopened.one('span', **{'data-origin': self.outer_source})['data-origin-name'], 'h')
        self.assertIn('待核的课堂说明', reopened.body)
        self.assertNotIn('后写说明', reopened.body)

    def test_each_same_name_origin_frozen_separately(self):
        self.document()
        self.exercise(inside_name='h')
        opened = self.choices(self.inner_step)
        receipts = []
        for source in (self.outer_source, self.inner_source):
            self.choose(opened, source)
            receipts.append(self.submit())
        self.assertNotEqual(receipts[0].headers['Location'], receipts[1].headers['Location'])
        for receipt, source, expected_path in zip(receipts, (self.outer_source, self.inner_source),
                                                  ('根 / A', '根 / A / B')):
            fixed = self.review(receipt)
            self.assertEqual(fixed.one('span', **{'data-origin': source})['data-origin-path'], expected_path)
            fixed.one('article', **{'data-frozen-step': self.inner_step, 'data-frozen-origin': source})

    def test_unknown_receipt(self):
        page = self.teacher.get('/review', number='P-000001')
        self.assertEqual(page.status, 404)
        page.one('div', **{'data-result': 'receipt_missing'})

    def test_incomplete_proof(self):
        self.document()
        self.exercise()
        rejected = self.submit(422)
        rejected.one('li', **{'data-issue': 'missing_reference', 'data-issue-step': self.inner_step})
        rejected.one('div', **{'data-draft': self.head['data-draft']})
        self.assertFalse(rejected.elements('section', **{'data-receipt': None}))
        self.assertEqual(self.rows('SELECT id FROM proof_records'), [])
        self.choose(self.choices(self.inner_step), self.inner_source)
        fixed = self.review(self.submit())
        fixed.one('article', **{'data-frozen-step': self.inner_step, 'data-frozen-origin': self.inner_source})

    def test_bad_rule_blocks_submit(self):
        self.document()
        self.exercise()
        self.choose(self.choices(self.inner_step), self.outer_source)
        self.edit('update_step', step=self.inner_step, formula='R', rule='reiterate', note='')
        self.submit(422).one('li', **{'data-issue': 'rule_mismatch', 'data-issue-step': self.inner_step})
        self.assertEqual(self.rows('SELECT id FROM proof_records'), [])
        self.edit('update_step', step=self.inner_step, formula='P', rule='reiterate', note='修正')
        self.assertIn('修正', self.review(self.submit()).body)

    def test_out_of_scope_blocks_submit(self):
        self.document()
        self.exercise()
        self.choose(self.choices(self.inner_step), self.inner_source)
        sibling = self.open_block(self.outer, 'D')
        self.edit('move_step', step=self.inner_step, block=sibling)
        self.submit(422).one('li', **{'data-issue': 'out_of_scope', 'data-issue-step': self.inner_step})
        self.assertEqual(self.rows('SELECT id FROM proof_records'), [])
        self.choose(self.choices(self.inner_step), self.outer_source)
        self.review(self.submit()).one('article', **{'data-frozen-step': self.inner_step,
                                                    'data-frozen-origin': self.outer_source})
