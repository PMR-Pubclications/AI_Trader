#!/usr/bin/env python3
import hashlib
import hmac
import json
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class HandshakeResult:
    allowed: bool
    principal: str
    role: str
    scope: str
    reason: str


def load_rbac(path: str = "config/trust_shell_rbac.json") -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_handshake_payload(
    principal: str,
    scope: str,
    secret_hex: str,
    timestamp_epoch: int | None = None,
    nonce: str | None = None,
) -> dict:
    ts = int(time.time()) if timestamp_epoch is None else timestamp_epoch
    nonce_val = nonce or uuid.uuid4().hex
    canonical = f"{principal}|Trust-Shell|{scope}|{ts}|{nonce_val}".encode("utf-8")
    sig = hmac.new(bytes.fromhex(secret_hex), canonical, hashlib.sha256).hexdigest()
    return {
        "principal": principal,
        "target": "Trust-Shell",
        "scope": scope,
        "timestamp_epoch": ts,
        "nonce": nonce_val,
        "alg": "HMAC-SHA256",
        "signature_hex": sig,
    }


def verify_trust_shell_handshake(
    payload: dict,
    secret_hex: str,
    seen_nonces: set[str],
    rbac_path: str = "config/trust_shell_rbac.json",
    now_epoch: int | None = None,
) -> HandshakeResult:
    rbac = load_rbac(rbac_path)
    principal = payload.get("principal", "")
    scope = payload.get("scope", "")
    target = payload.get("target", "")
    ts = payload.get("timestamp_epoch")
    nonce = payload.get("nonce", "")
    sig = payload.get("signature_hex", "")

    if target != "Trust-Shell":
        return HandshakeResult(False, principal, "NONE", scope, "invalid_target")

    role = rbac.get("principal_bindings", {}).get(principal)
    if role != "Trust-Admin":
        return HandshakeResult(False, principal, role or "NONE", scope, "role_not_trust_admin")

    role_cfg = rbac["roles"]["Trust-Admin"]
    if scope in role_cfg["denied_scopes"] or scope not in role_cfg["allowed_scopes"]:
        return HandshakeResult(False, principal, role, scope, "scope_denied")

    now = int(time.time()) if now_epoch is None else now_epoch
    if not isinstance(ts, int) or abs(now - ts) > int(role_cfg["max_skew_seconds"]):
        return HandshakeResult(False, principal, role, scope, "stale_or_future_timestamp")

    if not nonce or nonce in seen_nonces:
        return HandshakeResult(False, principal, role, scope, "nonce_replay")

    canonical = f"{principal}|Trust-Shell|{scope}|{ts}|{nonce}".encode("utf-8")
    expected = hmac.new(bytes.fromhex(secret_hex), canonical, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return HandshakeResult(False, principal, role, scope, "bad_signature")

    seen_nonces.add(nonce)
    return HandshakeResult(True, principal, role, scope, "ok")


if __name__ == "__main__":
    secret = os.environ["TRUST_SHELL_TRADER_HMAC_HEX"]
    msg = build_handshake_payload("annon-trader", "trade.propose", secret)
    seen: set[str] = set()
    print(verify_trust_shell_handshake(msg, secret, seen))
