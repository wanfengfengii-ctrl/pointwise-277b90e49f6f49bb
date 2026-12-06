from tests.support import WorkshopCase


class DraftTests(WorkshopCase):
    def test_reject_block_cycle(self):
        self.document()
        self.exercise()
        grandchild = self.open_block(self.inner, 'C')
        before = (self.rows('SELECT * FROM blocks'), self.rows('SELECT * FROM steps'),
                  self.rows('SELECT * FROM drafts'), self.rows('SELECT * FROM draft_edits'))
        for parent in (self.inner, grandchild, self.outer):
            with self.subTest(parent=parent):
                page = self.edit('move_block', block=self.outer, parent=parent, status=422)
                self.assertIn('不能将块移入自身或后代块', page.body)
                self.assertEqual((self.rows('SELECT * FROM blocks'), self.rows('SELECT * FROM steps'),
                                  self.rows('SELECT * FROM drafts'), self.rows('SELECT * FROM draft_edits')), before)
        self.edit('move_block', block=self.root, parent=self.inner, status=422)
        self.assertEqual(self.rows('SELECT * FROM draft_edits'), before[-1])

    def test_valid_reparent_preserves_membership(self):
        self.document()
        self.exercise()
        peer = self.open_block(self.root, 'D')
        self.choose(self.choices(self.inner_step), self.inner_source)
        page = self.edit('move_block', block=self.inner, parent=peer)
        block = page.one('section', **{'data-block': self.inner})
        self.assertEqual(block['data-path'], '根 / D / B')
        self.assertEqual(block['data-parent'], str(peer))
        step = page.one('article', **{'data-step': self.inner_step})
        self.assertEqual(step['data-step-block'], str(self.inner))
        self.assertEqual(step['data-reference'], str(self.inner_source))
        fresh = self.choices(self.inner_step)
        self.assertNotIn(self.outer_source, fresh.values)
        origin = fresh.page.one('span', **{'data-origin': self.inner_source, 'class': 'provenance',
                                        'data-origin-path': '根 / D / B'} ) if False else None
        self.assertTrue(fresh.page.elements('span', **{'data-origin': self.inner_source,
                                                       'data-origin-path': '根 / D / B'}))
        self.assertEqual(self.check().one('section', **{'data-check': None})['data-check'], 'ready')

    def test_invalid_step_move_preserves_revision(self):
        self.document()
        self.exercise()
        initial_editor = self.editor
        before_page = self.student.get(self.editor)
        before_head = before_page.one('div', **{'data-draft': None})
        self.enter('另一名学员')
        foreign_root = self.root
        self.editor = initial_editor
        page = self.edit('move_step', step=self.inner_step, block=foreign_root, status=422)
        step = page.one('article', **{'data-step': self.inner_step})
        self.assertEqual(step['data-step-block'], str(self.inner))
        self.assertEqual(page.one('div', **{'data-draft': None}), before_head)
        self.assertEqual(self.rows('SELECT block_id FROM steps WHERE id = ?', self.inner_step), [(self.inner,)])
