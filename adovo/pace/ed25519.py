"""Pure-stdlib Ed25519 (RFC 8032) for offline-verifiable approval receipts.

The executor only ever needs the authority public key; signing keys stay inside
the independent approval authority store. No external crypto dependency.
"""
from __future__ import annotations

import hashlib
import secrets
from typing import Tuple

_Q = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _Q - 2, _Q)) % _Q
_I = pow(2, (_Q - 1) // 4, _Q)


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * pow(_D * y * y + 1, _Q - 2, _Q)
    x = pow(xx, (_Q + 3) // 8, _Q)
    if (x * x - xx) % _Q != 0:
        x = (x * _I) % _Q
    if (x * x - xx) % _Q != 0:
        raise ValueError("invalid curve point")
    if x & 1:
        x = _Q - x
    return x


_BY = (4 * pow(5, _Q - 2, _Q)) % _Q
_BX = _xrecover(_BY)
_B = (_BX % _Q, _BY % _Q, 1, (_BX * _BY) % _Q)
_ID = (0, 1, 1, 0)


def _add(p: Tuple[int, int, int, int], q: Tuple[int, int, int, int]) -> Tuple[int, int, int, int]:
    a = ((p[1] - p[0]) * (q[1] - q[0])) % _Q
    b = ((p[1] + p[0]) * (q[1] + q[0])) % _Q
    c = (2 * p[3] * q[3] * _D) % _Q
    d = (2 * p[2] * q[2]) % _Q
    e, f, g, h = (b - a) % _Q, (d - c) % _Q, (d + c) % _Q, (b + a) % _Q
    return (e * f % _Q, g * h % _Q, f * g % _Q, e * h % _Q)


def _mul(p: Tuple[int, int, int, int], e: int) -> Tuple[int, int, int, int]:
    q = _ID
    while e > 0:
        if e & 1:
            q = _add(q, p)
        p = _add(p, p)
        e >>= 1
    return q


def _eq(p: Tuple[int, int, int, int], q: Tuple[int, int, int, int]) -> bool:
    return (p[0] * q[2] - q[0] * p[2]) % _Q == 0 and (p[1] * q[2] - q[1] * p[2]) % _Q == 0


def _encode(p: Tuple[int, int, int, int]) -> bytes:
    zinv = pow(p[2], _Q - 2, _Q)
    x, y = (p[0] * zinv) % _Q, (p[1] * zinv) % _Q
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _decode(s: bytes) -> Tuple[int, int, int, int]:
    if len(s) != 32:
        raise ValueError("point encoding must be 32 bytes")
    val = int.from_bytes(s, "little")
    y = val & ((1 << 255) - 1)
    if y >= _Q:
        raise ValueError("point y out of field")
    sign = val >> 255
    x = _xrecover(y)
    if (x & 1) != sign:
        x = _Q - x
    p = (x, y, 1, (x * y) % _Q)
    if (-x * x + y * y - 1 - _D * x * x * y * y) % _Q != 0:
        raise ValueError("point not on curve")
    return p


def _clamp(h32: bytes) -> int:
    a = int.from_bytes(h32, "little")
    return (a & ((1 << 254) - 8)) | (1 << 254)


def generate_seed() -> bytes:
    return secrets.token_bytes(32)


def public_key_from_seed(seed: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes")
    h = hashlib.sha512(seed).digest()
    return _encode(_mul(_B, _clamp(h[:32])))


def sign(seed: bytes, message: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes")
    h = hashlib.sha512(seed).digest()
    a = _clamp(h[:32])
    prefix = h[32:]
    pub = _encode(_mul(_B, a))
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % _L
    big_r = _encode(_mul(_B, r))
    k = int.from_bytes(hashlib.sha512(big_r + pub + message).digest(), "little") % _L
    s = (r + k * a) % _L
    return big_r + s.to_bytes(32, "little")


def verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    if len(public_key) != 32 or len(signature) != 64:
        return False
    try:
        big_a = _decode(public_key)
        big_r = _decode(signature[:32])
    except ValueError:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    k = int.from_bytes(hashlib.sha512(signature[:32] + public_key + message).digest(), "little") % _L
    return _eq(_mul(_B, s), _add(big_r, _mul(big_a, k)))


def review_ed25519_ir(payload: Mapping[str, Any], *, backend: Optional[str] = None,
                      binary: Optional[str] = None) -> Dict[str, Any]:
    from .rust_ir import call_ir
    return call_ir("review_ed25519_ir", (payload,), {}, _review_ed25519_ir_python,
                   backend=backend, binary=binary)


def _review_ed25519_ir_python(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Pure JSON Ed25519 sign/verify check using caller-supplied test vectors only."""
    if not isinstance(payload, dict):
        return {"verdict": "FAIL", "reason": "payload_not_object"}

    def _hex_bytes(key: str, expected_len: Optional[int] = None) -> bytes:
        raw = payload.get(key)
        if not isinstance(raw, str):
            raise ValueError(key + "_not_string")
        try:
            data = bytes.fromhex(raw)
        except ValueError:
            raise ValueError(key + "_invalid_hex")
        if expected_len is not None and len(data) != expected_len:
            raise ValueError(key + "_wrong_length")
        return data

    try:
        if "message_hex" in payload:
            message = _hex_bytes("message_hex")
        elif "message_utf8" in payload and isinstance(payload["message_utf8"], str):
            message = payload["message_utf8"].encode("utf-8")
        else:
            raise ValueError("message_missing")
        if "seed_hex" in payload:
            seed = _hex_bytes("seed_hex", 32)
            pub = public_key_from_seed(seed)
            sig = sign(seed, message)
            if payload.get("expected_public_key_hex") and pub.hex() != str(payload["expected_public_key_hex"]).lower():
                return {"verdict": "FAIL", "reason": "derived_public_key_mismatch"}
            if payload.get("expected_signature_hex") and sig.hex() != str(payload["expected_signature_hex"]).lower():
                return {"verdict": "FAIL", "reason": "signature_mismatch"}
            ok = verify(pub, message, sig)
        else:
            pub = _hex_bytes("public_key_hex", 32)
            sig = _hex_bytes("signature_hex", 64)
            ok = verify(pub, message, sig)
    except ValueError as exc:
        return {"verdict": "FAIL", "reason": str(exc)}
    return {
        "verdict": "PASS" if ok else "FAIL",
        "reason": "verified" if ok else "signature_invalid",
        "message_sha256": hashlib.sha256(message).hexdigest(),
    }
