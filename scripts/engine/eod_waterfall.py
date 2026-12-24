import sqlite3
import time
from pathlib import Path


class EodWaterfallPlanner:
    def __init__(
        self,
        paxg_cold_eth_address: str,
        db_path: str = "data/audit.db",
        gas_reserve_pct: float = 0.15,
        gas_reserve_cap_usd: float = 150.0,
        bills_pct_of_post_gas: float = 0.40,
        tax_pct_of_post_gas: float = 0.25,
        min_sweep_usd: float = 250.0,
        max_gas_pct: float = 0.01,
        max_gas_usd: float = 5.0,
        erc20_gas_units: int = 65000,
    ):
        self.paxg_cold_eth_address = paxg_cold_eth_address
        self.gas_reserve_pct = gas_reserve_pct
        self.gas_reserve_cap_usd = gas_reserve_cap_usd
        self.bills_pct_of_post_gas = bills_pct_of_post_gas
        self.tax_pct_of_post_gas = tax_pct_of_post_gas
        self.min_sweep_usd = min_sweep_usd
        self.max_gas_pct = max_gas_pct
        self.max_gas_usd = max_gas_usd
        self.erc20_gas_units = erc20_gas_units

        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self._init_tables()

    def _init_tables(self) -> None:
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS gas_partitions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                eod_balance_usd REAL NOT NULL,
                gas_reserved_usd REAL NOT NULL
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS bill_pay_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                bills_usd REAL NOT NULL,
                taxes_usd REAL NOT NULL,
                status TEXT NOT NULL
            )
        """)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS daily_paxg_sweeps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                eod_balance_usd REAL NOT NULL,
                net_distributable_usd REAL NOT NULL,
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
        if gas_price_gwei < 0 or eth_price_usd <= 0:
            raise ValueError("Gas price must be >= 0 and ETH price must be > 0")
        eth_cost = (self.erc20_gas_units * gas_price_gwei) / 1e9
        return round(eth_cost * eth_price_usd, 4)

    def run_eod_waterfall(
        self,
        eod_balance_usd: float,
        spot_gold_usd: float,
        gas_price_gwei: float,
        eth_price_usd: float,
    ) -> dict:
        if eod_balance_usd <= 0 or spot_gold_usd <= 0:
            raise ValueError("Balance and spot gold price must be positive")

        ts = time.time()

        # 1. Capped 15% gas reserve
        gas_reserved_usd = round(
            min(eod_balance_usd * self.gas_reserve_pct, self.gas_reserve_cap_usd), 2
        )
        post_gas_usd = round(max(0.0, eod_balance_usd - gas_reserved_usd), 2)

        # 2. BillPayPlanner priority reserves (bills + taxes)
        bills_usd = round(post_gas_usd * self.bills_pct_of_post_gas, 2)
        taxes_usd = round(post_gas_usd * self.tax_pct_of_post_gas, 2)
        net_distributable_usd = round(
            max(0.0, post_gas_usd - bills_usd - taxes_usd), 2
        )

        # 3. 50/50 split on remaining balance
        paxg_target_usd = round(net_distributable_usd * 0.50, 2)
        stay_trading_usd = round(net_distributable_usd - paxg_target_usd, 2)
        est_paxg_qty = round(paxg_target_usd / spot_gold_usd, 6)
        est_gas_usd = self.estimate_gas_usd(gas_price_gwei, eth_price_usd)
        gas_pct = round(est_gas_usd / paxg_target_usd, 6) if paxg_target_usd > 0 else 1.0

        # 4. Pre-sweep gates
        if paxg_target_usd < self.min_sweep_usd:
            status = "SKIPPED_BELOW_MIN_USD"
            reason = (
                f"PAXG target ${paxg_target_usd:.2f} below "
                f"floor ${self.min_sweep_usd:.2f}"
            )
        elif est_gas_usd > self.max_gas_usd:
            status = "SKIPPED_HIGH_GAS"
            reason = (
                f"Est. gas ${est_gas_usd:.2f} exceeds "
                f"cap ${self.max_gas_usd:.2f}"
            )
        elif gas_pct > self.max_gas_pct:
            status = "SKIPPED_HIGH_GAS"
            reason = (
                f"Est. gas {gas_pct * 100:.2f}% exceeds "
                f"max ratio {self.max_gas_pct * 100:.2f}%"
            )
        else:
            status = "PENDING_MANUAL_SWEEP"
            reason = "Passed priority reserves, min USD, and ETH gas-fee gates"

        with self.conn:
            self.conn.execute(
                "INSERT INTO gas_partitions (ts, eod_balance_usd, gas_reserved_usd) VALUES (?, ?, ?)",
                (ts, eod_balance_usd, gas_reserved_usd),
            )
            self.conn.execute(
                "INSERT INTO bill_pay_queue (ts, bills_usd, taxes_usd, status) VALUES (?, ?, ?, ?)",
                (ts, bills_usd, taxes_usd, "QUEUED_MANUAL"),
            )
            self.conn.execute(
                """
                INSERT INTO daily_paxg_sweeps (
                    ts, eod_balance_usd, net_distributable_usd,
                    paxg_target_usd, stay_trading_usd, spot_gold_usd,
                    est_paxg_qty, est_gas_usd, gas_pct,
                    destination_eth, status, reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    eod_balance_usd,
                    net_distributable_usd,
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

        return {
            "eod_balance_usd": eod_balance_usd,
            "gas_reserved_usd": gas_reserved_usd,
            "bills_usd": bills_usd,
            "taxes_usd": taxes_usd,
            "net_distributable_usd": net_distributable_usd,
            "paxg_target_usd": paxg_target_usd,
            "stay_trading_usd": stay_trading_usd,
            "est_paxg_qty": est_paxg_qty,
            "est_gas_usd": est_gas_usd,
            "gas_pct": round(gas_pct * 100, 3),
            "status": status,
            "reason": reason,
        }
