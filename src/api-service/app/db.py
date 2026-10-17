"""Thin psycopg3 helpers. All SQL lives in the modules that use it (no ORM)."""
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from . import config

_pool: ConnectionPool | None = None


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(config.DATABASE_URL, min_size=1, max_size=10,
                               kwargs={"row_factory": dict_row}, open=True)
    return _pool


@contextmanager
def tx():
    with pool().connection() as conn:
        with conn.transaction():
            yield conn


def q(sql: str, params=None, one=False):
    with pool().connection() as conn:
        cur = conn.execute(sql, params or ())
        if cur.description is None:
            return None
        return cur.fetchone() if one else cur.fetchall()


J = Jsonb  # wrap dicts/lists for JSONB columns
