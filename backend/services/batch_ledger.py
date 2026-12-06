"""SQLite batch movement and pair snapshot helpers for transfer dispatch."""

from __future__ import annotations

import sqlite3

from backend.schemas import UserPreferences
from backend.services.fefo_coldchain import compute_stockout_and_expiry


def move_batch_stock(
    conn: sqlite3.Connection,
    src_batch: sqlite3.Row,
    src_name: str,
    tgt_fac_id: int,
    med_id: int,
    qty: float,
    now: str,
) -> None:
    """Deduct from source batch and merge/insert matching FEFO batch at destination."""
    conn.execute(
        "UPDATE batches SET quantity = ? WHERE id = ?",
        (round(float(src_batch["quantity"]) - qty, 4), int(src_batch["id"])),
    )
    existing = conn.execute(
        "SELECT id, quantity FROM batches WHERE facility_id = ? AND medicine_id = ? AND batch_code = ? AND expiry_date = ?",
        (tgt_fac_id, med_id, src_batch["batch_code"], src_batch["expiry_date"]),
    ).fetchone()
    if existing:
        conn.execute(
            "UPDATE batches SET quantity = ? WHERE id = ?",
            (round(float(existing["quantity"]) + qty, 4), int(existing["id"])),
        )
        return
    conn.execute(
        "INSERT INTO batches (batch_code, facility_id, medicine_id, quantity, expiry_date, received_at, source_info) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            src_batch["batch_code"],
            tgt_fac_id,
            med_id,
            qty,
            src_batch["expiry_date"],
            now,
            f"Redistributed from {src_name}",
        ),
    )


def pair_snapshot(
    conn: sqlite3.Connection,
    src_id: int,
    tgt_id: int,
    med_id: int,
    prefs: UserPreferences,
) -> tuple[float, float]:
    """Capture source at-risk expiry units and target days-to-stockout snapshot."""
    so, ex = compute_stockout_and_expiry(conn, prefs=prefs)
    risk = sum(
        b["at_risk_expiry_units"]
        for b in ex
        if b["facility_id"] == src_id and b["medicine_id"] == med_id
    )
    tgt = next((s for s in so if s["facility_id"] == tgt_id and s["medicine_id"] == med_id), None)
    return risk, (tgt["days_to_stockout"] or 0.0) if tgt else 0.0


def execute_stock_move_with_metrics(
    conn: sqlite3.Connection,
    src_batch: sqlite3.Row,
    src_name: str,
    src_id: int,
    tgt_id: int,
    med_id: int,
    qty: float,
    prefs: UserPreferences,
    now: str,
) -> tuple[float, float, float, float]:
    """Capture before/after snapshots around FEFO batch movement."""
    b_risk, b_days = pair_snapshot(conn, src_id, tgt_id, med_id, prefs)
    move_batch_stock(conn, src_batch, src_name, tgt_id, med_id, qty, now)
    a_risk, a_days = pair_snapshot(conn, src_id, tgt_id, med_id, prefs)
    return b_days, a_days, round(a_days - b_days, 2), round(max(0.0, b_risk - a_risk), 2)
