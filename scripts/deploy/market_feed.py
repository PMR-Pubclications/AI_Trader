#!/usr/bin/env python3
import json
import os
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from engineer_defense_bridge import make_bot_guard


def fetch_spot_ticker(symbol: str = "BTC-USD", timeout_s: float = 5.0) -> dict:
    if not symbol or any(char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-" for char in symbol):
        raise ValueError(f"Invalid spot symbol: {symbol}")
    url = f"https://api.exchange.coinbase.com/products/{symbol}/ticker"
    guard = make_bot_guard(
        "AI_Trader.market_feed",
        (Path(__file__).resolve().parents[2],),
        allowed_hosts=("api.exchange.coinbase.com",),
    )
    guard.validate_host(url)
    req = urllib.request.Request(url, headers={"User-Agent": "AnnonTraderBot/1.0"})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return {
        "symbol": symbol,
        "price": float(data["price"]),
        "volume_24h": float(data.get("volume", 0.0)),
        "bid": float(data.get("bid", data["price"])),
        "ask": float(data.get("ask", data["price"])),
        "fetched_utc": datetime.now(timezone.utc).isoformat(),
    }


def get_account_snapshot(symbol: str = "BTC-USD", bank_cash_usd: float | None = None) -> dict:
    ticker = fetch_spot_ticker(symbol=symbol)
    cash_usd = (
        float(os.environ.get("TRADER_CASH_USD", "0.0"))
        if bank_cash_usd is None
        else bank_cash_usd
    )
    btc_qty = float(os.environ.get("TRADER_BTC_QTY", "0.0"))
    equity_usd = round(cash_usd + (btc_qty * ticker["price"]), 2)
    return {
        "ticker": ticker,
        "cash_usd": cash_usd,
        "btc_qty": btc_qty,
        "equity_usd": equity_usd,
    }
