from dataclasses import dataclass
import numpy as np
import pandas as pd

@dataclass
class BacktestConfig:
    initial_equity: float = 10_000.0
    risk_per_trade: float = 0.01       # 1% equity risked to initial stop
    atr_period: int = 14
    fixed_stop_pct: float = 0.02       # 2.0% initial & fixed stop
    atr_mult: float = 2.5              # trailing stop = highest_high - atr_mult * ATR
    fee_rate: float = 0.001            # 0.10% per side
    slippage_bps: float = 5.0          # 0.05% adverse fill per side
    max_hold_bars: int = 200

def add_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False).mean()

def run_exit_backtest(
    df: pd.DataFrame,
    entries: pd.Series,
    mode: str,                         # "fixed" | "atr_trailing"
    cfg: BacktestConfig,
) -> tuple[pd.DataFrame, dict]:
    atr = add_atr(df, cfg.atr_period)
    slip = cfg.slippage_bps / 10_000

    cash = cfg.initial_equity
    in_pos = False
    entry_price = stop_price = highest_high = qty = 0.0
    entry_idx = 0

    trades: list[dict] = []
    equity_curve: list[float] = []

    for i in range(len(df)):
        row = df.iloc[i]
        close = float(row["close"])
        high = float(row["high"])
        low = float(row["low"])
        cur_atr = float(atr.iloc[i]) if not np.isnan(atr.iloc[i]) else np.nan

        if not in_pos:
            if bool(entries.iloc[i]) and not np.isnan(cur_atr) and cur_atr > 0:
                fill_entry = close * (1 + slip)
                if mode == "fixed":
                    initial_stop = fill_entry * (1 - cfg.fixed_stop_pct)
                elif mode == "atr_trailing":
                    initial_stop = fill_entry - cfg.atr_mult * cur_atr
                else:
                    raise ValueError(f"Unknown mode: {mode}")

                stop_dist = max(fill_entry - initial_stop, fill_entry * 1e-4)
                risk_budget = cash * cfg.risk_per_trade
                qty = risk_budget / stop_dist
                notional = qty * fill_entry
                entry_fee = notional * cfg.fee_rate

                if notional <= cash:
                    cash -= entry_fee
                    in_pos = True
                    entry_price = fill_entry
                    stop_price = initial_stop
                    highest_high = high
                    entry_idx = i
        else:
            # 1. Check worst-case intrabar stop BEFORE ratcheting
            exit_reason = None
            raw_exit = None

            if low <= stop_price:
                exit_reason = "stop"
                raw_exit = stop_price
            elif (i - entry_idx) >= cfg.max_hold_bars:
                exit_reason = "time_exit"
                raw_exit = close

            if raw_exit is not None:
                fill_exit = raw_exit * (1 - slip)
                exit_fee = (qty * fill_exit) * cfg.fee_rate
                pnl = (fill_exit - entry_price) * qty - exit_fee
                cash += pnl
                trades.append(
                    {
                        "mode": mode,
                        "reason": exit_reason,
                        "entry_dt": df["dt"].iloc[entry_idx],
                        "exit_dt": row["dt"],
                        "bars_held": i - entry_idx,
                        "pnl": pnl,
                        "r_multiple": pnl / max(cash * cfg.risk_per_trade, 1e-9),
                    }
                )
                in_pos = False
                qty = 0.0
            elif mode == "atr_trailing" and not np.isnan(cur_atr):
                highest_high = max(highest_high, high)
                stop_price = max(stop_price, highest_high - cfg.atr_mult * cur_atr)

        mtm = (close - entry_price) * qty if in_pos else 0.0
        equity_curve.append(cash + mtm)

    eq = pd.Series(equity_curve, index=df["dt"], name=mode)
    tdf = pd.DataFrame(trades)
    peak = eq.cummax()
    max_dd = float(((peak - eq) / peak).max())
    gross_win = tdf.loc[tdf["pnl"] > 0, "pnl"].sum() if not tdf.empty else 0.0
    gross_loss = abs(tdf.loc[tdf["pnl"] < 0, "pnl"].sum()) if not tdf.empty else 0.0

    summary = {
        "mode": mode,
        "trades": len(tdf),
        "ending_equity": float(eq.iloc[-1]),
        "total_return_pct": (float(eq.iloc[-1]) / cfg.initial_equity - 1) * 100,
        "max_drawdown_pct": max_dd * 100,
        "profit_factor": gross_win / gross_loss if gross_loss > 0 else np.inf,
        "avg_bars_held": float(tdf["bars_held"].mean()) if not tdf.empty else 0.0,
    }
    return tdf, summary
