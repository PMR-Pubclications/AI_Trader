from pathlib import Path
import yaml
from scripts.deploy.predict import TradeProposal, propose_trade


def load_config(path: str = "config/config.yaml") -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def annon_trade_check(symbol: str, signal_score: float, volatility: float) -> dict:
    cfg = load_config()
    limits = cfg["risk_limits"]
    proposal: TradeProposal = propose_trade(
        symbol=symbol,
        signal_score=signal_score,
        volatility=volatility,
        max_position_pct=limits["max_position_pct"],
    )
    approved = (
        proposal.action != "HOLD"
        and proposal.size_fraction <= limits["max_position_pct"]
        and not cfg["annon_assistant"]["require_confirmation"]
    )
    return {
        "mode": cfg["annon_assistant"]["mode"],
        "approved_for_execution": approved,
        "requires_annon_confirmation": cfg["annon_assistant"]["require_confirmation"],
        "proposal": proposal.__dict__,
    }
