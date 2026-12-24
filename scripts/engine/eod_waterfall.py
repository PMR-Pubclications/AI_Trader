import re
import sqlite3
import time

_TXID_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")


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
        gas_variance_alert_pct: float = 0.25,  # +25% over estimate
        gas_variance_alert_usd: float = 2.0,   # +$2.00 over estimate
    ):
        # ... keep existing attribute assignments ...
        self.gas_variance_alert_pct = gas_variance_alert_pct
        self.gas_variance_alert_usd = gas_variance_alert_usd

    def _ensure_sweep_columns(self) -> None:
        existing = {
            row[1]
            for row in self.conn.execute("PRAGMA table_info(daily_paxg_sweeps)").fetchall()
        }
        migrations = {
            "txid": "TEXT",
            "actual_gas_eth": "REAL",
            "actual_gas_usd": "REAL",
            "gas_variance_usd": "REAL",
            "gas_alert_level": "TEXT",
            "gas_alert_reason": "TEXT",
            "confirmed_at": "REAL",
        }
        with self.conn:
            for col, col_type in migrations.items():
                if col not in existing:
                    self.conn.execute(
                        f"ALTER TABLE daily_paxg_sweeps ADD COLUMN {col} {col_type}"
                    )

    def _latest_gas_reserve_usd(self) -> float:
        row = self.conn.execute(
            "SELECT gas_reserved_usd FROM gas_partitions ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return float(row[0]) if row and row[0] is not None else 0.0

    def confirm_sweep(
        self,
        sweep_id: int,
        txid: str,
        actual_gas_eth: float,
        eth_price_usd: float,
        allow_overwrite: bool = False,
    ) -> dict:
        """Record TXID, actual gas fee, and gas-variance alert status in data/audit.db."""
        normalized_txid = txid.strip()
        if not _TXID_RE.match(normalized_txid):
            raise ValueError("Invalid Ethereum TXID; expected 0x followed by 64 hex chars")
        if actual_gas_eth < 0:
            raise ValueError("actual_gas_eth must be >= 0")
        if eth_price_usd <= 0:
            raise ValueError("eth_price_usd must be > 0")

        self._ensure_sweep_columns()

        row = self.conn.execute(
            """
            SELECT id, status, est_gas_usd, paxg_target_usd, destination_eth
            FROM daily_paxg_sweeps
            WHERE id = ?
            """,
            (sweep_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"No daily_paxg_sweeps record found for id={sweep_id}")

        _, current_status, est_gas_usd, paxg_target_usd, destination_eth = row
        if current_status == "CONFIRMED" and not allow_overwrite:
            raise ValueError(
                f"Sweep id={sweep_id} is already CONFIRMED; pass allow_overwrite=True to amend"
            )

        est_gas = float(est_gas_usd)
        actual_gas_usd = round(actual_gas_eth * eth_price_usd, 4)
        gas_variance_usd = round(actual_gas_usd - est_gas, 4)
        variance_ratio = (gas_variance_usd / est_gas) if est_gas > 0 else 0.0

        alerts = []
        if gas_variance_usd > self.gas_variance_alert_usd:
            alerts.append(
                f"variance ${gas_variance_usd:.2f} > cap ${self.gas_variance_alert_usd:.2f}"
            )
        if est_gas > 0 and variance_ratio > self.gas_variance_alert_pct:
            alerts.append(
                f"variance {variance_ratio * 100:.1f}% > {self.gas_variance_alert_pct * 100:.1f}% of est"
            )

        gas_alert_level = "WARN" if alerts else "OK"
        gas_alert_reason = "; ".join(alerts) if alerts else "Within estimated gas tolerance"
        confirmed_at = time.time()

        latest_reserve_usd = self._latest_gas_reserve_usd()
        reserve_impact_pct = (
            round((max(0.0, gas_variance_usd) / latest_reserve_usd) * 100, 2)
            if latest_reserve_usd > 0
            else 0.0
        )

        with self.conn:
            self.conn.execute(
                """
                UPDATE daily_paxg_sweeps
                SET txid = ?,
                    actual_gas_eth = ?,
                    actual_gas_usd = ?,
                    gas_variance_usd = ?,
                    gas_alert_level = ?,
                    gas_alert_reason = ?,
                    confirmed_at = ?,
                    status = 'CONFIRMED'
                WHERE id = ?
                """,
                (
                    normalized_txid,
                    actual_gas_eth,
                    actual_gas_usd,
                    gas_variance_usd,
                    gas_alert_level,
                    gas_alert_reason,
                    confirmed_at,
                    sweep_id,
                ),
            )

        return {
            "sweep_id": sweep_id,
            "status": "CONFIRMED",
            "txid": normalized_txid,
            "destination_eth": destination_eth,
            "paxg_target_usd": paxg_target_usd,
            "est_gas_usd": est_gas,
            "actual_gas_eth": actual_gas_eth,
            "actual_gas_usd": actual_gas_usd,
            "gas_variance_usd": gas_variance_usd,
            "gas_alert_level": gas_alert_level,
            "gas_alert_reason": gas_alert_reason,
            "latest_gas_reserve_usd": latest_reserve_usd,
            "reserve_impact_pct": reserve_impact_pct,
            "confirmed_at": confirmed_at,
        }
