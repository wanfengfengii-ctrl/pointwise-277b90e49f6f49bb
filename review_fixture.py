"""Prepare an ordinary submitted proof for the commentary exercise."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from tests.support import Browser
from web.application import create_app, initialize_database, main as workshop_main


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
    return {"review": review_path, "steps": steps, "origins": [row[2] for row in readback]}


def print_example(path):
    initialize_database(path)
    result = prepare_example(create_app(path))
    print("POINTWISE_REVIEW_FIXTURE " + json.dumps(result, ensure_ascii=False), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="原证题台的讲评练习原卷")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="在临时库造卷并核对原卷复阅")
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
    else:
        with TemporaryDirectory() as directory:
            print_example(Path(directory) / "review-example.sqlite3")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
