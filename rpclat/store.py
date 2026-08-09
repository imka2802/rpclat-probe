"""SQLite persistence for probe runs and their samples."""

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at TEXT NOT NULL,
    method TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    url TEXT NOT NULL,
    latency_ms REAL,
    block INTEGER,
    error TEXT
);
CREATE INDEX IF NOT EXISTS samples_by_label ON samples(label, run_id);
"""


def connect(path):
    """Open ``path``, creating parent directories and the schema."""
    target = Path(path)
    if str(target.parent) not in ("", "."):
        target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(target))
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA)
    return connection


def record_run(connection, reports, recorded_at, method="eth_blockNumber"):
    """Store one run plus every sample; returns the new run id."""
    rows = [
        (report.label, report.url, sample.latency_ms, sample.block, sample.error)
        for report in reports
        for sample in report.samples
    ]
    with connection:
        cursor = connection.execute(
            "INSERT INTO runs (recorded_at, method) VALUES (?, ?)",
            (recorded_at, method),
        )
        run_id = int(cursor.lastrowid)
        connection.executemany(
            "INSERT INTO samples (run_id, label, url, latency_ms, block, error)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [(run_id, *row) for row in rows],
        )
    return run_id


def latest_blocks(connection):
    """Highest block height recorded per endpoint label."""
    rows = connection.execute(
        "SELECT label, MAX(block) AS head FROM samples"
        " WHERE block IS NOT NULL GROUP BY label"
    ).fetchall()
    return {row["label"]: int(row["head"]) for row in rows}


def recent_errors(connection, limit=10):
    """Newest error strings first, as ``(label, error)`` pairs."""
    rows = connection.execute(
        "SELECT label, error FROM samples WHERE error IS NOT NULL"
        " ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [(row["label"], row["error"]) for row in rows]
