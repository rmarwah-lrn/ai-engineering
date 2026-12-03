"""Where the claim graph saves its progress after every step: LangGraph's Postgres
checkpointer in Supabase when DATABASE_URL is set, its SQLite checkpointer on a
local file otherwise. Both are synchronous: async Postgres connections don't work
with Windows' default event loop."""

import os
import sqlite3
from functools import cache
from pathlib import Path

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DEFAULT_FILE = Path(__file__).parent / "checkpoints.db"
SCHEMA_NAME = "undercover"
# At most 4 connections in each process, and the agent needs few.
MAX_CONNECTIONS = 2


def target() -> str:
    """The database to save to: DATABASE_URL, or the local file."""
    return os.getenv("DATABASE_URL") or str(
        os.getenv("UNDERCOVER_CHECKPOINTS", DEFAULT_FILE)
    )


@cache
def saver_for(where: str) -> BaseCheckpointSaver:
    """Open the checkpointer for one database, once, and set up its tables."""
    if not where.startswith("postgres"):
        saver = SqliteSaver(sqlite3.connect(where, check_same_thread=False))
        saver.setup()
        return saver
    pool = ConnectionPool(
        where,
        min_size=1,
        max_size=MAX_CONNECTIONS,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": f"-c search_path={SCHEMA_NAME}",
        },
        open=True,
    )
    with pool.connection() as conn:
        conn.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA_NAME}")
    saver = PostgresSaver(pool)  # type: ignore[arg-type]
    saver.setup()
    return saver


def saver() -> BaseCheckpointSaver:
    """The checkpointer for the configured database."""
    return saver_for(target())


def has_thread(thread_id: str) -> bool:
    """Whether a thread has saved progress."""
    return saver().get_tuple({"configurable": {"thread_id": thread_id}}) is not None
