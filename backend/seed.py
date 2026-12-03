"""Rebuild the database from data/: uv run -m backend.seed for SQLite, or
uv run --env-file .env -m backend.seed for Supabase."""

from backend import db

if __name__ == "__main__":
    db.seed()
    print(f"Seeded {db.where()}")
