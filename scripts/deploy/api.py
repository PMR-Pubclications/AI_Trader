from pathlib import Path
import yaml
from scripts.deploy.predict import TradeProposal, propose_trade


def load_config(path: str = "config/config.yaml") -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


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
