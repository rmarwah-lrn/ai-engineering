"""The UnderCover database: SQLite, seeded from data/."""

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

DATA = Path(__file__).parent.parent / "data"
DEFAULT_DB = Path(__file__).parent / "undercover.db"

SCHEMA = """
CREATE TABLE claims (
    claim_id TEXT PRIMARY KEY,
    position INTEGER NOT NULL,
    status TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE TABLE policies (policy_id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE customers (customer_id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE handlers (handler_id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE documents (name TEXT PRIMARY KEY, content TEXT NOT NULL);
CREATE TABLE decisions (
    claim_id TEXT PRIMARY KEY REFERENCES claims,
    decision TEXT NOT NULL,
    payout REAL NOT NULL,
    reasons TEXT NOT NULL,
    policy_section TEXT NOT NULL,
    signed_off_by TEXT REFERENCES handlers,
    paid_amount REAL
);
CREATE TABLE steps (
    step_id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id TEXT NOT NULL REFERENCES claims,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id TEXT NOT NULL REFERENCES claims,
    implementation TEXT NOT NULL,
    model TEXT NOT NULL,
    seconds REAL NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

# Added after the pilot. upgrade() adds them to a database made before then.
STEP_COLUMNS = {
    "kind": "TEXT NOT NULL DEFAULT 'note'",
    "seconds": "REAL NOT NULL DEFAULT 0",
    "input_tokens": "INTEGER NOT NULL DEFAULT 0",
    "output_tokens": "INTEGER NOT NULL DEFAULT 0",
    "cost": "REAL NOT NULL DEFAULT 0",
}


LATER_TABLES = """
CREATE TABLE IF NOT EXISTS comparisons (
    comparison_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch TEXT NOT NULL,
    claim_id TEXT NOT NULL REFERENCES claims (claim_id),
    implementation TEXT NOT NULL,
    model TEXT NOT NULL,
    decision TEXT NOT NULL,
    payout REAL NOT NULL,
    reasons TEXT NOT NULL,
    policy_section TEXT NOT NULL,
    seconds REAL NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost REAL NOT NULL,
    steps TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS queue_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    implementation TEXT NOT NULL,
    model TEXT NOT NULL,
    cap INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    summary TEXT NOT NULL DEFAULT '',
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost REAL NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS todos (
    run_id INTEGER NOT NULL REFERENCES queue_runs,
    position INTEGER NOT NULL,
    claim_id TEXT NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY (run_id, position)
);
"""


CLAIM_COLUMNS = {"attempts": "INTEGER NOT NULL DEFAULT 0"}


def add_columns(db: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    """Add the columns a table is missing."""
    existing = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
    for name, definition in columns.items():
        if name not in existing:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def upgrade(db: sqlite3.Connection) -> None:
    """Bring a database up to the current schema, keeping its data."""
    add_columns(db, "steps", STEP_COLUMNS)
    add_columns(db, "claims", CLAIM_COLUMNS)
    db.executescript(LATER_TABLES)
    db.execute(
        "INSERT OR IGNORE INTO documents VALUES ('claims_manual', ?)",
        ((DATA / "claims_manual.md").read_text(encoding="utf-8"),),
    )


def path() -> Path:
    """Return the database file, from UNDERCOVER_DB or the default."""
    return Path(os.getenv("UNDERCOVER_DB", DEFAULT_DB))


def load(name: str) -> Any:
    """Load one JSON file from data/."""
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def seed() -> None:
    """Rebuild the database from the files in data/, never data/evals/."""
    path().unlink(missing_ok=True)
    claims = load("claims.json")
    policies = load("policies.json")
    customers = load("customers.json")
    handlers = load("handlers.json")
    with connect() as db:
        db.executescript(SCHEMA)
        upgrade(db)
        db.executemany(
            "INSERT INTO claims (claim_id, position, status, data)"
            " VALUES (?, ?, 'waiting', ?)",
            [(c["claim_id"], i, json.dumps(c)) for i, c in enumerate(claims)],
        )
        db.executemany(
            "INSERT INTO policies VALUES (?, ?)",
            [(p["policy_id"], json.dumps(p)) for p in policies],
        )
        db.executemany(
            "INSERT INTO customers VALUES (?, ?)",
            [(c["customer_id"], json.dumps(c)) for c in customers],
        )
        db.executemany(
            "INSERT INTO handlers VALUES (?, ?)",
            [(h["handler_id"], json.dumps(h)) for h in handlers],
        )
        db.executemany(
            "INSERT INTO documents VALUES (?, ?)",
            [
                ("plans", (DATA / "plans.json").read_text(encoding="utf-8")),
                ("company", (DATA / "company.json").read_text(encoding="utf-8")),
                (
                    "policy_wording",
                    (DATA / "policy_wording.md").read_text(encoding="utf-8"),
                ),
            ],
        )


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open the database, commit on success and close it.

    FastAPI may open a request's connection in one thread and use it in another.
    """
    with closing(sqlite3.connect(path(), check_same_thread=False)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            yield db
