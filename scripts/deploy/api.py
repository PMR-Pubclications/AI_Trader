from pathlib import Path
import yaml
from scripts.deploy.predict import TradeProposal, propose_trade


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def load_config(path: str | Path = "config/config.yaml") -> dict:
    config_path = Path(path)
    if not config_path.is_absolute():
        config_path = REPOSITORY_ROOT / config_path
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError(f"Configuration must be a YAML object: {config_path}")
    return config


def resolve_risk_profile(cfg: dict, override_level: str | None = None) -> tuple[str, dict]:
    level = (override_level or cfg["annon_assistant"].get("risk_tolerance", "moderate")).lower()
    profiles = cfg.get("risk_profiles", {})
    if level not in profiles:
        raise ValueError(f"Unknown risk_tolerance '{level}'. Expected one of: {list(profiles)}")
    return level, profiles[level]


def annon_trade_check(
    symbol: str,
    signal_score: float,
    volatility: float,
    risk_tolerance: str | None = None,
    available_bank_cash: float | None = None,
    portfolio_value: float | None = None,
) -> dict:
    cfg = load_config()
    level, profile = resolve_risk_profile(cfg, risk_tolerance)

    proposal: TradeProposal = propose_trade(
        symbol=symbol,
        signal_score=signal_score,
        volatility=volatility,
        risk_tolerance=level,  # type: ignore[arg-type]
        max_position_pct=profile["max_position_pct"],
        min_signal_score=profile["min_signal_score"],
        volatility_penalty=profile["volatility_penalty"],
    )

    cash_ok = True
    if proposal.action == "BUY" and available_bank_cash is not None and portfolio_value and portfolio_value > 0:
        min_buffer = portfolio_value * profile["min_bank_cash_buffer_pct"]
        cash_ok = available_bank_cash >= min_buffer

    approved = (
        proposal.action != "HOLD"
        and cash_ok
        and proposal.size_fraction <= profile["max_position_pct"]
        and not cfg["annon_assistant"]["require_confirmation"]
    )

    return {
        "mode": cfg["annon_assistant"]["mode"],
        "risk_tolerance": level,
        "cash_buffer_ok": cash_ok,
        "approved_for_execution": approved,
        "requires_annon_confirmation": cfg["annon_assistant"]["require_confirmation"],
        "profile_limits": profile,
        "proposal": proposal.__dict__,
    }
from pathlib import Path
from scripts.deploy.mining_funding import (
    compute_mining_allocation,
    load_btc_wallet,
    write_allocation_receipt,
)
from scripts.deploy.trust_shell_client import complete_handshake


def fund_trader_from_mining(
    handshake_url: str,
    total_profit_btc: float,
    cfg: dict,
    receipt_path: str = "logs/results/reports/mining_funding_latest.json",
) -> dict:
    mf = cfg.get("mining_funding", {})
    if not mf.get("enabled", False):
        return {"funded": False, "reason": "mining_funding_disabled"}

    # Enforce Trust-Admin handshake before accepting mining capital into the trader
    ack = complete_handshake(
        url=handshake_url,
        scope=mf.get("required_trust_scope", "trade.propose"),
    )
    if ack.get("role") != "Trust-Admin":
        raise PermissionError("Handshake did not grant Trust-Admin")

    dry_run = bool(mf.get("dry_run", True))
    wallet = load_btc_wallet(
        tuple(mf.get("btc_secret_envs", ["BTC", "btc"])),
        required=not dry_run,
    )
    allocation = compute_mining_allocation(
        total_profit_btc=total_profit_btc,
        btc_wallet=wallet,
        reinvest_share=float(mf.get("reinvest_share", 0.50)),
        min_payout_btc=float(mf.get("min_payout_btc", 0.0005)),
        dry_run=dry_run,
    )
    out = write_allocation_receipt(allocation, Path(receipt_path))

    return {
        "funded": allocation.eligible_for_funding and not allocation.dry_run,
        "session_id": ack["session_id"],
        "receipt": str(out),
        "allocation": allocation.__dict__,
    }
