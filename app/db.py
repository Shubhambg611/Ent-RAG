import atexit
from contextlib import contextmanager
from functools import lru_cache

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app.config import settings


@lru_cache(maxsize=1)
def pool() -> ConnectionPool:
    if not settings.database_url:
        raise RuntimeError('DATABASE_URL is missing from .env')
    # Small pool: Render's free PostgreSQL allows few connections. check_connection drops
    # connections the server closed while idle.
    p = ConnectionPool(settings.database_url, min_size=1, max_size=5, open=True,
                       kwargs={'row_factory': dict_row},
                       check=ConnectionPool.check_connection)
    atexit.register(p.close)  # close before interpreter shutdown, or psycopg_pool logs a thread error
    return p


@contextmanager
def connection():
    """One transaction: commits when the block ends normally, rolls back on an exception."""
    with pool().connection() as conn:
        yield conn


def audit(conn, actor, tenant_id, action, detail):
    conn.execute('INSERT INTO audit_events(actor, tenant_id, action, detail) VALUES (%s, %s, %s, %s)',
                 (actor, tenant_id, action, Jsonb(detail)))
