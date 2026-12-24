import sqlite3
import time
from pathlib import Path


class DailyPaxgSplitter:
    def __init__(
        self,
        paxg_cold_eth_address: str,
        db_path: str = "data/audit.db",
        min_sweep_usd: float = 250.0,
        max_gas_pct: float = 0.01,   # 1.0% max fee drag on the sweep
        max_gas_usd: float = 5.0,    # Hard dollar ceiling per sweep
        erc20_gas_units: int = 65000,
    ):
        self.paxg_cold_eth_address = paxg_cold_eth_address
        self.min_sweep_usd = min_sweep_usd
        self.max_gas_pct = max_gas_pct
        self.max_gas_usd = max_gas_usd
        self.erc20_gas_units = erc20_gas_units

        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS daily_paxg_sweeps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                eod_balance_usd REAL NOT NULL,
                paxg_target_usd REAL NOT NULL,
                stay_trading_usd REAL NOT NULL,
                spot_gold_usd REAL NOT NULL,
                est_paxg_qty REAL NOT NULL,
                est_gas_usd REAL NOT NULL,
                gas_pct REAL NOT NULL,
                destination_eth TEXT NOT NULL,
                status TEXT NOT NULL,
                reason TEXT
            )
        """)
        self.conn.commit()

    def estimate_gas_usd(self, gas_price_gwei: float, eth_price_usd: float) -> float:
        """Convert ERC-20 transfer gas units, gwei price, and ETH spot into USD."""
        if gas_price_gwei < 0 or eth_price_usd <= 0:
            raise ValueError("Gas price must be >= 0 and ETH price must be > 0")
        eth_cost = (self.erc20_gas_units * gas_price_gwei) / 1e9
        return round(eth_cost * eth_price_usd, 4)

    def queue_eod_split(
        self,
        eod_balance_usd: float,
        spot_gold_usd: float,
        gas_price_gwei: float,
        eth_price_usd: float,
    ) -> dict:
        if eod_balance_usd <= 0 or spot_gold_usd <= 0:
            raise ValueError("Balance and spot gold price must be positive")

        paxg_target_usd = round(eod_balance_usd * 0.50, 2)
        stay_trading_usd = round(eod_balance_usd - paxg_target_usd, 2)
        est_paxg_qty = round(paxg_target_usd / spot_gold_usd, 6)
        est_gas_usd = self.estimate_gas_usd(gas_price_gwei, eth_price_usd)
        gas_pct = round(est_gas_usd / paxg_target_usd, 6)

        if paxg_target_usd < self.min_sweep_usd:
            status = "SKIPPED_BELOW_MIN_USD"
            reason = (
                f"Target ${paxg_target_usd:.2f} is below "
                f"minimum floor ${self.min_sweep_usd:.2f}"
            )
        elif est_gas_usd > self.max_gas_usd:
            status = "SKIPPED_HIGH_GAS"
            reason = (
                f"Est. gas ${est_gas_usd:.2f} exceeds "
                f"hard cap ${self.max_gas_usd:.2f}"
            )
        elif gas_pct > self.max_gas_pct:
            status = "SKIPPED_HIGH_GAS"
            reason = (
                f"Est. gas {gas_pct * 100:.2f}% exceeds "
                f"max ratio {self.max_gas_pct * 100:.2f}%"
            )
        else:
            status = "PENDING_MANUAL_SWEEP"
            reason = "Passed min USD and ETH gas-fee gates"

        self.conn.execute(
            """
            INSERT INTO daily_paxg_sweeps (
                ts, eod_balance_usd, paxg_target_usd, stay_trading_usd,
                spot_gold_usd, est_paxg_qty, est_gas_usd, gas_pct,
                destination_eth, status, reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                time.time(),
                eod_balance_usd,
                paxg_target_usd,
                stay_trading_usd,
                spot_gold_usd,
                est_paxg_qty,
                est_gas_usd,
                gas_pct,
                self.paxg_cold_eth_address,
                status,
                reason,
            ),
        )
        self.conn.commit()

        return {
            "eod_balance_usd": eod_balance_usd,
            "paxg_target_usd": paxg_target_usd,
            "stay_trading_usd": stay_trading_usd,
            "est_paxg_qty": est_paxg_qty,
            "est_gas_usd": est_gas_usd,
            "gas_pct": round(gas_pct * 100, 3),
            "destination_eth": self.paxg_cold_eth_address,
            "status": status,
            "reason": reason,
        }
