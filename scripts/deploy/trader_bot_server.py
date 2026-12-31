#!/usr/bin/env python3
import json
import os
import threading
import time
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from engineer_defense_bridge import make_bot_guard
from scripts.deploy.market_feed import get_account_snapshot
from scripts.deploy.predict import propose_trade

STATE_LOCK = threading.Lock()
HISTORY_FILE = Path("logs/results/reports/live_equity_history.jsonl")
AUDIT_FILE = Path("logs/results/reports/trader_bot_decisions.jsonl")

LATEST_STATE: dict = {
    "status": "BOOTING",
    "proposal": None,
    "snapshot": None,
    "history": [],
    "trust_shell": {"verified": False, "role": None, "session_id": None},
    "live_execution_enabled": os.environ.get("LIVE_TRADING_ENABLED", "false").lower() == "true",
}


def append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def verify_trust_admin_if_configured() -> dict:
    url = os.environ.get("TRUST_SHELL_HANDSHAKE_URL", "").strip()
    if not url:
        return {"verified": False, "role": None, "session_id": None, "reason": "no_handshake_url"}
    from scripts.deploy.trust_shell_client import complete_handshake

    ack = complete_handshake(url=url, scope="trade.propose")
    return {
        "verified": ack.get("role") == "Trust-Admin",
        "role": ack.get("role"),
        "session_id": ack.get("session_id"),
    }


def poll_loop(symbol: str = "BTC-USD", interval_s: int = 15) -> None:
    prices: list[float] = []
    while True:
        try:
            snap = get_account_snapshot(symbol=symbol)
            price = snap["ticker"]["price"]
            prices.append(price)
            prices = prices[-60:]

            # Simple short-horizon return & realized volatility estimate from live ticks
            if len(prices) >= 2:
                ret = (prices[-1] - prices[0]) / prices[0]
                mean_p = sum(prices) / len(prices)
                vol = max(0.001, (sum((p - mean_p) ** 2 for p in prices) / len(prices)) ** 0.5 / mean_p)
                signal = max(-1.0, min(1.0, ret * 25.0))
            else:
                signal, vol = 0.0, 0.01

            proposal = propose_trade(symbol=symbol, signal_score=signal, volatility=vol)
            ts = datetime.now(timezone.utc).isoformat()
            point = {"ts": ts, "equity_usd": snap["equity_usd"], "price": price}
            append_jsonl(HISTORY_FILE, point)

            trust_status = verify_trust_admin_if_configured()
            rationale = (
                f"Live {symbol} at ${price:,.2f} (signal {signal:+.2f}, vol {vol:.2%}). "
                f"Proposed {proposal.action} for {proposal.size_fraction:.2%} of allocation. "
                f"Do you want to make this trade?"
            )

            with STATE_LOCK:
                LATEST_STATE["status"] = "READY"
                LATEST_STATE["snapshot"] = snap
                LATEST_STATE["trust_shell"] = trust_status
                LATEST_STATE["history"] = (LATEST_STATE["history"] + [point])[-120:]
                LATEST_STATE["proposal"] = {
                    **proposal.__dict__,
                    "price": price,
                    "rationale": rationale,
                    "updated_utc": ts,
                }
        except Exception as exc:
            with STATE_LOCK:
                LATEST_STATE["status"] = "FEED_ERROR"
                LATEST_STATE["error"] = str(exc)
        time.sleep(interval_s)


def submit_exchange_order(proposal: dict) -> dict:
    # Wire your venue's signed order client here; refuse live dispatch unless explicitly enabled.
    if os.environ.get("LIVE_TRADING_ENABLED", "false").lower() != "true":
        return {"dispatched": False, "mode": "DRY_RUN_BLOCKED", "proposal": proposal}
    endpoint = os.environ.get("EXCHANGE_ORDER_WEBHOOK_URL", "").strip()
    if not endpoint:
        raise RuntimeError("LIVE_TRADING_ENABLED=true but EXCHANGE_ORDER_WEBHOOK_URL is not set.")
    allowed_hosts = tuple(
        host.strip()
        for host in os.environ.get("EXCHANGE_ORDER_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    )
    guard = make_bot_guard(
        "AI_Trader.exchange_order",
        (Path(__file__).resolve().parents[2],),
        allowed_hosts=allowed_hosts,
    )
    guard.validate_host(endpoint)
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(proposal).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        return {"dispatched": True, "venue_response": json.loads(resp.read().decode("utf-8"))}


class TraderBotHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/api/state":
            with STATE_LOCK:
                payload = json.dumps(LATEST_STATE).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if self.path in ("/", "/ui"):
            ui_path = Path("scripts/deploy/trader_bot_ui.html")
            if not ui_path.exists():
                self.send_response(404)
                self.end_headers()
                return
            html = ui_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        with STATE_LOCK:
            proposal = dict(LATEST_STATE.get("proposal") or {})
            trust_ok = bool(LATEST_STATE.get("trust_shell", {}).get("verified"))

        if self.path == "/api/approve":
            if not proposal:
                self._json(400, {"ok": False, "reason": "no_proposal"})
                return
            if os.environ.get("REQUIRE_TRUST_SHELL_FOR_LIVE", "true").lower() == "true" and not trust_ok:
                self._json(403, {"ok": False, "reason": "trust_admin_not_verified"})
                return
            receipt = submit_exchange_order(proposal)
            record = {"decision": "APPROVED", "utc": datetime.now(timezone.utc).isoformat(), "receipt": receipt}
            append_jsonl(AUDIT_FILE, record)
            self._json(200, {"ok": True, **record})
            return

        if self.path == "/api/reject":
            record = {
                "decision": "REJECTED",
                "reason": body.get("reason", "user_declined"),
                "utc": datetime.now(timezone.utc).isoformat(),
            }
            append_jsonl(AUDIT_FILE, record)
            self._json(200, {"ok": True, **record})
            return

        self._json(404, {"ok": False, "reason": "not_found"})

    def _json(self, code: int, data: dict) -> None:
        raw = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format: str, *args) -> None:
        return


def main() -> None:
    symbol = os.environ.get("TRADER_SYMBOL", "BTC-USD")
    interval = int(os.environ.get("POLL_INTERVAL_SECONDS", "15"))
    threading.Thread(target=poll_loop, args=(symbol, interval), daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", 8787), TraderBotHandler)
    print("Trader_Bot live bridge listening on http://127.0.0.1:8787")
    server.serve_forever()


if __name__ == "__main__":
    main()
