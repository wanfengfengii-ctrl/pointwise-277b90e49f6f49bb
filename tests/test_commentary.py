"""分条讲评：发行、隐私边界、独立核验、复领与运行清单演练。"""

import contextlib
import io
import json
import re
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from review_fixture import prepare_example
from tests.support import Browser, WorkshopCase
from web.application import _connection, create_app, initialize_database
from web.verify_site import create_verify_app, initialize_verify_database
from commentary.rounds import load_round
from commentary.verify import (
    DIFFERENT_SOURCE,
    DUPLICATE_SLIP,
    SAME_SOURCE,
    TAMPERED,
    WAITING_SECOND,
    WRONG_ROUND,
    inspect_slip,
    load_manifest,
)


def extract_manifest(body: str) -> str:
    match = re.search(r'<textarea[^>]*data-manifest-text[^>]*>(.*?)</textarea>', body, re.S)
    assert match is not None
    import html as html_module
    return html_module.unescape(match.group(1)).strip()


def card_html(body: str, slot: int) -> str:
    match = re.search(
        r'<section class="panel slip"[^>]*data-slip-slot="%d".*?</section>' % slot, body, re.S)
    assert match is not None
    return match.group(0)


class CommentaryIssuanceTests(WorkshopCase):
    def setUp(self):
        super().setUp()
        self.app = self.teacher.app

    def prepare_fixture_paper(self):
        return prepare_example(self.app)

    def test_round_orders_by_paper_and_keeps_materials_anonymous(self):
        fixture = self.prepare_fixture_paper()
        review = self.teacher.get(fixture['review'])
        self.assertEqual(review.status, 200)
        boxes = review.elements('input', name='round_steps')
        self.assertEqual([item['value'] for item in boxes], ['1', '2', '3'])
        self.assertEqual([int(item['data-paper-order']) for item in boxes], [1, 2, 3])

        # 勾选顺序故意是第三、第一、第二；轮内步号仍按卷内顺序。
        created = self.teacher.post('/review/round', number='P-000001',
                                    round_steps=[fixture['steps'][2], fixture['steps'][0],
                                                 fixture['steps'][1]])
        self.assertEqual(created.status, 201, created.body)
        self.assertEqual(created.headers['Location'], '/commentary/J-000001?role=teacher')
        round_section = created.one('section', **{'data-round': None})
        self.assertEqual(round_section['data-round'], 'J-000001')

        cards = created.elements('section', **{'data-slip-slot': None})
        self.assertEqual([int(card['data-slip-slot']) for card in cards], [1, 2, 3])
        codes = {int(card['data-slip-slot']): card['data-slip-code'] for card in cards}
        for slot in (1, 2, 3):
            card = card_html(created.body, slot)
            self.assertIn('J-000001', card)
            self.assertIn(f'轮内第 {slot} 条', card)
            self.assertIn('data-field="conclusion"><code>P</code>', card)
            self.assertIn('data-field="rule">重申<', card)
            for banned in ('陈小满', 'review-practice', '内部讲评备注', '根', '声明 #',
                           'data-origin', '块路径'):
                self.assertNotIn(banned, card, f'证条 {slot} 泄露 {banned}')

        manifest_text = extract_manifest(created.body)
        manifest_doc = json.loads(manifest_text)
        self.assertEqual(set(manifest_doc), {'kind', 'version', 'round', 'count', 'key'})
        self.assertEqual((manifest_doc['round'], manifest_doc['count']), ('J-000001', 3))
        for banned in ('陈小满', 'review-practice', '内部讲评备注', '根', 'P-000001'):
            self.assertNotIn(banned, manifest_text)

        # 引擎判定材料与发行库一致：1、2 同标签（同一冻结声明），3 不同标签。
        manifest = load_manifest(manifest_text)
        infos = {slot: inspect_slip(manifest, codes[slot]).info for slot in (1, 2, 3)}
        self.assertTrue(all(inspect_slip(manifest, codes[s]).ok for s in (1, 2, 3)))
        self.assertEqual(infos[1].source_tag, infos[2].source_tag)
        self.assertNotEqual(infos[1].source_tag, infos[3].source_tag)
        self.assertEqual({info.slot for info in infos.values()}, {1, 2, 3})

        # 整页发行材料也不含学员、备注、路径等禁用信息。
        for banned in ('陈小满', '内部讲评备注 1', '内部讲评备注 2', '内部讲评备注 3',
                       'review-practice'):
            self.assertNotIn(banned, created.body)

    def test_reclaim_identical_after_edit_and_restart(self):
        fixture = self.prepare_fixture_paper()
        created = self.teacher.post('/review/round', number='P-000001',
                                    round_steps=['1', '2', '3'])
        self.assertEqual(created.status, 201, created.body)
        claim_url = created.headers['Location']
        before_manifest = extract_manifest(created.body)
        before_codes = {int(c['data-slip-slot']): c['data-slip-code']
                        for c in created.elements('section', **{'data-slip-slot': None})}

        reclaimed = self.teacher.get(claim_url)
        self.assertEqual(reclaimed.status, 200)
        self.assertEqual(extract_manifest(reclaimed.body), before_manifest)
        self.assertEqual({int(c['data-slip-slot']): c['data-slip-code']
                          for c in reclaimed.elements('section', **{'data-slip-slot': None})},
                         before_codes)

        # 草稿改名（头两条引用的第一条同名 P 前提）。
        with closing(sqlite3.connect(self.path)) as db:
            payload = json.loads(db.execute(
                'SELECT payload FROM proof_records ORDER BY id LIMIT 1').fetchone()[0])
        draft_id = payload['draft_id']
        edited = self.teacher.post(f'/draft/{draft_id}/edit', action_name='rename_assumption',
                                  assumption=fixture['origins'][0], name='讲评后改名')
        self.assertEqual(edited.status, 200, edited.body)

        # 重启证题台（新 WSGI 应用 + 幂等建表）后按讲评号复领。
        initialize_database(self.path)
        restarted_teacher = Browser(create_app(self.path), 'teacher')
        after = restarted_teacher.get(claim_url)
        self.assertEqual(after.status, 200)
        self.assertEqual(extract_manifest(after.body), before_manifest)
        self.assertEqual({int(c['data-slip-slot']): c['data-slip-code']
                          for c in after.elements('section', **{'data-slip-slot': None})},
                         before_codes)

        with closing(_connection(self.path)) as db:
            stored = load_round(db, 'J-000001')
        self.assertIsNotNone(stored)
        self.assertEqual(stored.manifest_text, before_manifest)
        self.assertEqual([slip.code for slip in stored.slips],
                         [before_codes[s] for s in (1, 2, 3)])

        missing = self.teacher.get('/commentary/J-000999?role=teacher')
        self.assertEqual(missing.status, 404)
        missing.one('div', **{'data-result': 'round_missing'})

    def test_round_uses_exact_receipt_when_same_draft_submitted_twice(self):
        self.document()
        self.exercise()
        self.choose(self.choices(self.inner_step), self.outer_source)
        first = self.submit()
        second = self.submit()
        self.assertEqual(first.headers['Location'], '/review?role=teacher&number=P-000001')
        self.assertEqual(second.headers['Location'], '/review?role=teacher&number=P-000002')

        created = self.teacher.post('/review/round', number='P-000002',
                                    round_steps=[str(self.root_step), str(self.inner_step)])
        self.assertEqual(created.status, 201, created.body)
        self.assertEqual(created.one('section', **{'data-round': None})['data-round'], 'J-000001')
        self.assertIn('来源提交号 P-000002', created.body)
        with closing(_connection(self.path)) as db:
            stored = load_round(db, 'J-000001')
        self.assertEqual(stored.receipt_number, 'P-000002')
        self.assertEqual(stored.record_id, 2)
        self.assertEqual([slip.slot for slip in stored.slips], [1, 2])

    def test_role_gate_and_exports(self):
        self.prepare_fixture_paper()
        created = self.teacher.post('/review/round', number='P-000001',
                                    round_steps=['1', '2', '3'])
        self.assertEqual(created.status, 201, created.body)
        codes = {int(c['data-slip-slot']): c['data-slip-code']
                 for c in created.elements('section', **{'data-slip-slot': None})}

        student = Browser(self.app, 'student')
        forbidden = student.get('/commentary/J-000001?role=student')
        self.assertEqual(forbidden.status, 403)
        forbidden_post = student.post('/review/round', number='P-000001',
                                      round_steps=['1', '2'])
        self.assertEqual(forbidden_post.status, 403)

        manifest_resp = self.teacher.get('/commentary/J-000001/manifest')
        self.assertEqual(manifest_resp.status, 200)
        self.assertTrue(manifest_resp.headers['Content-Type'].startswith('application/json'))
        self.assertEqual(json.loads(manifest_resp.body)['round'], 'J-000001')

        slip_resp = self.teacher.get('/commentary/J-000001/slips/2')
        self.assertEqual(slip_resp.status, 200)
        self.assertTrue(slip_resp.headers['Content-Type'].startswith('text/plain'))
        self.assertEqual(slip_resp.body.strip(), codes[2])

        bad_slot = self.teacher.get('/commentary/J-000001/slips/9')
        self.assertEqual(bad_slot.status, 404)

    def test_round_size_and_membership_validation(self):
        self.publish(premises='P', conclusion='P', rules=('reiterate',))
        self.enter('九步学员')
        steps = []
        for _ in range(9):
            step = self.step(self.root, 'P', 'reiterate')
            opened = self.choices(step)
            self.choose(opened, self.premise)
            steps.append(str(step))
        self.check().one('section', **{'data-check': 'ready'})
        receipt = self.submit()
        review_path = receipt.headers['Location']

        too_many = self.teacher.post('/review/round', number='P-000001', round_steps=steps)
        self.assertEqual(too_many.status, 422, too_many.body)
        too_many.one('div', **{'data-result': 'round_create_failed'})
        self.assertIn('2 至 8', too_many.body)
        self.assertEqual(self.rows('SELECT COUNT(*) FROM commentary_rounds'), [(0,)])

        foreign = self.teacher.post('/review/round', number='P-000001',
                                    round_steps=['1', '999'])
        self.assertEqual(foreign.status, 422)
        self.assertIn('不属于这份已交卷', foreign.body)

        one = self.teacher.post('/review/round', number='P-000001', round_steps=['1'])
        self.assertEqual(one.status, 422)
        self.assertIn('2 至 8', one.body)

        eight = self.teacher.post('/review/round', number='P-000001', round_steps=steps[:8])
        self.assertEqual(eight.status, 201, eight.body)
        self.assertEqual(eight.one('section', **{'data-round': None})['data-round'], 'J-000001')
        self.assertEqual(len(eight.elements('section', **{'data-slip-slot': None})), 8)

        two = self.teacher.post('/review/round', number='P-000001', round_steps=steps[7:9])
        self.assertEqual(two.status, 201, two.body)
        self.assertEqual(two.one('section', **{'data-round': None})['data-round'], 'J-000002')

        unknown_receipt = self.teacher.post('/review/round', number='P-000999',
                                            round_steps=['1', '2'])
        self.assertEqual(unknown_receipt.status, 404)


class IndependentVerifierTests(WorkshopCase):
    def setUp(self):
        super().setUp()
        self.app = self.teacher.app
        self._verify_dir = TemporaryDirectory()
        self.addCleanup(self._verify_dir.cleanup)
        self.verify_path = Path(self._verify_dir.name) / 'verify.sqlite3'
        initialize_verify_database(self.verify_path)
        self.verify_app = create_verify_app(self.verify_path)
        self.reviewer = Browser(self.verify_app, 'reviewer')
        fixture = prepare_example(self.app)
        created = self.teacher.post('/review/round', number='P-000001',
                                    round_steps=['3', '1', '2'])
        self.assertEqual(created.status, 201, created.body)
        self.manifest_text = extract_manifest(created.body)
        self.codes = {int(c['data-slip-slot']): c['data-slip-code']
                      for c in created.elements('section', **{'data-slip-slot': None})}
        second = self.teacher.post('/review/round', number='P-000001', round_steps=['1', '2'])
        self.assertEqual(second.status, 201, second.body)
        self.other_round_code = {int(c['data-slip-slot']): c['data-slip-code']
                                  for c in second.elements('section',
                                                           **{'data-slip-slot': None})}[1]

    def load_bench(self, manifest=None):
        response = self.reviewer.post('/verify/load', manifest=manifest or self.manifest_text)
        self.assertEqual(response.status, 303, response.body)
        bench_url = response.headers['Location']
        page = self.reviewer.get(bench_url)
        self.assertEqual(page.status, 200)
        return bench_url

    def enter(self, bench_url, code):
        return self.reviewer.post(bench_url + '/check', slip=code)

    def test_home_and_manifest_validation(self):
        home = self.reviewer.get('/')
        self.assertEqual(home.status, 200)
        self.assertTrue(home.elements('form', action='/verify/load'))
        bad = self.reviewer.post('/verify/load', manifest='not-json')
        self.assertEqual(bad.status, 422)
        bad.one('div', **{'data-result': 'manifest_invalid'})

        missing_bench = self.reviewer.get('/verify/bench/not-a-valid-token!!')
        self.assertEqual(missing_bench.status, 404)

    def test_full_pair_flow_same_and_different(self):
        bench_url = self.load_bench()

        first = self.enter(bench_url, self.codes[1])
        self.assertEqual(first.status, 200, first.body)
        first.one('div', **{'data-verify-result': WAITING_SECOND})
        self.assertIn('待第二条', first.body)
        verified = first.elements('li', **{'data-verified-slip': None})
        self.assertEqual([item['data-verified-slip'] for item in verified], ['1'])

        second = self.enter(bench_url, self.codes[2])
        self.assertEqual(second.status, 200, second.body)
        pair = second.one('li', **{'data-pair-a': '1', 'data-pair-b': '2'})
        self.assertEqual(pair['data-verdict'], SAME_SOURCE)
        self.assertIn('同源', second.body)

        # 同一核验台继续录入第 3 条：与前两条均为异源。
        third = self.enter(bench_url, self.codes[3])
        self.assertEqual(third.status, 200, third.body)
        self.assertEqual(third.one('li', **{'data-pair-a': '1', 'data-pair-b': '3'})
                         ['data-verdict'], DIFFERENT_SOURCE)
        self.assertEqual(third.one('li', **{'data-pair-a': '2', 'data-pair-b': '3'})
                         ['data-verdict'], DIFFERENT_SOURCE)
        self.assertIn('异源', third.body)
        bench = self.reviewer.get(bench_url)
        self.assertEqual(len(bench.elements('li', **{'data-verified-slip': None})), 3)
        # 核验页只展示四个允许字段，不出现任何禁用信息。
        for banned in ('陈小满', '内部讲评备注', 'review-practice', '根 /', '声明 #'):
            self.assertNotIn(banned, bench.body)

    def test_instead_use_third_shows_different(self):
        bench_url = self.load_bench()
        waiting = self.enter(bench_url, self.codes[1])
        waiting.one('div', **{'data-verify-result': WAITING_SECOND})
        verdict = self.enter(bench_url, self.codes[3])
        pair = verdict.one('li', **{'data-pair-a': '1', 'data-pair-b': '3'})
        self.assertEqual(pair['data-verdict'], DIFFERENT_SOURCE)

    def test_wrong_round_tamper_and_duplicate_refused(self):
        bench_url = self.load_bench()
        self.enter(bench_url, self.codes[1])
        self.enter(bench_url, self.codes[2])

        wrong = self.enter(bench_url, self.other_round_code)
        self.assertEqual(wrong.status, 409, wrong.body)
        wrong.one('div', **{'data-verify-result': WRONG_ROUND})

        mutated = self._tamper(self.codes[1])
        tampered = self.enter(bench_url, mutated)
        self.assertEqual(tampered.status, 422, tampered.body)
        tampered.one('div', **{'data-verify-result': TAMPERED})

        duplicate = self.enter(bench_url, self.codes[1])
        self.assertEqual(duplicate.status, 409, duplicate.body)
        duplicate.one('div', **{'data-verify-result': DUPLICATE_SLIP})

        empty = self.enter(bench_url, '')
        self.assertEqual(empty.status, 422)
        empty.one('div', **{'data-verify-result': 'invalid_slip'})

        final = self.reviewer.get(bench_url)
        self.assertEqual([item['data-verified-slip']
                          for item in final.elements('li', **{'data-verified-slip': None})],
                         ['1', '2'])
        pairs = [(item['data-pair-a'], item['data-pair-b'], item['data-verdict'])
                 for item in final.elements('li', **{'data-pair-a': None})]
        self.assertEqual(pairs, [('1', '2', SAME_SOURCE)])

    def test_bench_persists_across_verifier_restart(self):
        bench_url = self.load_bench()
        self.enter(bench_url, self.codes[1])
        restarted = Browser(create_verify_app(self.verify_path), 'reviewer')
        page = restarted.get(bench_url)
        self.assertEqual(page.status, 200)
        self.assertEqual([item['data-verified-slip']
                         for item in page.elements('li', **{'data-verified-slip': None})], ['1'])
        self.enter_with(restarted, bench_url, self.codes[2])
        page = restarted.get(bench_url)
        self.assertEqual(page.one('li', **{'data-pair-a': '1', 'data-pair-b': '2'})
                         ['data-verdict'], SAME_SOURCE)

    def test_stateless_alias_endpoint(self):
        bench_url = self.load_bench()
        token = bench_url.split('/')[-1]
        aliased = self.reviewer.post('/verify/check', bench=token, slip=self.codes[1])
        self.assertEqual(aliased.status, 200, aliased.body)
        aliased.one('div', **{'data-verify-result': WAITING_SECOND})

    @staticmethod
    def enter_with(browser, bench_url, code):
        return browser.post(bench_url + '/check', slip=code)

    @staticmethod
    def _tamper(code):
        prefix, payload_b64, mac_b64 = code.split('.')
        pos = len(mac_b64) // 2
        replacement = 'Z' if mac_b64[pos] != 'Z' else 'Y'
        return '.'.join((prefix, payload_b64,
                          mac_b64[:pos] + replacement + mac_b64[pos + 1:]))


class MaterialPrivacyTests(WorkshopCase):
    def test_manifest_or_single_slip_cannot_correlate_unarrived_slips(self):
        prepare_example(self.teacher.app)
        created = self.teacher.post('/review/round', number='P-000001',
                                    round_steps=['1', '2', '3'])
        self.assertEqual(created.status, 201, created.body)
        manifest_text = extract_manifest(created.body)
        codes = {int(c['data-slip-slot']): c['data-slip-code']
                 for c in created.elements('section', **{'data-slip-slot': None})}
        manifest = load_manifest(manifest_text)
        info1 = inspect_slip(manifest, codes[1]).info
        info3 = inspect_slip(manifest, codes[3]).info

        # 验单原文不携带任何证条代码、来源标签或 nonce，因此没有轮内步号->来源对照。
        for secret in (info1.source_tag, info1.nonce, info3.source_tag, info3.nonce,
                        codes[1], codes[2], codes[3]):
            self.assertNotIn(secret, manifest_text)
        # 本例第 1、3 条异源；只拿到验单和第 1 条时，无法读到第 3 条的标签。
        self.assertNotEqual(info1.source_tag, info3.source_tag)

        # 同一原卷再开一轮：标签按轮重新随机，跨轮不可链接，轮内分组仍正确。
        second = self.teacher.post('/review/round', number='P-000001',
                                   round_steps=['1', '2', '3'])
        self.assertEqual(second.status, 201, second.body)
        manifest2 = load_manifest(extract_manifest(second.body))
        codes2 = {int(c['data-slip-slot']): c['data-slip-code']
                  for c in second.elements('section', **{'data-slip-slot': None})}
        i1 = inspect_slip(manifest2, codes2[1]).info
        i2 = inspect_slip(manifest2, codes2[2]).info
        i3b = inspect_slip(manifest2, codes2[3]).info
        self.assertEqual(i1.source_tag, i2.source_tag)
        self.assertNotEqual(i1.source_tag, i3b.source_tag)
        self.assertNotEqual(i1.source_tag, info1.source_tag)


class DemoEntryTests(unittest.TestCase):
    def test_demo_walks_full_commentary_flow(self):
        import review_fixture
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = review_fixture.main(['demo'])
        self.assertEqual(status, 0)
        text = output.getvalue()
        self.assertIn('POINTWISE_REVIEW_FIXTURE', text)
        marker = next(line for line in text.splitlines() if line.startswith('POINTWISE_COMMENTARY '))
        summary = json.loads(marker[len('POINTWISE_COMMENTARY '):])
        self.assertTrue(summary['ok'])
        self.assertEqual(summary['round'], 'J-000001')
        self.assertEqual(summary['post_selection_order'], ['3', '1', '2'])
        self.assertEqual([item['slot'] for item in summary['paper_order_slots']], [1, 2, 3])
        self.assertEqual(summary['source_relation'],
                         {'1_2': SAME_SOURCE, '1_3': DIFFERENT_SOURCE, '2_3': DIFFERENT_SOURCE})
        self.assertEqual(summary['verifier_results']['first_slip'], WAITING_SECOND)
        self.assertEqual(summary['verifier_results']['slip_two_pair'], SAME_SOURCE)
        self.assertEqual(summary['verifier_results']['slip_three_pair'], DIFFERENT_SOURCE)
        self.assertEqual(summary['verifier_results']['wrong_round'], WRONG_ROUND)
        self.assertEqual(summary['verifier_results']['tampered'], TAMPERED)
        self.assertEqual(summary['verifier_results']['duplicate_same_slip'], DUPLICATE_SLIP)
        self.assertTrue(summary['reclaim_identical'])
        self.assertTrue(summary['identical_after_draft_edit_and_platform_restart'])
        self.assertIn('commentary.verify_server', summary['verify_site_command'])


if __name__ == '__main__':
    unittest.main()
