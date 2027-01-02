#!/usr/bin/env python3
import json
import math
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

BTC_ADDR_RE = re.compile(
    r"^(?:[13][a-km-zA-HJ-NP-Z1-9]{25,34}|bc1[ac-hj-np-z02-9]{11,71})$"
)


@dataclass(frozen=True)
class MiningAllocation:
    source_wallet_suffix: str | None
    total_profit_btc: float
    trader_allocation_btc: float
    reserve_allocation_btc: float
    eligible_for_funding: bool
    dry_run: bool
    recorded_utc: str


def load_btc_wallet(
    env_names: tuple[str, ...] = ("BTC", "btc"),
    *,
    required: bool = True,
) -> str | None:
    for name in env_names:
        val = os.environ.get(name, "").strip()
        if val:
            if not BTC_ADDR_RE.match(val):
                raise ValueError(f"Environment secret '{name}' is not a valid BTC address.")
            return val
    if required:
        raise ValueError(f"Missing BTC wallet secret in environment variables: {env_names}")
    return None


def compute_mining_allocation(
    total_profit_btc: float,
    btc_wallet: str | None,
    reinvest_share: float = 0.50,
    min_payout_btc: float = 0.0005,
    dry_run: bool = True,
) -> MiningAllocation:
    if not math.isfinite(total_profit_btc) or total_profit_btc < 0:
        raise ValueError("total_profit_btc must be a finite non-negative number")
    if not math.isfinite(reinvest_share) or not (0.0 <= reinvest_share <= 1.0):
        raise ValueError("reinvest_share must be between 0.0 and 1.0")
    if not math.isfinite(min_payout_btc) or min_payout_btc < 0:
        raise ValueError("min_payout_btc must be a finite non-negative number")
    if not dry_run and not btc_wallet:
        raise ValueError("A BTC wallet is required when dry_run is false")
    if btc_wallet is not None and not BTC_ADDR_RE.fullmatch(btc_wallet):
        raise ValueError("btc_wallet is not a valid Bitcoin address")

    trader_amt = round(total_profit_btc * reinvest_share, 8)
    reserve_amt = round(total_profit_btc - trader_amt, 8)
    eligible = trader_amt >= min_payout_btc

    return MiningAllocation(
        source_wallet_suffix=btc_wallet[-6:] if btc_wallet else None,
        total_profit_btc=round(total_profit_btc, 8),
        trader_allocation_btc=trader_amt,
        reserve_allocation_btc=reserve_amt,
        eligible_for_funding=eligible,
        dry_run=dry_run,
        recorded_utc=datetime.now(timezone.utc).isoformat(),
    )


def write_allocation_receipt(allocation: MiningAllocation, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = allocation.__dict__
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return out_path
