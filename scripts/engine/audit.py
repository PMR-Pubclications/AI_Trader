import sqlite3
import time
from pathlib import Path
from .models import MarketTick, OrderIntent, Signal


class AuditLogger:
    def __init__(self, db_path: str = "data/audit.db"):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path)
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                confidence REAL,
                expected_edge_bps REAL,
                model_version TEXT,
                bid REAL,
                ask REAL,
                tick_event_time REAL,
                approved INTEGER NOT NULL,
                reason TEXT NOT NULL,
                client_order_id TEXT,
                notional_usd REAL,
                status TEXT
            )
        """)
        self.conn.commit()

    def log(self, signal: Signal, tick: MarketTick, approved: bool, reason: str, intent: OrderIntent | None):
        self.conn.execute(
            """
            INSERT INTO decisions (
                ts, symbol, side, confidence, expected_edge_bps, model_version,
                bid, ask, tick_event_time, approved, reason, client_order_id, notional_usd, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                time.time(),
                signal.symbol,
                signal.side.value,
                signal.confidence,
                signal.expected_edge_bps,
                signal.model_version,
                tick.bid,
                tick.ask,
                tick.event_time,
                int(approved),
                reason,
                intent.client_order_id if intent else None,
                intent.notional_usd if intent else None,
                intent.status.value if intent else "REJECTED",
            ),
        )
        self.conn.commit()
