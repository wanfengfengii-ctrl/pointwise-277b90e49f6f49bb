"""证条与验单的便携编码和完整性校验。

设计要点
--------
* 验单是讲评员事先可信保存的信任锚，只含讲评号、证条总数和每轮随机
  核验密钥 ``key``；不含学员、原声明号、块路径、备注，也不含任何
  “轮内步号 -> 来源”的对照，因此仅凭验单无法核实未到证条之间的关系。
* 每张证条的代码是 ``前缀.载荷._MAC`` 三段式：载荷里只有允许展示的
  讲评号、轮内步号、结论、规则，以及一个按“交卷时实际使用的声明发生
  记录”分组的随机来源标签 ``g`` 和随机 nonce。
* 同一冻结声明对应的各步拿到相同的随机标签；不同声明（即使同名同式，
  例如两条都叫 P 的前提）拿到不同标签。标签是一次性随机值，无法从声明
  编号或公式反推，持有验单密钥也不能为未到证条计算标签。
* MAC 使用验单中的轮密钥，任何对代码正文的改动都会使校验失败。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from typing import Any

from commentary import MANIFEST_KIND, MANIFEST_VERSION, SLIP_PREFIX, SLIP_VERSION


class TokenError(ValueError):
    """编码或完整性材料不合法。"""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


def b64url_decode(text: str) -> bytes:
    if not isinstance(text, str) or not text or any(ch not in
            'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'
            for ch in text):
        raise TokenError('malformed', '编码不是合法的 base64url 材料。')
    padded = text + '=' * (-len(text) % 4)
    try:
        return base64.urlsafe_b64decode(padded.encode('ascii'))
    except (ValueError, TypeError) as exc:
        raise TokenError('malformed', '编码无法解码。') from exc


def new_round_key() -> bytes:
    return secrets.token_bytes(32)


def new_source_tag() -> str:
    """同一冻结声明分组共用的随机标签。"""
    return b64url_encode(secrets.token_bytes(16))


def new_nonce() -> str:
    return b64url_encode(secrets.token_bytes(12))


def key_to_text(key: bytes) -> str:
    return b64url_encode(key)


def key_from_text(text: str) -> bytes:
    raw = b64url_decode(text)
    if len(raw) != 32:
        raise TokenError('manifest_invalid', '验单中的核验密钥长度不正确。')
    return raw


def canonical_json(document: dict[str, Any]) -> bytes:
    return json.dumps(document, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':')).encode('utf-8')


def build_manifest_text(*, round_number: str, count: int, key: bytes) -> str:
    document = {
        'kind': MANIFEST_KIND,
        'version': MANIFEST_VERSION,
        'round': round_number,
        'count': count,
        'key': key_to_text(key),
    }
    return json.dumps(document, ensure_ascii=False, indent=2, sort_keys=False)


def parse_manifest_text(text: str) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip():
        raise TokenError('manifest_invalid', '验单为空，请粘贴事先可信保存的验单全文。')
    try:
        document = json.loads(text)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise TokenError('manifest_invalid', '验单不是有效的 JSON 材料。') from exc
    if not isinstance(document, dict):
        raise TokenError('manifest_invalid', '验单格式不正确。')
    if document.get('kind') != MANIFEST_KIND:
        raise TokenError('manifest_invalid', '这不是青禾分条讲评的验单。')
    if document.get('version') != MANIFEST_VERSION:
        raise TokenError('manifest_invalid', '验单版本不受支持。')
    round_number = document.get('round')
    if not isinstance(round_number, str) or not round_number:
        raise TokenError('manifest_invalid', '验单缺少讲评号。')
    count = document.get('count')
    if not isinstance(count, int) or isinstance(count, bool) or not (2 <= count <= 8):
        raise TokenError('manifest_invalid', '验单中的证条数量须为 2 至 8。')
    key_from_text(document.get('key', ''))
    return document


def _sign(payload_b64: str, key: bytes) -> str:
    signed = f'{SLIP_PREFIX}.{payload_b64}'.encode('ascii')
    return b64url_encode(hmac.new(key, signed, hashlib.sha256).digest())


def encode_slip(*, round_number: str, slot: int, conclusion: str, rule: str,
                source_tag: str, nonce: str, key: bytes) -> str:
    payload = {
        'v': SLIP_VERSION,
        'r': round_number,
        's': slot,
        'f': conclusion,
        'u': rule,
        'g': source_tag,
        'n': nonce,
    }
    payload_b64 = b64url_encode(canonical_json(payload))
    mac_b64 = _sign(payload_b64, key)
    return f'{SLIP_PREFIX}.{payload_b64}.{mac_b64}'


def decode_slip_code(code: str) -> tuple[dict[str, Any], str, str]:
    """只做结构解码，不校验 MAC。返回 (载荷, payload_b64, mac_b64)。"""
    if not isinstance(code, str):
        raise TokenError('invalid_slip', '证条代码缺失。')
    code = code.strip()
    parts = code.split('.')
    if len(parts) != 3 or parts[0] != SLIP_PREFIX or not parts[1] or not parts[2]:
        raise TokenError('invalid_slip', '无法识别的证条代码，请录入证条上的完整代码。')
    try:
        payload = json.loads(b64url_decode(parts[1]).decode('utf-8'))
    except (TokenError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TokenError('tampered', '证条代码无法读取，可能被改动或录入不完整。') from exc
    if not isinstance(payload, dict) or payload.get('v') != SLIP_VERSION:
        raise TokenError('tampered', '证条代码版本或正文不正确。')
    return payload, parts[1], parts[2]


def verify_slip_mac(code: str, key: bytes) -> dict[str, Any]:
    """解码并验 MAC；失败抛 TokenError(code='tampered')。"""
    payload, payload_b64, mac_b64 = decode_slip_code(code)
    try:
        provided = b64url_decode(mac_b64)
    except TokenError as exc:
        raise TokenError('tampered', '证条校验码损坏，正文可能被改动。') from exc
    expected_text = _sign(payload_b64, key)
    expected = b64url_decode(expected_text)
    if not hmac.compare_digest(provided, expected):
        raise TokenError('tampered', '证条未通过完整性校验：正文被改动或代码录入有误。')
    return payload
