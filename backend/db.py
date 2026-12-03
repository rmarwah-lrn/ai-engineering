"""The UnderCover database, seeded from data/: Postgres on Supabase when DATABASE_URL
is in the environment, SQLite otherwise. SQLAlchemy Core runs the same queries on both.
"""

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy import (
    Column,
    Connection,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    Table,
    Text,
    create_engine,
    event,
    func,
    inspect,
    text,
)
from sqlalchemy.pool import NullPool

DATA = Path(__file__).parent.parent / "data"
DEFAULT_DB = Path(__file__).parent / "undercover.db"
SCHEMA_NAME = "undercover"
# The free plan allows 15 connections through the session pooler, across every
# process: the backend, the agent and the agent's service.
POOL_SIZE = 2
MAX_OVERFLOW = 2
# Requests wait for a free connection while a dispatch is busy, rather than fail.
WAIT_SECONDS = 300

metadata = MetaData()


def now_column(name: str, nullable: bool = False) -> Column[Any]:
    """A time column, set by the database when nullable is False."""
    default = None if nullable else func.current_timestamp()
    return Column(name, DateTime, nullable=nullable, server_default=default)


def zero(name: str, kind: Any) -> Column[Any]:
    """A number column that starts at zero."""
    return Column(name, kind, nullable=False, server_default=text("0"))


Table(
    "claims",
    metadata,
    Column("claim_id", Text, primary_key=True),
    Column("position", Integer, nullable=False),
    Column("status", Text, nullable=False),
    Column("data", Text, nullable=False),
    zero("attempts", Integer),
    # An evaluation's copy of a claim: never in the queue or a dispatch.
    Column("evaluation_id", Integer),
    Column("copy_of", Text),
)
# The held-out claims, out of the queue: evaluations work copies of them.
Table(
    "held_out_claims",
    metadata,
    Column("claim_id", Text, primary_key=True),
    Column("position", Integer, nullable=False),
    Column("data", Text, nullable=False),
)
# The handlers' decisions on both labelled sets. Only the scoring of an
# evaluation reads them, after the claim agents have finished: no claim
# operation does, and the agent never asks.
Table(
    "answer_key",
    metadata,
    Column("evaluation_set", Text, primary_key=True),
    Column("claim_id", Text, primary_key=True),
    Column("decision", Text, nullable=False),
    Column("payout", Float, nullable=False),
    zero("tiny", Integer),
)
Table(
    "policies",
    metadata,
    Column("policy_id", Text, primary_key=True),
    Column("data", Text, nullable=False),
)
Table(
    "customers",
    metadata,
    Column("customer_id", Text, primary_key=True),
    Column("data", Text, nullable=False),
)
Table(
    "handlers",
    metadata,
    Column("handler_id", Text, primary_key=True),
    Column("data", Text, nullable=False),
)
Table(
    "documents",
    metadata,
    Column("name", Text, primary_key=True),
    Column("content", Text, nullable=False),
)
Table(
    "decisions",
    metadata,
    Column("claim_id", Text, ForeignKey("claims.claim_id"), primary_key=True),
    Column("decision", Text, nullable=False),
    Column("payout", Float, nullable=False),
    Column("reasons", Text, nullable=False),
    Column("policy_section", Text, nullable=False),
    Column("signed_off_by", Text, ForeignKey("handlers.handler_id")),
    now_column("signed_off_at", nullable=True),
    Column("paid_amount", Float),
    now_column("paid_at", nullable=True),
)
Table(
    "steps",
    metadata,
    Column("step_id", Integer, primary_key=True),
    Column("claim_id", Text, ForeignKey("claims.claim_id"), nullable=False),
    Column("kind", Text, nullable=False, server_default="note"),
    Column("text", Text, nullable=False),
    zero("seconds", Float),
    zero("input_tokens", Integer),
    zero("output_tokens", Integer),
    zero("cost", Float),
    now_column("created_at"),
    Column("dispatch_id", Integer),
)
Table(
    "runs",
    metadata,
    Column("run_id", Integer, primary_key=True),
    Column("claim_id", Text, ForeignKey("claims.claim_id"), nullable=False),
    Column("implementation", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("seconds", Float, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost", Float, nullable=False),
    now_column("created_at"),
    Column("dispatch_id", Integer),
    Column("reasoning_effort", Text, nullable=False, server_default="none"),
)
Table(
    "dispatches",
    metadata,
    Column("dispatch_id", Integer, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("n", Integer, nullable=False),
    Column("model", Text, nullable=False),
    Column("reasoning_effort", Text, nullable=False),
    Column("evaluation_set", Text),
    zero("tiny", Integer),
    Column("status", Text, nullable=False, server_default="running"),
    now_column("started_at"),
    now_column("finished_at", nullable=True),
)
Table(
    "dispatch_claims",
    metadata,
    Column(
        "dispatch_id",
        Integer,
        ForeignKey("dispatches.dispatch_id"),
        primary_key=True,
    ),
    Column("position", Integer, primary_key=True),
    Column("claim_id", Text, nullable=False),
)
Table(
    "comparisons",
    metadata,
    Column("comparison_id", Integer, primary_key=True),
    Column("batch", Text, nullable=False),
    Column("claim_id", Text, ForeignKey("claims.claim_id"), nullable=False),
    Column("implementation", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("decision", Text, nullable=False),
    Column("payout", Float, nullable=False),
    Column("reasons", Text, nullable=False),
    Column("policy_section", Text, nullable=False),
    Column("seconds", Float, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost", Float, nullable=False),
    Column("steps", Text, nullable=False),
    now_column("created_at"),
)

# The pilot's schema, the oldest a database can be. upgrade() brings it up to date.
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

# Columns added since the pilot, which upgrade() adds to an older database.
LATER_COLUMNS = {
    "steps": {
        "kind": "TEXT NOT NULL DEFAULT 'note'",
        "seconds": "FLOAT NOT NULL DEFAULT 0",
        "input_tokens": "INTEGER NOT NULL DEFAULT 0",
        "output_tokens": "INTEGER NOT NULL DEFAULT 0",
        "cost": "FLOAT NOT NULL DEFAULT 0",
        "dispatch_id": "INTEGER",
    },
    "runs": {
        "dispatch_id": "INTEGER",
        "reasoning_effort": "TEXT NOT NULL DEFAULT 'none'",
    },
    "claims": {
        "attempts": "INTEGER NOT NULL DEFAULT 0",
        "evaluation_id": "INTEGER",
        "copy_of": "TEXT",
    },
    "decisions": {"signed_off_at": "TIMESTAMP", "paid_at": "TIMESTAMP"},
}


def path() -> Path:
    """Return the SQLite file, from UNDERCOVER_DB or the default."""
    return Path(os.getenv("UNDERCOVER_DB", DEFAULT_DB))


def url() -> str:
    """Return the database to use: DATABASE_URL, or the SQLite file."""
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        return f"sqlite:///{path()}"
    return database_url.replace("postgresql://", "postgresql+psycopg://", 1)


@cache
def engine_for(database_url: str) -> Engine:
    """Make the engine for one database, once."""
    if database_url.startswith("sqlite"):
        # A connection for each request, as SQLite needs no pool.
        engine = create_engine(
            database_url,
            poolclass=NullPool,
            connect_args={"check_same_thread": False},
        )
        event.listen(engine, "connect", foreign_keys_on)
        return engine
    return create_engine(
        database_url,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
        pool_timeout=WAIT_SECONDS,
        pool_pre_ping=True,
        connect_args={"options": f"-c search_path={SCHEMA_NAME}"},
    )


def foreign_keys_on(dbapi_connection: Any, _: Any) -> None:
    """SQLite checks foreign keys only when asked."""
    dbapi_connection.execute("PRAGMA foreign_keys = ON")


def where() -> str:
    """Say which database is in use, without its credentials."""
    return "Supabase" if os.getenv("DATABASE_URL") else str(path())


def engine() -> Engine:
    """Return the engine for the configured database."""
    return engine_for(url())


@contextmanager
def connect() -> Iterator[Connection]:
    """Open a connection, commit on success and close it."""
    with engine().connect() as conn:
        yield conn
        conn.commit()


def connection() -> Iterator[Connection]:
    """Give each request its own database connection."""
    with connect() as conn:
        yield conn


Db = Annotated[Connection, Depends(connection)]


def rows(conn: Connection, sql: str, **params: Any) -> list[dict[str, Any]]:
    """Run a query and return its rows."""
    return [dict(row) for row in conn.execute(text(sql), params).mappings()]


def row(conn: Connection, sql: str, **params: Any) -> dict[str, Any] | None:
    """Run a query and return its first row, if any."""
    found = conn.execute(text(sql), params).mappings().first()
    return None if found is None else dict(found)


def run(conn: Connection, sql: str, params: Any = None) -> None:
    """Run a statement, once or for each set of parameters in a list."""
    conn.execute(text(sql), params or {})


def exists() -> bool:
    """Whether the database has been seeded."""
    with connect() as conn:
        create_schema(conn)
        return inspect(conn).has_table("claims")


def create_schema(conn: Connection) -> None:
    """On Postgres, our tables live in a schema of their own."""
    if conn.dialect.name == "postgresql":
        run(conn, f"CREATE SCHEMA IF NOT EXISTS {SCHEMA_NAME}")


def upgrade(conn: Connection) -> None:
    """Bring a database up to the current schema, keeping its data."""
    metadata.create_all(conn)
    inspector = inspect(conn)
    for table, columns in LATER_COLUMNS.items():
        existing = {column["name"] for column in inspector.get_columns(table)}
        for name, definition in columns.items():
            if name not in existing:
                run(conn, f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
    run(
        conn,
        "INSERT INTO documents VALUES ('claims_manual', :content)"
        " ON CONFLICT DO NOTHING",
        {"content": (DATA / "claims_manual.md").read_text(encoding="utf-8")},
    )


def load(name: str) -> Any:
    """Load one JSON file from data/."""
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def records(items: list[dict[str, Any]], key: str) -> list[dict[str, str]]:
    """Rows of a key and its JSON data."""
    return [{"key": item[key], "data": json.dumps(item)} for item in items]


RETIRED_TABLES = ("todos", "queue_runs")


def seed() -> None:
    """Rebuild the database from the files in data/, with the held-out claims and
    the answer key from data/evals/ in tables of their own."""
    with connect() as conn:
        create_schema(conn)
        for retired in RETIRED_TABLES:  # the queue agent's, before the dispatcher
            run(conn, f"DROP TABLE IF EXISTS {retired}")
        metadata.drop_all(conn)
        metadata.create_all(conn)
        run(
            conn,
            "INSERT INTO claims (claim_id, position, status, data)"
            " VALUES (:claim_id, :position, 'waiting', :data)",
            [
                {"claim_id": c["claim_id"], "position": i, "data": json.dumps(c)}
                for i, c in enumerate(load("claims.json"))
            ],
        )
        for table, key, name in (
            ("policies", "policy_id", "policies.json"),
            ("customers", "customer_id", "customers.json"),
            ("handlers", "handler_id", "handlers.json"),
        ):
            run(
                conn,
                f"INSERT INTO {table} VALUES (:key, :data)",  # noqa: S608
                records(load(name), key),
            )
        documents = {
            "plans": "plans.json",
            "company": "company.json",
            "policy_wording": "policy_wording.md",
            "claims_manual": "claims_manual.md",
        }
        run(
            conn,
            "INSERT INTO documents VALUES (:name, :content)",
            [
                {"name": name, "content": (DATA / file).read_text(encoding="utf-8")}
                for name, file in documents.items()
            ],
        )
        seed_evaluation_sets(conn)


# The labelled sets: the queue's claims with the handlers' decisions, and the
# held-out claims with theirs.
ANSWERS = {
    "evaluation": "evals/decisions.json",
    "held_out": "evals/held_out_decisions.json",
}


def seed_evaluation_sets(conn: Connection) -> None:
    """Store the held-out claims, out of the queue, and the answer key."""
    run(
        conn,
        "INSERT INTO held_out_claims (claim_id, position, data)"
        " VALUES (:claim_id, :position, :data)",
        [
            {"claim_id": c["claim_id"], "position": i, "data": json.dumps(c)}
            for i, c in enumerate(load("evals/held_out_claims.json"))
        ],
    )
    run(
        conn,
        "INSERT INTO answer_key (evaluation_set, claim_id, decision, payout, tiny)"
        " VALUES (:evaluation_set, :claim_id, :decision, :payout, :tiny)",
        [
            {
                "evaluation_set": evaluation_set,
                "claim_id": answer["claim_id"],
                "decision": answer["decision"],
                "payout": answer["payout"],
                "tiny": int(bool(answer["tiny"])),
            }
            for evaluation_set, name in ANSWERS.items()
            for answer in load(name)
        ],
    )
