from __future__ import annotations

import asyncio
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional
from urllib.parse import urlparse

DEFAULT_THRESHOLD_USD = 50.0
SATS_PER_BTC = 100_000_000
ALLOWED_API_HOSTS = frozenset({"mempool.space", "blockstream.info"})
BTC_ADDR_RE = re.compile(r"^(bc1|[13])[a-zA-HJ-NP-Z0-9]{25,62}$")


class BalanceBelowThresholdError(RuntimeError):
    """Raised when a run command is attempted below the minimum USD balance."""


class WalletConfigError(ValueError):
    """Raised when required wallet secrets or endpoints are invalid."""


@dataclass(frozen=True)
class WalletSnapshot:
    balance_btc: float
    btc_usd: float
    balance_usd: float
    checked_at: float

    @property
    def meets_threshold(self) -> bool:
        return self.balance_usd >= DEFAULT_THRESHOLD_USD


def load_btc_receive_secret(env_var: str = "BTC_RECEIVE") -> str:
    raw = os.environ.get(env_var, "").strip()
    if not raw:
        raise WalletConfigError(f"Missing required organization secret in env var: {env_var}")
    # Support either a plain address or a JSON secret payload {"address": "..."}.
    address = raw
    if raw.startswith("{"):
        try:
            payload = json.loads(raw)
            address = str(payload.get("address", "")).strip()
        except json.JSONDecodeError as exc:
            raise WalletConfigError("Invalid JSON in btc_receive secret.") from exc

    if not BTC_ADDR_RE.match(address):
        raise WalletConfigError("btc_receive secret does not contain a valid BTC address.")
    return address


def _fetch_json(url: str, timeout_sec: float = 10.0) -> dict | list:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_API_HOSTS:
        raise WalletConfigError(f"Blocked unallowlisted host: {parsed.hostname}")

    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "AI-Trader-Gate/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError("Wallet balance lookup failed (fail-closed).") from exc


def fetch_wallet_snapshot(
    address: str,
    threshold_usd: float = DEFAULT_THRESHOLD_USD,
    api_base: str = "https://mempool.space/api",
) -> WalletSnapshot:
    addr_data = _fetch_json(f"{api_base}/address/{address}")
    price_data = _fetch_json(f"{api_base}/v1/prices")

    chain_stats = addr_data.get("chain_stats", {})
    mempool_stats = addr_data.get("mempool_stats", {})
    funded = int(chain_stats.get("funded_txo_sum", 0)) + int(mempool_stats.get("funded_txo_sum", 0))
    spent = int(chain_stats.get("spent_txo_sum", 0)) + int(mempool_stats.get("spent_txo_sum", 0))
    balance_sats = max(0, funded - spent)
    balance_btc = balance_sats / SATS_PER_BTC

    btc_usd = float(price_data.get("USD", 0.0))
    if btc_usd <= 0:
        raise RuntimeError("Invalid BTC/USD price feed (fail-closed).")

    balance_usd = balance_btc * btc_usd
    return WalletSnapshot(
        balance_btc=balance_btc,
        btc_usd=btc_usd,
        balance_usd=balance_usd,
        checked_at=time.time(),
    )


def assert_can_run_trader(
    snapshot: WalletSnapshot,
    threshold_usd: float = DEFAULT_THRESHOLD_USD,
) -> None:
    if snapshot.balance_usd < threshold_usd:
        raise BalanceBelowThresholdError(
            f"REJECTED: Wallet balance (${snapshot.balance_usd:.2f} USD) is below "
            f"minimum threshold (${threshold_usd:.2f} USD)."
        )


class WalletBalanceListener:
    """Polls btc_receive balance and auto-starts AI_Trader once >= $50 USD."""

    def __init__(
        self,
        start_trader_cb: Callable[[WalletSnapshot], Awaitable[None]],
        threshold_usd: float = DEFAULT_THRESHOLD_USD,
        poll_interval_sec: float = 15.0,
        address: Optional[str] = None,
    ) -> None:
        self.address = address or load_btc_receive_secret()
        self.start_trader_cb = start_trader_cb
        self.threshold_usd = threshold_usd
        self.poll_interval_sec = poll_interval_sec
        self._stop_event = asyncio.Event()
        self._trader_task: Optional[asyncio.Task] = None

    def stop(self) -> None:
        self._stop_event.set()

    async def run_command(self) -> None:
        """Explicit run command: hard-rejects if current balance is under $50."""
        snapshot = await asyncio.to_thread(
            fetch_wallet_snapshot, self.address, self.threshold_usd
        )
        assert_can_run_trader(snapshot, self.threshold_usd)
        await self._trigger_once(snapshot)

    async def listen_forever(self) -> None:
        """Background listener: waits until balance >= $50, then auto-starts trading."""
        while not self._stop_event.is_set():
            try:
                snapshot = await asyncio.to_thread(
                    fetch_wallet_snapshot, self.address, self.threshold_usd
                )
                if snapshot.balance_usd >= self.threshold_usd:
                    await self._trigger_once(snapshot)
                else:
                    print(
                        f"[gate] Waiting for funding: ${snapshot.balance_usd:.2f} / "
                        f"${self.threshold_usd:.2f} USD"
                    )
            except Exception as exc:
                # Fail closed: never start trading on lookup/parse errors.
                print(f"[gate] Check failed (fail-closed): {type(exc).__name__}")

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_interval_sec)
            except asyncio.TimeoutError:
                continue

    async def _trigger_once(self, snapshot: WalletSnapshot) -> None:
        if self._trader_task is not None and not self._trader_task.done():
            return
        print(f"[gate] Threshold met (${snapshot.balance_usd:.2f} USD). Starting AI_Trader.")
        self._trader_task = asyncio.create_task(self.start_trader_cb(snapshot))
