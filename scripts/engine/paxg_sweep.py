import sqlite3
import time
from pathlib import Path


class DailyPaxgSplitter:
    def __init__(self, paxg_cold_eth_address: str, db_path: str = "data/audit.db"):
        self.paxg_cold_eth_address = paxg_cold_eth_address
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
                destination_eth TEXT NOT NULL,
                status TEXT NOT NULL
            )
        """)
        self.conn.commit()

    def queue_eod_split(self, eod_balance_usd: float, spot_gold_usd: float) -> dict:
        if eod_balance_usd <= 0 or spot_gold_usd <= 0:
            raise ValueError("Balance and spot gold price must be positive")

        paxg_target_usd = round(eod_balance_usd * 0.50, 2)
        stay_trading_usd = round(eod_balance_usd - paxg_target_usd, 2)
        est_paxg_qty = round(paxg_target_usd / spot_gold_usd, 6)

        self.conn.execute(
            """
            INSERT INTO daily_paxg_sweeps (
                ts, eod_balance_usd, paxg_target_usd, stay_trading_usd,
                spot_gold_usd, est_paxg_qty, destination_eth, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                time.time(),
                eod_balance_usd,
                paxg_target_usd,
                stay_trading_usd,
                spot_gold_usd,
                est_paxg_qty,
                self.paxg_cold_eth_address,
                "PENDING_MANUAL_SWEEP",
            ),
        )
        self.conn.commit()

        return {
            "eod_balance_usd": eod_balance_usd,
            "paxg_target_usd": paxg_target_usd,
            "stay_trading_usd": stay_trading_usd,
            "est_paxg_qty": est_paxg_qty,
            "destination_eth": self.paxg_cold_eth_address,
            "status": "PENDING_MANUAL_SWEEP",
        }
