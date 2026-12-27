from __future__ import annotations
from contextlib import contextmanager
import psycopg
from psycopg.rows import dict_row
from backend.core.config import settings


def _conn(dbname: str, autocommit: bool = False):
    return psycopg.connect(
        host=settings.pg_host,
        port=settings.pg_port,
        dbname=dbname,
        user=settings.pg_admin_user,
        password=settings.pg_admin_password,
        row_factory=dict_row,
        autocommit=autocommit,
    )

@contextmanager
def master_conn():
    conn = _conn(settings.master_db)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

@contextmanager
def admin_conn(autocommit: bool = False):
    conn = _conn(settings.pg_admin_db, autocommit=autocommit)
    try:
        yield conn
        if not autocommit:
            conn.commit()
    except Exception:
        if not autocommit:
            conn.rollback()
        raise
    finally:
        conn.close()
