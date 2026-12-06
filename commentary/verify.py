"""独立核验引擎：只依赖验单文本与逐条录入的证条代码。

该模块不导入证题台、不打开任何业务数据库，可供独立核验网页或脚本使用。
判定规则：

* 证条代码必须能用验单中的轮密钥通过 MAC 校验（验真、防篡改）；
* 证条载荷里的讲评号必须与验单一致（错轮拒绝比较）；
* 两张不同的同轮证条都验过后，比较发行时按冻结声明发生记录分配的
  随机来源标签：标签相同即同源，不同即异源；
* 同一条证条代码（或同一随机 nonce）充作两条时拒绝比较。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from commentary.rounds import parse_round_number
from commentary.tokens import (
    TokenError,
    key_from_text,
    parse_manifest_text,
    verify_slip_mac,
)

# 页面/接口使用的结果代码。
WAITING_SECOND = 'slip_verified_waiting'
PAIR_COMPARED = 'pair_compared'
WRONG_ROUND = 'wrong_round'
TAMPERED = 'tampered'
INVALID_SLIP = 'invalid_slip'
DUPLICATE_SLIP = 'duplicate_slip'
MANIFEST_INVALID = 'manifest_invalid'

SAME_SOURCE = 'same_source'
DIFFERENT_SOURCE = 'different_source'
SAME_SLIP = 'same_slip'


@dataclass(frozen=True)
class Manifest:
    number: str
    count: int
    key: bytes
    text: str


@dataclass(frozen=True)
class SlipInfo:
    code: str
    number: str
    slot: int
    conclusion: str
    rule: str
    source_tag: str
    nonce: str


@dataclass(frozen=True)
class EntryOutcome:
    ok: bool
    code: str
    message: str
    info: SlipInfo | None = None


@dataclass(frozen=True)
class PairVerdict:
    code: str
    label: str
    message: str
    slot_a: int
    slot_b: int


def load_manifest(text: str) -> Manifest:
    document = parse_manifest_text(text)
    number = document['round']
    if parse_round_number(number) is None:
        raise TokenError(MANIFEST_INVALID, '验单中的讲评号格式不正确。')
    return Manifest(number=number, count=int(document['count']),
                    key=key_from_text(document['key']), text=text)


def _slip_from_payload(code: str, payload: dict[str, Any]) -> SlipInfo:
    number = payload.get('r')
    slot = payload.get('s')
    conclusion = payload.get('f')
    rule = payload.get('u')
    tag = payload.get('g')
    nonce = payload.get('n')
    if (not isinstance(number, str) or parse_round_number(number) is None
            or not isinstance(slot, int) or isinstance(slot, bool)
            or not isinstance(conclusion, str) or not conclusion
            or not isinstance(rule, str) or not rule
            or not isinstance(tag, str) or not tag
            or not isinstance(nonce, str) or not nonce):
        raise TokenError(TAMPERED, '证条正文缺少必要字段或字段类型不正确。')
    return SlipInfo(code=code.strip(), number=number, slot=slot, conclusion=conclusion,
                     rule=rule, source_tag=tag, nonce=nonce)


def inspect_slip(manifest: Manifest, code: str) -> EntryOutcome:
    """核验单张证条。返回结构化结果；不抛业务异常。"""
    raw = (code or '').strip()
    if not raw:
        return EntryOutcome(False, INVALID_SLIP, '请录入证条上的完整代码。')
    # 先解出未验签的载荷以区分“错轮”与“篡改”：错轮材料本身是另一个
    # 轮次真实发行的证条，其讲评号与当前验单不同。
    try:
        from commentary.tokens import decode_slip_code
        payload, _, _ = decode_slip_code(raw)
    except TokenError as exc:
        return EntryOutcome(False, exc.code if exc.code in {INVALID_SLIP, TAMPERED} else TAMPERED,
                            str(exc))
    number = payload.get('r')
    if number != manifest.number:
        other = number if isinstance(number, str) else '未知轮次'
        return EntryOutcome(False, WRONG_ROUND,
                            f'这张证条属于讲评号 {other}，与已载入验单 {manifest.number} '
                            '不是同一轮；错轮证条拒绝比较。')
    try:
        verified = verify_slip_mac(raw, manifest.key)
        info = _slip_from_payload(raw, verified)
    except TokenError as exc:
        return EntryOutcome(False, exc.code if exc.code in {INVALID_SLIP, TAMPERED} else TAMPERED,
                            str(exc))
    if not (1 <= info.slot <= manifest.count):
        return EntryOutcome(False, TAMPERED, '证条的轮内步号不在验单登记范围内。')
    return EntryOutcome(True, 'verified',
                        f'讲评 {info.number} 轮内第 {info.slot} 条证条验真通过。', info)


def is_duplicate(info: SlipInfo, existing: Iterable[SlipInfo]) -> bool:
    for prior in existing:
        if prior.code == info.code or prior.nonce == info.nonce or prior.slot == info.slot:
            return True
    return False


def compare_slips(first: SlipInfo, second: SlipInfo) -> PairVerdict:
    """对两张已验真的同轮不同证条作同源/异源判定。"""
    if first.number != second.number:
        return PairVerdict(WRONG_ROUND, '错轮', '两张证条不属于同一讲评轮次，拒绝比较。',
                           first.slot, second.slot)
    if first.code == second.code or first.nonce == second.nonce or first.slot == second.slot:
        return PairVerdict(SAME_SLIP, '同一条', '拿同一条证条充作两条，拒绝比较。',
                           first.slot, second.slot)
    if first.source_tag == second.source_tag:
        return PairVerdict(SAME_SOURCE, '同源',
                           f'第 {first.slot} 条与第 {second.slot} 条按交卷时实际使用的'
                           '声明发生记录判定为同源。', first.slot, second.slot)
    return PairVerdict(DIFFERENT_SOURCE, '异源',
                       f'第 {first.slot} 条与第 {second.slot} 条使用了不同的声明发生记录；'
                       '即使名称与公式相同（如同名同式的两条 P 前提），也判为异源。',
                       first.slot, second.slot)
