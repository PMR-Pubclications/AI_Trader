#!/usr/bin/env python3
import json
import math
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

EVM_ADDR_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")


@dataclass
class OpenPosition:
    position_id: str
    symbol: str
    side: Literal["LONG", "SHORT"]
    quantity: float
    entry_price: float
    mark_price: float
    peak_price: float

    @property
    def unrealized_pnl_usd(self) -> float:
        delta = (self.mark_price - self.entry_price) if self.side == "LONG" else (self.entry_price - self.mark_price)
        return delta * self.quantity


def load_paxg_wallet(env_var: str = "PAXG", *, required: bool = True) -> str | None:
    addr = os.environ.get(env_var, "").strip()
    if not addr and not required:
        return None
    if not EVM_ADDR_RE.match(addr):
        raise ValueError(f"Secret/env '{env_var}' is missing or not a valid 0x-prefixed EVM address.")
    return addr


def compute_trailing_stop_price(pos: OpenPosition, trail_pct: float) -> float:
    if pos.side == "LONG":
        return round(pos.peak_price * (1.0 - trail_pct), 8)
    trough = min(pos.peak_price, pos.mark_price)
    return round(trough * (1.0 + trail_pct), 8)


def run_eod_sweep(
    positions: list[OpenPosition],
    paxg_wallet: str | None,
    trail_pct: float = 0.03,
    min_sweep_usd: float = 25.0,
    dry_run: bool = True,
) -> dict:
    if not math.isfinite(trail_pct) or not 0.0 < trail_pct < 1.0:
        raise ValueError("trail_pct must be a finite value between 0 and 1")
    if not math.isfinite(min_sweep_usd) or min_sweep_usd < 0:
        raise ValueError("min_sweep_usd must be a finite non-negative number")
    if not dry_run and not paxg_wallet:
        raise ValueError("A PAXG destination wallet is required when dry_run is false")

    closed_winners: list[dict] = []
    trailing_stops: list[dict] = []
    realized_profit_usd = 0.0

    for pos in positions:
        pnl = pos.unrealized_pnl_usd
        if pnl > 0:
            realized_profit_usd += pnl
            closed_winners.append({
                "position_id": pos.position_id,
                "symbol": pos.symbol,
                "action": "CLOSE_MARKET",
                "unrealized_pnl_usd": round(pnl, 4),
                "dry_run": dry_run,
            })
        else:
            stop_price = compute_trailing_stop_price(pos, trail_pct)
            trailing_stops.append({
                "position_id": pos.position_id,
                "symbol": pos.symbol,
                "action": "SET_TRAILING_STOP",
                "trail_pct": trail_pct,
                "stop_price": stop_price,
                "unrealized_pnl_usd": round(pnl, 4),
                "dry_run": dry_run,
            })

    sweep_eligible = realized_profit_usd >= min_sweep_usd
    paxg_transfer = {
        "asset": "PAXG",
        "destination_wallet": paxg_wallet,
        "amount_usd_equivalent": round(realized_profit_usd, 4),
        "status": (
            "DRY_RUN"
            if dry_run
            else "QUEUED" if sweep_eligible else "BELOW_MIN_THRESHOLD"
        ),
        "dry_run": dry_run,
    }

    return {
        "executed_utc": datetime.now(timezone.utc).isoformat(),
        "closed_winners": closed_winners,
        "trailing_stops": trailing_stops,
        "paxg_transfer": paxg_transfer,
    }


def write_sweep_receipt(report: dict, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return out_path
