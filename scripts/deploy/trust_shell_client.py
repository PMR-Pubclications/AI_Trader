#!/usr/bin/env python3
import hashlib
import hmac
import json
import os
from pathlib import Path
import urllib.request

from engineer_defense_bridge import make_bot_guard
from scripts.deploy.trust_shell_handshake import build_handshake_payload


def complete_handshake(url: str, scope: str, timeout_s: float = 5.0) -> dict:
    principal = "annon-trader"
    allowed_hosts = tuple(
        host.strip()
        for host in os.environ.get("TRUST_SHELL_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    )
    guard = make_bot_guard(
        "AI_Trader.trust_shell",
        (Path(__file__).resolve().parents[2],),
        allowed_hosts=allowed_hosts,
    )
    guard.validate_host(url)
    trader_secret = os.environ["TRUST_SHELL_TRADER_HMAC_HEX"]
    ack_secret = os.environ.get("TRUST_SHELL_ACK_HMAC_HEX", trader_secret)

    payload = build_handshake_payload(principal=principal, scope=scope, secret_hex=trader_secret)
    req = urllib.request.Request(
        url=url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    if not body.get("ok"):
        raise PermissionError(f"Trust-Shell rejected handshake: {body}")

    canonical = (
        f"ACK|{body['session_id']}|{body['principal']}|{body['role']}|"
        f"{body['scope']}|{body['nonce']}|{body['ack_epoch']}"
    ).encode("utf-8")
    expected_ack = hmac.new(bytes.fromhex(ack_secret), canonical, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_ack, body["ack_signature_hex"]):
        raise ValueError("Trust-Shell ACK signature mismatch")

    return body
