"""讲评轮的发行、冻结持久化与按讲评号复领。

一轮讲评从同一份已交冻结件（``proof_records``）中选 2–8 个步骤。
轮内步号严格按冻结步骤的卷内顺序（块树前序、块内保存次序）编号，
与教师在复阅页勾选的先后无关。

发行产物（验单文本与每张证条代码）在创建时一次性生成并原样落库；
之后草稿改名、改步骤或服务重启都不会改变复领结果。
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from sqlite3 import Connection
from typing import Iterable

from commentary import MAX_STEPS, MIN_STEPS
from commentary.tokens import (
    build_manifest_text,
    encode_slip,
    key_from_text,
    new_nonce,
    new_round_key,
    new_source_tag,
    parse_manifest_text,
)
from submission.receipts import make_receipt

ROUND_NUMBER = re.compile(r'J-([0-9]{6,19})')


def make_round_number(round_id: int) -> str:
    return f'J-{round_id:06d}'


def parse_round_number(value: str) -> int | None:
    """接受规范形式 ``J-000001``；拒绝多余前导零等非规范写法。"""
    if not isinstance(value, str):
        return None
    match = ROUND_NUMBER.fullmatch(value.strip())
    if match is None:
        return None
    key = int(match[1])
    if 0 < key <= 2**63 - 1 and match[0] == make_round_number(key):
        return key
    return None


@dataclass(frozen=True)
class SlipArtifact:
    slot: int
    step_id: int
    conclusion: str
    rule: str
    source_tag: str
    code: str


@dataclass(frozen=True)
class CommentaryRound:
    number: str
    receipt_number: str
    record_id: int
    manifest_text: str
    count: int
    slips: tuple[SlipArtifact, ...]

    def slip(self, slot: int) -> SlipArtifact | None:
        return next((item for item in self.slips if item.slot == slot), None)


def initialize_commentary(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS commentary_rounds (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        round_no TEXT NOT NULL UNIQUE,
        receipt_number TEXT NOT NULL,
        record_id INTEGER NOT NULL,
        payload TEXT NOT NULL
    )''')


def _parse_selected(raw_ids: Iterable[str], paper_index: dict[int, int]) -> tuple[int, ...]:
    """把表单勾选值规整为按卷内顺序排列的冻结步骤 id。"""
    chosen: set[int] = set()
    for raw in raw_ids:
        text = str(raw or '').strip()
        if not re.fullmatch(r'[1-9][0-9]{0,18}', text) or int(text) > 2**63 - 1:
            raise ValueError('所选步骤编号无效。')
        step_id = int(text)
        if step_id not in paper_index:
            raise ValueError('所选步骤不属于这份已交卷，不能跨卷开讲评。')
        chosen.add(step_id)
    ordered = tuple(sorted(chosen, key=lambda step_id: paper_index[step_id]))
    if not (MIN_STEPS <= len(ordered) <= MAX_STEPS):
        raise ValueError(f'每轮讲评须选择 {MIN_STEPS} 至 {MAX_STEPS} 个步骤（当前 {len(ordered)} 个）。')
    return ordered


def create_round(db: Connection, proof, selected_ids: Iterable[str], *, record_id: int) -> CommentaryRound:
    """为指定冻结记录创建一轮讲评并持久化发行产物。调用方负责写事务。

    ``record_id`` 是复阅提交号 ``P-<id>`` 对应的 ``proof_records.id``，
    必须与教师当前复阅的那份冻结件一致（同一草稿可多次交卷）。
    """
    paper_index = {step['id']: index for index, step in enumerate(proof.steps)}
    selected = _parse_selected(selected_ids, paper_index)
    receipt_number = make_receipt(record_id, ()).number

    next_id = db.execute('SELECT COALESCE(MAX(id), 0) + 1 FROM commentary_rounds').fetchone()[0]
    number = make_round_number(int(next_id))
    key = new_round_key()

    tag_by_origin: dict[int, str] = {}
    slips: list[SlipArtifact] = []
    for slot, step_id in enumerate(selected, 1):
        step = proof.steps[paper_index[step_id]]
        origin_id = step['origin']['id']
        if origin_id not in tag_by_origin:
            # 同源判定只认交卷冻结件里实际采用的声明发生记录；
            # 同名同式但不同的前提（如两条 P）得到不同标签。
            tag_by_origin[origin_id] = new_source_tag()
        code = encode_slip(
            round_number=number,
            slot=slot,
            conclusion=step['formula'],
            rule=step['rule'],
            source_tag=tag_by_origin[origin_id],
            nonce=new_nonce(),
            key=key,
        )
        slips.append(SlipArtifact(slot=slot, step_id=step_id,
                                  conclusion=step['formula'], rule=step['rule'],
                                  source_tag=tag_by_origin[origin_id], code=code))

    manifest_text = build_manifest_text(round_number=number, count=len(slips), key=key)
    # 回读校验，保证落库的验单文本可被独立核验站载入。
    parse_manifest_text(manifest_text)

    payload = {
        'number': number,
        'receipt_number': receipt_number,
        'record_id': record_id,
        'manifest_text': manifest_text,
        'slips': [slip.__dict__ for slip in slips],
    }
    db.execute(
        'INSERT INTO commentary_rounds (id, round_no, receipt_number, record_id, payload) '
        'VALUES (?, ?, ?, ?, ?)',
        (next_id, number, receipt_number, record_id,
         json.dumps(payload, ensure_ascii=False)),
    )
    return CommentaryRound(number=number, receipt_number=receipt_number, record_id=record_id,
                           manifest_text=manifest_text, count=len(slips), slips=tuple(slips))


def load_round(db: Connection, number: str) -> CommentaryRound | None:
    key = parse_round_number(number)
    if key is None:
        return None
    row = db.execute('SELECT payload FROM commentary_rounds WHERE id = ? OR round_no = ?',
                      (key, make_round_number(key))).fetchone()
    if row is None:
        return None
    data = json.loads(row['payload'])
    slips = tuple(
        SlipArtifact(slot=item['slot'], step_id=item['step_id'], conclusion=item['conclusion'],
                     rule=item['rule'], source_tag=item['source_tag'], code=item['code'])
        for item in data['slips']
    )
    return CommentaryRound(number=data['number'], receipt_number=data['receipt_number'],
                           record_id=data['record_id'], manifest_text=data['manifest_text'],
                           count=len(slips), slips=slips)


def manifest_key(round_: CommentaryRound) -> bytes:
    document = parse_manifest_text(round_.manifest_text)
    return key_from_text(document['key'])
