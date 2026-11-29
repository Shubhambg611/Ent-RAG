"""Create the database tables from infra/schema.sql.

Usage (from project root): python scripts/init_db.py
Safe to re-run: every statement in the schema uses IF NOT EXISTS, so existing rows are kept.
"""
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # make `app` importable when run as a plain script

from app.config import settings  # noqa: E402

SCHEMA = ROOT / "infra" / "schema.sql"
REQUIRED = ("documents", "chat_messages", "feedback", "approvals", "audit_events")


def main() -> int:
    url = settings.database_url.strip()
    if not url or "YOUR_" in url or "USERNAME:" in url:
        print("ERROR: Set a real DATABASE_URL in the project .env file.")
        return 1
    if not SCHEMA.is_file():
        print(f"ERROR: Schema not found: {SCHEMA}")
        return 1

    print("Connecting to PostgreSQL (credentials hidden)...")
    try:
        with psycopg.connect(url, connect_timeout=15) as conn:
            # One transaction: the whole schema applies, or none of it does.
            with conn.transaction():
                conn.execute(SCHEMA.read_text(encoding="utf-8"))

            dbname = conn.execute("SELECT current_database()").fetchone()[0]
            missing = [
                t for t in REQUIRED
                if conn.execute("SELECT to_regclass(%s)", (f"public.{t}",)).fetchone()[0] is None
            ]
        if missing:
            print(f"ERROR: Schema ran but these tables are missing: {', '.join(missing)}")
            return 1
    except Exception as exc:
        print(f"ERROR: Database initialization failed: {type(exc).__name__}: {exc}")
        return 1

    print(f"SUCCESS: Database {dbname!r} initialized; verified {len(REQUIRED)} tables.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
