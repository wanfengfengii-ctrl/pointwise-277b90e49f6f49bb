import json
import unittest

from tests.support import WorkshopCase
from web.application import seed_workshop


class WorkshopTests(WorkshopCase):
    def test_workshop_day(self):
        seed_workshop(self.path)
        self.enter('林禾', 'qinghe-sat')
        self.exercise()
        self.choose(self.choices(self.inner_step), self.inner_source)
        old = self.choices(self.inner_step)
        self.edit('rename_assumption', assumption=self.outer_source, name='g')
        self.edit('rename_assumption', assumption=self.inner_source, name='h')
        selected = self.choose(old, self.outer_source)
        selected.one('p', **{'data-saved-reference': self.outer_source})
        report = self.check()
        actual = {
            'ready': report.one('section', **{'data-check': None})['data-check'] == 'ready',
            'steps': [item['data-step-result'] for item in report.elements('li', **{'data-checked-step': None})],
        }
        expected = {'ready': True, 'steps': ['passed', 'passed']}
        self.assertEqual(actual, expected)
        receipt = self.submit()
        readback = self.review(receipt)
        origin = readback.one('span', **{'data-origin': self.outer_source})
        downstream = {
            'formula': readback.one('article', **{'data-frozen-step': self.inner_step})['data-frozen-formula'],
            'name': origin['data-origin-name'], 'block_path': origin['data-origin-path'],
        }
        downstream_expected = {'formula': 'P', 'name': 'g', 'block_path': '根 / A'}
        self.assertEqual(downstream, downstream_expected)
        receipt.one('section', **{'data-receipt': readback.one('section', **{'data-review': None})['data-review']})
        self.edit('rename_assumption', assumption=self.outer_source, name='讲评后改名')
        self.assertEqual(self.review(receipt).body, readback.body)
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'v5.rename_through_receipt',
            'input': {'premise': 'Q & P', 'goal': 'Q', 'inner_step': 'P', 'selection': '根 / A 的 h',
                      'renames': ['A 的 h → g', 'B 的 k → h']},
            'expected': expected, 'actual': actual,
            'downstream_expected': downstream_expected, 'downstream_actual': downstream,
            'code_paths': ['reasoning/formulas.py', 'reasoning/rules.py', 'reasoning/references.py',
                           'reasoning/checking.py', 'submission/records.py', 'submission/review.py'],
            'oracle': '手算 Q 是 Q & P 的直接左支。内步 P 和原外层声明的 P 结构相同，改名序列只把该外层声明改成 g。',
        }, ensure_ascii=False, sort_keys=True), flush=True)

    def test_rule_evaluation(self):
        self.document()
        self.exercise()
        self.choose(self.choices(self.inner_step), self.outer_source)
        self.check().one('section', **{'data-check': 'ready'})
        self.edit('update_step', step=self.root_step, formula='R', rule='and-elim', note='')
        self.check().one('li', **{'data-issue': 'rule_mismatch', 'data-issue-step': self.root_step})
        self.edit('update_step', step=self.root_step, formula='P', rule='and-elim', note='')
        report = self.check()
        report.one('li', **{'data-checked-step': self.root_step, 'data-step-result': 'passed'})
        report.one('li', **{'data-issue': 'wrong_conclusion', 'data-issue-step': self.root_step})
        self.edit('update_step', step=self.inner_step, formula='P', rule='', note='')
        self.check().one('li', **{'data-issue': 'missing_rule', 'data-issue-step': self.inner_step})
        self.edit('update_step', step=self.inner_step, formula='P', rule='unlisted', note='')
        self.check().one('li', **{'data-issue': 'disabled_rule', 'data-issue-step': self.inner_step})

    def test_formula_errors_are_local_and_ordered(self):
        self.document()
        self.exercise()
        self.choose(self.choices(self.inner_step), self.outer_source)
        self.edit('update_step', step=self.root_step, formula='', rule='and-elim', note='')
        for bad in ('(P', 'P)', 'P # Q', 'P Q', 'P &'):
            with self.subTest(formula=bad):
                self.edit('update_step', step=self.inner_step, formula=bad, rule='reiterate', note='')
                page = self.check()
                issues = page.elements('li', **{'data-issue': None})
                self.assertEqual([(item['data-issue'], item['data-issue-step']) for item in issues],
                                 [('empty_formula', str(self.root_step)), ('formula_syntax', str(self.inner_step))])

    def test_structure_and_direct_branches(self):
        self.publish(premises='(P & Q) & R', conclusion='P & Q')
        self.enter()
        step = self.step(self.root, 'P & Q', 'and-elim')
        self.choose(self.choices(step), self.premise)
        self.check().one('section', **{'data-check': 'ready'})
        for formula in ('P', 'Q & P', 'P & (Q & R)'):
            with self.subTest(formula=formula):
                self.edit('update_step', step=step, formula=formula, rule='and-elim', note='')
                self.check().one('li', **{'data-issue': 'rule_mismatch', 'data-issue-step': step})
        self.edit('update_step', step=step, formula='P & Q & R', rule='reiterate', note='')
        self.check().one('li', **{'data-checked-step': step, 'data-step-result': 'passed'})

    def test_root_declarations_must_be_given(self):
        self.document()
        self.exercise()
        self.choose(self.choices(self.inner_step), self.outer_source)
        extra = self.assumption(self.root, '另一前提', 'R')
        self.submit(422).one('li', **{'data-issue': 'root_assumption', 'data-issue-assumption': extra})
        self.edit('remove_assumption', assumption=extra)
        self.submit()


if __name__ == '__main__':
    unittest.main(defaultTest='WorkshopTests.test_workshop_day')
