#!/usr/bin/env python3
"""Export AI_Trader audit tables from data/audit.db into CSV files."""

import argparse
import csv
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

TABLES = ("daily_paxg_sweeps", "gas_partitions", "bill_pay_queue")


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return [row[1] for row in rows]


def _format_utc(ts_val: object) -> str:
    if ts_val is None or ts_val == "":
        return ""
    try:
        return datetime.fromtimestamp(float(ts_val), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return ""


def export_table_csv(
    conn: sqlite3.Connection,
    table: str,
    out_dir: Path,
    stamp: str,
    confirmed_only: bool = False,
) -> Path | None:
    if not _table_exists(conn, table):
        return None

    cols = _table_columns(conn, table)
    if not cols:
        return None

    sql = f"SELECT * FROM {table}"
    params: tuple[object, ...] = ()
    if confirmed_only and table == "daily_paxg_sweeps" and "status" in cols:
        sql += " WHERE status = ?"
        params = ("CONFIRMED",)
    if "id" in cols:
        sql += " ORDER BY id ASC"

    rows = conn.execute(sql, params).fetchall()

    out_cols = list(cols)
    if "ts" in cols:
        out_cols.append("ts_utc")
    if "confirmed_at" in cols:
        out_cols.append("confirmed_at_utc")
    if table == "daily_paxg_sweeps" and "paxg_target_usd" in cols:
        out_cols.append("cost_basis_usd")

    out_path = out_dir / f"{table}_{stamp}.csv"
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=out_cols)
        writer.writeheader()

        for raw_row in rows:
            record = dict(zip(cols, raw_row))
            if "ts" in cols:
                record["ts_utc"] = _format_utc(record.get("ts"))
            if "confirmed_at" in cols:
                record["confirmed_at_utc"] = _format_utc(record.get("confirmed_at"))

            if table == "daily_paxg_sweeps" and "paxg_target_usd" in cols:
                target = float(record.get("paxg_target_usd") or 0.0)
                actual_gas = record.get("actual_gas_usd")
                est_gas = record.get("est_gas_usd")
                gas_used = (
                    float(actual_gas)
                    if actual_gas is not None
                    else float(est_gas or 0.0)
                )
                record["cost_basis_usd"] = round(target + gas_used, 4)

            writer.writerow(record)

    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export AI_Trader audit tables to CSV."
    )
    parser.add_argument(
        "--db",
        default="data/audit.db",
        help="Path to SQLite audit database (default: data/audit.db)",
    )
    parser.add_argument(
        "--out-dir",
        default="exports",
        help="Directory for generated CSV files (default: exports)",
    )
    parser.add_argument(
        "--confirmed-only",
        action="store_true",
        help="Filter daily_paxg_sweeps to CONFIRMED rows only",
    )
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        raise FileNotFoundError(f"Audit database not found: {db_path}")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        written: list[Path] = []
        for table in TABLES:
            path = export_table_csv(
                conn=conn,
                table=table,
                out_dir=out_dir,
                stamp=stamp,
                confirmed_only=args.confirmed_only,
            )
            if path is not None:
                written.append(path)
    finally:
        conn.close()

    for path in written:
        print(f"Wrote {path}")


if __name__ == "__main__":
    main()
