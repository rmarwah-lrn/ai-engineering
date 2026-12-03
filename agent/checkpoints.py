"""Where the claim graph saves its progress after every step: LangGraph's Postgres
checkpointer in Supabase when DATABASE_URL is set, its SQLite checkpointer on a
local file otherwise. Both are synchronous: async Postgres connections don't work
with Windows' default event loop.

PostgresSaver holds a lock around every read and write, so each claim run gets a
saver of its own on the process's one pool; a shared saver would make the claim
agents of a dispatch take turns. The SQLite file allows one writer at a time
anyway, so it keeps one saver."""

import os
import sqlite3
from functools import cache
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DEFAULT_FILE = Path(__file__).parent / "checkpoints.db"
SCHEMA_NAME = "undercover"
# At most 4 connections in each process: the free plan allows 15 through the
# session pooler across the backend, the agent's service and a command-line run.
MAX_CONNECTIONS = 4
# The claim agents of a dispatch wait for a free connection rather than fail.
WAIT_SECONDS = 300


def target() -> str:
    """The database to save to: DATABASE_URL, or the local file."""
    return os.getenv("DATABASE_URL") or str(
        os.getenv("UNDERCOVER_CHECKPOINTS", DEFAULT_FILE)
    )


@cache
def sqlite_saver(where: str) -> BaseCheckpointSaver:
    """Open the SQLite checkpointer on a file, once, and set up its tables."""
    saver = SqliteSaver(sqlite3.connect(where, check_same_thread=False))
    saver.setup()
    return saver


@cache
def pool_for(where: str) -> ConnectionPool[Any]:
    """Open the process's pool of Postgres connections, once, and set up the
    checkpointer's tables."""
    pool = ConnectionPool(
        where,
        min_size=1,
        max_size=MAX_CONNECTIONS,
        timeout=WAIT_SECONDS,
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
    PostgresSaver(pool).setup()  # type: ignore[arg-type]
    return pool


def saver() -> BaseCheckpointSaver:
    """A checkpointer for one claim run on the configured database."""
    where = target()
    if not where.startswith("postgres"):
        return sqlite_saver(where)
    return PostgresSaver(pool_for(where))  # type: ignore[arg-type]


def has_thread(thread_id: str) -> bool:
    """Whether a thread has saved progress."""
    return saver().get_tuple({"configurable": {"thread_id": thread_id}}) is not None
