import re
import sqlite3
import time

_TXID_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")


class EodWaterfallPlanner:
    # ... existing __init__, _init_tables, estimate_gas_usd, run_eod_waterfall ...

    def _ensure_sweep_columns(self) -> None:
        existing = {
            row[1]
            for row in self.conn.execute("PRAGMA table_info(daily_paxg_sweeps)").fetchall()
        }
        migrations = {
            "txid": "TEXT",
            "actual_gas_eth": "REAL",
            "actual_gas_usd": "REAL",
            "confirmed_at": "REAL",
        }
        with self.conn:
            for col, col_type in migrations.items():
                if col not in existing:
                    self.conn.execute(
                        f"ALTER TABLE daily_paxg_sweeps ADD COLUMN {col} {col_type}"
                    )

    def confirm_sweep(
        self,
        sweep_id: int,
        txid: str,
        actual_gas_eth: float,
        eth_price_usd: float,
        allow_overwrite: bool = False,
    ) -> dict:
        """Record an on-chain PAXG sweep TXID and actual gas fee in data/audit.db."""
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

        actual_gas_usd = round(actual_gas_eth * eth_price_usd, 4)
        gas_variance_usd = round(actual_gas_usd - float(est_gas_usd), 4)
        confirmed_at = time.time()

        with self.conn:
            self.conn.execute(
                """
                UPDATE daily_paxg_sweeps
                SET txid = ?,
                    actual_gas_eth = ?,
                    actual_gas_usd = ?,
                    confirmed_at = ?,
                    status = 'CONFIRMED'
                WHERE id = ?
                """,
                (
                    normalized_txid,
                    actual_gas_eth,
                    actual_gas_usd,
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
            "est_gas_usd": est_gas_usd,
            "actual_gas_eth": actual_gas_eth,
            "actual_gas_usd": actual_gas_usd,
            "gas_variance_usd": gas_variance_usd,
            "confirmed_at": confirmed_at,
        }
