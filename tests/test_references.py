from tests.support import WorkshopCase


class ReferenceTests(WorkshopCase):
    def test_same_name_choices(self):
        self.document()
        self.exercise(inside_name='h')
        opened = self.choices(self.inner_step)
        self.assertNotEqual(opened.values[self.outer_source], opened.values[self.inner_source])
        self.assertEqual(list(opened.values), [self.premise, self.outer_source, self.inner_source])
        for source, path in ((self.outer_source, '根 / A'), (self.inner_source, '根 / A / B')):
            with self.subTest(path=path):
                offered = opened.page.one('span', **{'data-origin': source})
                self.assertEqual(offered['data-origin-path'], path)
                self.assertEqual(offered['data-origin-name'], 'h')
                self.assertEqual(offered['data-origin-formula'], 'P')
                saved = self.choose(opened, source)
                saved.one('p', **{'data-saved-reference': source})
                self.assertEqual(self.rows('SELECT assumption_id FROM step_references WHERE step_id = ?', self.inner_step),
                                 [(source,)])

    def test_old_page_after_rename(self):
        self.document()
        self.exercise()
        self.choose(self.choices(self.inner_step), self.inner_source)
        old = self.choices(self.inner_step)
        self.edit('rename_assumption', assumption=self.outer_source, name='g')
        self.edit('rename_assumption', assumption=self.inner_source, name='h')
        current = self.choose(old, self.outer_source)
        current.one('p', **{'data-saved-reference': self.outer_source})
        self.assertTrue(current.elements('span', **{'data-origin': self.outer_source, 'data-origin-name': 'g',
                                                     'data-origin-path': '根 / A'}))
        fixed = self.review(self.submit())
        origin = fixed.one('span', **{'data-origin': self.outer_source})
        self.assertEqual((origin['data-origin-name'], origin['data-origin-path']), ('g', '根 / A'))
        fixed.one('article', **{'data-frozen-step': self.inner_step, 'data-frozen-origin': self.outer_source})

    def test_move_with_and_without_scope(self):
        self.document()
        self.exercise()
        nested = self.open_block(self.inner, 'C')
        sibling = self.open_block(self.outer, 'D')
        old = self.choices(self.inner_step)
        self.edit('move_step', step=self.inner_step, block=nested)
        self.choose(old, self.inner_source).one('p', **{'data-saved-reference': self.inner_source})
        self.choose(self.choices(self.inner_step), self.outer_source)
        old = self.choices(self.inner_step)
        self.edit('move_step', step=self.inner_step, block=sibling)
        before = self.rows('SELECT revision FROM drafts')
        result = self.choose(old, self.inner_source, status=409)
        result.one('div', **{'data-result': 'source_out_of_scope'})
        result.one('p', **{'data-saved-reference': self.outer_source})
        self.assertIn('待核的课堂说明', result.body)
        self.assertEqual(self.rows('SELECT revision FROM drafts'), before)
        current = result.elements('input', name='choice')
        self.assertEqual({int(item['data-choice-source']) for item in current}, {self.premise, self.outer_source})
        self.assertTrue(all('checked' not in item for item in current))
        self.assertEqual(self.rows('SELECT assumption_id FROM step_references WHERE step_id = ?', self.inner_step),
                         [(self.outer_source,)])

    def test_replacement_requires_new_selection(self):
        self.document()
        self.exercise()
        self.choose(self.choices(self.inner_step), self.inner_source)
        old = self.choices(self.inner_step)
        position = self.rows('SELECT position FROM assumptions WHERE id = ?', self.outer_source)[0][0]
        page = self.edit('replace_assumption', assumption=self.outer_source, name='h', formula='P')
        new_item = page.one('li', **{'data-assumption-block': self.outer, 'data-assumption-name': 'h'})
        replacement = int(new_item['data-assumption'])
        self.assertNotEqual(replacement, self.outer_source)
        self.assertEqual(int(new_item['data-position']), position)
        rejected = self.choose(old, self.outer_source, status=409)
        rejected.one('div', **{'data-result': 'source_ended'})
        rejected.one('p', **{'data-saved-reference': self.inner_source})
        self.assertIn('待核的课堂说明', rejected.body)
        fresh_choice = rejected.one('input', **{'data-choice-source': replacement})
        self.assertNotIn('checked', fresh_choice)
        self.assertNotIn(old.values[self.outer_source], [item['value'] for item in rejected.elements('input', name='choice')])
        saved = self.choose(self.choices(self.inner_step), replacement)
        saved.one('p', **{'data-saved-reference': replacement})
        review = self.review(self.submit())
        review.one('article', **{'data-frozen-step': self.inner_step, 'data-frozen-origin': replacement})

    def test_unrelated_edit_keeps_selection(self):
        self.document()
        self.exercise()
        sibling = self.open_block(self.outer, 'D')
        old = self.choices(self.inner_step)
        self.assumption(sibling, '无关声明', 'R')
        changed = self.choices(self.inner_step)
        first_revision = old.page.one('section', **{'data-choice-revision': None})['data-choice-revision']
        next_revision = changed.page.one('section', **{'data-choice-revision': None})['data-choice-revision']
        self.assertGreater(int(next_revision), int(first_revision))
        self.choose(old, self.outer_source).one('p', **{'data-saved-reference': self.outer_source})

    def test_deleted_occurrence_stays_ended_after_explicit_reentry(self):
        self.document()
        self.exercise()
        self.choose(self.choices(self.inner_step), self.outer_source)
        old = self.choices(self.inner_step)
        self.edit('remove_assumption', assumption=self.outer_source)
        self.assumption(self.outer, 'h')
        self.choose(old, self.outer_source, status=409).one('p', **{'data-saved-reference': self.outer_source})
        self.check().one('li', **{'data-issue': 'missing_source', 'data-issue-step': self.inner_step})

    def test_rejects_selection_from_different_step(self):
        self.document()
        self.exercise()
        other = self.step(self.inner, 'P', 'reiterate')
        original = self.choices(self.inner_step)
        target = self.choices(other)
        rejected = self.student.post(target.path, choice=original.values[self.outer_source])
        self.assertEqual(rejected.status, 422)
        rejected.one('div', **{'data-result': 'choice_context'})
        self.assertEqual(self.rows('SELECT assumption_id FROM step_references WHERE step_id = ?', other), [])
