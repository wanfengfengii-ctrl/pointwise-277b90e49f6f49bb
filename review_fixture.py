"""Prepare an ordinary submitted proof for the commentary exercise.

``demo`` 在临时库中走通完整的分条讲评闭环：
原卷准备 -> 教师在复阅页按任意勾选顺序开轮（轮内步号按卷内顺序）
-> 领取验单与匿名证条 -> 改稿并重启后按讲评号复领仍一致
-> 独立核验站（独立数据库、不接触证题台）逐条验条，覆盖待第二条、
同源、异源、错轮、篡改、同条重复 -> 独立核验站真实 HTTP 自检。
"""

import argparse
import html
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen
from wsgiref.simple_server import make_server

from tests.support import Browser
from web.application import create_app, initialize_database, main as workshop_main
from web.verify_site import create_verify_app, initialize_verify_database
from commentary.tokens import decode_slip_code
from commentary.verify import (
    DIFFERENT_SOURCE,
    SAME_SOURCE,
    WAITING_SECOND,
    WRONG_ROUND,
    DUPLICATE_SLIP,
    TAMPERED,
    inspect_slip,
    load_manifest,
)


def expect(response, status):
    if response.status != status:
        raise AssertionError(f"Expected HTTP {status}, got {response.status}: {response.body}")
    return response


def prepare_example(app):
    teacher = Browser(app, "teacher")
    student = Browser(app, "student")
    session = "review-practice"
    expect(teacher.post("/open", session=session, title="同文的两条前提", premises="P\nP",
                        conclusion="P", rules=("reiterate",)), 200)
    entered = expect(student.post("/enter", session=session, student="陈小满"), 303)
    draft_url = entered.headers["Location"]
    editor = urlsplit(draft_url).path
    page = expect(student.get(draft_url), 200)
    root = page.one("section", **{"data-block": None, "data-parent": ""})["data-block"]
    origins = tuple(row["data-assumption"] for row in page.elements("li", **{"data-assumption-block": root}))
    first, second = origins
    if first == second:
        raise AssertionError("Expected two different premise occurrences")
    for origin in origins:
        expect(teacher.post(editor + "/edit", action_name="rename_assumption", assumption=origin, name="h"), 200)
    renamed = expect(student.get(draft_url), 200)
    names = [row["data-assumption-name"] for row in renamed.elements("li", **{"data-assumption-block": root})]
    if names != ["h", "h"]:
        raise AssertionError(f"Unexpected declarations: {names}")

    steps = []
    for index, origin in enumerate((first, first, second), 1):
        page = expect(student.post(editor + "/edit", action_name="add_step", block=root, formula="P",
                                   rule="reiterate", note=f"内部讲评备注 {index}"), 200)
        step = page.elements("article", **{"data-step-block": root})[-1]["data-step"]
        choose_path = f"{editor}/steps/{step}/choose"
        choose = expect(student.get(choose_path), 200)
        value = choose.one("input", name="choice", **{"data-choice-source": origin})["value"]
        expect(student.post(choose_path, choice=value), 200)
        steps.append(step)

    expect(student.get(editor + "/check"), 200).one("section", **{"data-check": "ready"})
    receipt = expect(student.post(editor + "/submit"), 201)
    review_path = receipt.headers["Location"]
    frozen = expect(teacher.get(review_path), 200)
    rows = frozen.elements("article", **{"data-frozen-step": None})
    readback = [(row["data-frozen-step"], row["data-frozen-formula"], row["data-frozen-origin"]) for row in rows]
    expected = list(zip(steps, ("P", "P", "P"), (first, first, second)))
    if readback != expected:
        raise AssertionError(f"Expected {expected}, got {readback}")
    return {"review": review_path, "steps": steps, "origins": [row[2] for row in readback],
            "draft": editor}


def print_example(path):
    initialize_database(path)
    result = prepare_example(create_app(path))
    print("POINTWISE_REVIEW_FIXTURE " + json.dumps(result, ensure_ascii=False), flush=True)


def _extract_round(page):
    section = page.one("section", **{"data-round": None})
    number = section["data-round"]
    match = re.search(r'<textarea[^>]*data-manifest-text[^>]*>(.*?)</textarea>', page.body, re.S)
    if match is None:
        raise AssertionError("发行页缺少验单文本")
    manifest_text = html.unescape(match.group(1)).strip()
    cards = page.elements("section", **{"data-slip-slot": None})
    slips = {int(card["data-slip-slot"]): card["data-slip-code"] for card in cards}
    if sorted(slips) != list(range(1, len(slips) + 1)):
        raise AssertionError(f"证条轮内步号不连续：{sorted(slips)}")
    return number, manifest_text, slips


def _card_html(body, slot):
    match = re.search(r'<section class="panel slip"[^>]*data-slip-slot="%d".*?</section>' % slot,
                      body, re.S)
    if match is None:
        raise AssertionError(f"缺少第 {slot} 张证条卡片")
    return match.group(0)


def _mutate_mac(code):
    prefix, payload_b64, mac_b64 = code.split(".")
    pos = len(mac_b64) // 2
    replacement = "Z" if mac_b64[pos] != "Z" else "Y"
    mutated = mac_b64[:pos] + replacement + mac_b64[pos + 1:]
    return ".".join((prefix, payload_b64, mutated))


def run_commentary_walkthrough(app, db_path: Path, workdir: Path, fixture: dict) -> dict:
    teacher = Browser(app, "teacher")
    query = parse_qs(urlsplit(fixture["review"]).query)
    receipt_number = query["number"][0]

    # 1) 教师在复阅页勾选第三、第一、第二步（乱序提交），开一轮讲评。
    review_page = expect(teacher.get(fixture["review"]), 200)
    checkboxes = review_page.elements("input", name="round_steps")
    paper_order = {item["value"]: int(item["data-paper-order"]) for item in checkboxes}
    if paper_order != {step: index + 1 for index, step in enumerate(fixture["steps"])}:
        raise AssertionError(f"复阅页卷内顺序标记错误：{paper_order}")
    post_order = [fixture["steps"][2], fixture["steps"][0], fixture["steps"][1]]
    issued = expect(teacher.post("/review/round", number=receipt_number,
                                 round_steps=post_order), 201)
    claim_location = issued.headers["Location"]
    round_number, manifest_text, slips = _extract_round(issued)
    if round_number != "J-000001":
        raise AssertionError(f"首个讲评号应为 J-000001，实际 {round_number}")
    if list(slips) != [1, 2, 3]:
        raise AssertionError("证条未按卷内顺序编号")

    # 2) 证条卡片只含四个允许字段，且材料不含任何禁用信息。
    forbidden = ("陈小满", "review-practice", "内部讲评备注", "根", "声明 #", "data-origin",
                 "block_path", "备注")
    for slot in (1, 2, 3):
        card = _card_html(issued.body, slot)
        for allowed in (round_number, f"轮内第 {slot} 条",
                        'data-field="conclusion"><code>P</code>',
                        'data-field="rule">重申<'):
            if allowed not in card:
                raise AssertionError(f"第 {slot} 张证条缺少允许展示的 {allowed!r}")
        for banned in forbidden:
            if banned in card:
                raise AssertionError(f"第 {slot} 张证条披露了禁用内容 {banned!r}")
    manifest_doc = json.loads(manifest_text)
    if set(manifest_doc) != {"kind", "version", "round", "count", "key"}:
        raise AssertionError(f"验单字段超出允许范围：{sorted(manifest_doc)}")
    if manifest_doc["round"] != round_number or manifest_doc["count"] != 3:
        raise AssertionError("验单头部字段不正确")
    for banned in ("陈小满", "review-practice", "内部讲评备注", "根", "P-000001"):
        if banned in manifest_text:
            raise AssertionError(f"验单披露了禁用内容 {banned!r}")

    # 引擎层确认：标签只按冻结的实际声明发生记录分组（前两步同源，第三步异源）。
    manifest = load_manifest(manifest_text)
    infos = {}
    for slot, code in slips.items():
        outcome = inspect_slip(manifest, code)
        if not outcome.ok:
            raise AssertionError(f"发行证条 {slot} 自检失败：{outcome.message}")
        infos[slot] = outcome.info
    if infos[1].source_tag != infos[2].source_tag:
        raise AssertionError("前两步实际采用同一条声明，标签应当相同")
    if infos[1].source_tag == infos[3].source_tag:
        raise AssertionError("第三步采用另一条同名同式声明，标签应当不同")
    payload_keys = set(decode_slip_code(slips[1])[0])
    if payload_keys != {"v", "r", "s", "f", "u", "g", "n"}:
        raise AssertionError(f"证条代码载荷字段越界：{sorted(payload_keys)}")

    # 3) 再开一轮（只用前两步），其证条用于“错轮”演练。
    second = expect(teacher.post("/review/round", number=receipt_number,
                                 round_steps=["1", "2"]), 201)
    second_number, second_manifest, second_slips = _extract_round(second)
    if second_number != "J-000002" or set(second_slips) != {1, 2}:
        raise AssertionError(f"第二轮发行异常：{second_number} {sorted(second_slips)}")
    wrong_round_code = second_slips[1]

    # 4) 按讲评号复领：同一应用取回完全相同的验单与证条。
    reclaimed = expect(teacher.get(claim_location), 200)
    _, manifest_again, slips_again = _extract_round(reclaimed)
    if manifest_again != manifest_text or slips_again != slips:
        raise AssertionError("复领结果与发行产物不一致")

    # 5) 教师改稿（改名原声明）并“重启”证题台后，复领仍一致。
    with closing(sqlite3.connect(db_path)) as db:
        row = db.execute("SELECT payload FROM proof_records ORDER BY id LIMIT 1").fetchone()
    proof_payload = json.loads(row[0])
    draft_id = proof_payload["draft_id"]
    renamed = expect(teacher.post(f"/draft/{draft_id}/edit", action_name="rename_assumption",
                                  assumption=fixture["origins"][0], name="讲评后改名"), 200)
    if "讲评后改名" not in renamed.body:
        raise AssertionError("改稿操作未生效")
    initialize_database(db_path)  # 等价于重启后幂等建表
    restarted = Browser(create_app(db_path), "teacher")
    after_restart = expect(restarted.get(claim_location), 200)
    _, manifest_restart, slips_restart = _extract_round(after_restart)
    if manifest_restart != manifest_text or slips_restart != slips:
        raise AssertionError("改稿或重启后复领产物发生变化")

    # 6) 验单事先可信保存为文件；独立核验站使用独立数据库，不接触证题台。
    saved_manifest = workdir / f"yanDan-{round_number}.json"
    saved_manifest.write_text(manifest_text, encoding="utf-8")
    verify_db = workdir / "verify.sqlite3"
    initialize_verify_database(verify_db)
    reviewer = Browser(create_verify_app(verify_db), "reviewer")
    home = expect(reviewer.get("/"), 200)
    if "载入验单" not in home.body or "独立核验" not in home.body:
        raise AssertionError("核验站首页缺少载入入口或独立标识")
    trusted_manifest = saved_manifest.read_text(encoding="utf-8")

    load_resp = expect(reviewer.post("/verify/load", manifest=trusted_manifest), 303)
    bench_url = load_resp.headers["Location"]
    expect(reviewer.get(bench_url), 200)

    def enter(code, bench=bench_url):
        return reviewer.post(bench + "/check", slip=code)

    first_entry = expect(enter(slips[1]), 200)
    first_banner = first_entry.one("div", **{"data-verify-result": WAITING_SECOND})
    if "待第二条" not in first_entry.body:
        raise AssertionError("首张证条验真后未显示待第二条")
    second_entry = expect(enter(slips[2]), 200)
    pair_same = second_entry.one("li", **{"data-pair-a": "1", "data-pair-b": "2"})
    if pair_same["data-verdict"] != SAME_SOURCE or "同源" not in second_entry.body:
        raise AssertionError("第 1、2 条应判同源")

    # 另开一个核验台，走“只交第 1 条后改用第 3 条”的路径。
    bench2_url = expect(reviewer.post("/verify/load", manifest=trusted_manifest), 303).headers["Location"]
    expect(reviewer.get(bench2_url), 200)
    expect(enter(slips[1], bench2_url), 200).one("div", **{"data-verify-result": WAITING_SECOND})
    third_entry = expect(enter(slips[3], bench2_url), 200)
    pair_diff = third_entry.one("li", **{"data-pair-a": "1", "data-pair-b": "3"})
    if pair_diff["data-verdict"] != DIFFERENT_SOURCE or "异源" not in third_entry.body:
        raise AssertionError("第 1、3 条应判异源（同名同式的两条不同前提）")

    # 7) 拒绝比较：错轮、篡改、同一条充作两条。
    wrong = enter(wrong_round_code)
    if wrong.status != 409:
        raise AssertionError(f"错轮应返回 409，实际 {wrong.status}")
    wrong.one("div", **{"data-verify-result": WRONG_ROUND})

    tampered = enter(_mutate_mac(slips[1]))
    if tampered.status != 422:
        raise AssertionError(f"篡改应返回 422，实际 {tampered.status}")
    tampered.one("div", **{"data-verify-result": TAMPERED})

    duplicate = enter(slips[1])
    if duplicate.status != 409:
        raise AssertionError(f"同条重复应返回 409，实际 {duplicate.status}")
    duplicate.one("div", **{"data-verify-result": DUPLICATE_SLIP})

    final_bench = expect(reviewer.get(bench_url), 200)
    verified_slots = [item["data-verified-slip"]
                     for item in final_bench.elements("li", **{"data-verified-slip": None})]
    if verified_slots != ["1", "2"]:
        raise AssertionError(f"被拒绝的录入不应留存，已验真条目为 {verified_slots}")
    pair_rows = [(item["data-pair-a"], item["data-pair-b"], item["data-verdict"])
                 for item in final_bench.elements("li", **{"data-pair-a": None})]
    if pair_rows != [("1", "2", SAME_SOURCE)]:
        raise AssertionError(f"拒绝比较后比对表异常：{pair_rows}")

    # 核验站重启（新应用对象、同一核验库）后核验台与记录仍在。
    restarted_verify = Browser(create_verify_app(verify_db), "reviewer")
    reopened = expect(restarted_verify.get(bench_url), 200)
    if len(reopened.elements("li", **{"data-verified-slip": None})) != 2:
        raise AssertionError("核验站重启后录入记录丢失")

    # 8) 独立核验站真实 HTTP 自检（不经过证题台进程）。
    httpd = make_server("127.0.0.1", 0, create_verify_app(verify_db))
    port = httpd.server_address[1]
    server_thread = Thread(target=httpd.serve_forever, daemon=True)
    server_thread.start()
    try:
        with urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as response:
            if response.status != 200 or response.read() != b"ok":
                raise AssertionError("核验站 /health 自检失败")
        with urlopen(f"http://127.0.0.1:{port}/", timeout=5) as response:
            if "分条讲评核验站".encode("utf-8") not in response.read():
                raise AssertionError("核验站首页 HTTP 自检失败")
    finally:
        httpd.shutdown()
        httpd.server_close()

    return {
        "ok": True,
        "case_id": "commentary_split_verify_reclaim",
        "receipt": receipt_number,
        "round": round_number,
        "post_selection_order": post_order,
        "paper_order_slots": [
            {"slot": slot, "step": fixture["steps"][slot - 1],
             "conclusion": infos[slot].conclusion, "rule": infos[slot].rule,
             "origin": fixture["origins"][slot - 1]}
            for slot in (1, 2, 3)
        ],
        "source_relation": {"1_2": SAME_SOURCE, "1_3": DIFFERENT_SOURCE, "2_3": DIFFERENT_SOURCE},
        "verifier_results": {
            "load_manifest": "ok",
            "first_slip": WAITING_SECOND,
            "slip_two_pair": SAME_SOURCE,
            "slip_three_pair": DIFFERENT_SOURCE,
            "wrong_round": WRONG_ROUND,
            "tampered": TAMPERED,
            "duplicate_same_slip": DUPLICATE_SLIP,
            "restart_persisted": True,
            "standalone_http": "ok",
        },
        "reclaim_identical": True,
        "identical_after_draft_edit_and_platform_restart": True,
        "verify_site_command": "python3 -B -m commentary.verify_server serve --host 127.0.0.1 --port 8010 --db verify.sqlite3",
        "verify_site_home": "http://127.0.0.1:8010/",
        "oracle": "三步均为 P/重申；冻结出处依次为声明发生记录 1、1、2。"
                  "前两步同一条声明->同源；第三步是同名同式的另一条 P 前提->异源。",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="原证题台的讲评练习原卷")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="在临时库造卷并走通分条讲评闭环")
    seed = commands.add_parser("seed", help="为现场网页演练生成一份原卷")
    seed.add_argument("--db", type=Path, required=True)
    serve = commands.add_parser("serve", help="启动原证题台")
    serve.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--db", type=Path, default=Path("workshop.sqlite3"))
    args = parser.parse_args(argv)

    if args.command == "serve":
        return workshop_main(["serve", "--db", str(args.db), "--port", str(args.port)])
    if args.command == "seed":
        try:
            with args.db.open("xb"):
                pass
        except FileExistsError:
            parser.error("请为讲评练习原卷使用新的数据库文件名。")
        print_example(args.db)
        return 0
    with TemporaryDirectory() as directory:
        workdir = Path(directory)
        db_path = workdir / "review-example.sqlite3"
        initialize_database(db_path)
        app = create_app(db_path)
        fixture = prepare_example(app)
        print("POINTWISE_REVIEW_FIXTURE " + json.dumps(fixture, ensure_ascii=False), flush=True)
        summary = run_commentary_walkthrough(app, db_path, workdir, fixture)
        print("POINTWISE_COMMENTARY " + json.dumps(summary, ensure_ascii=False, sort_keys=True),
              flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
