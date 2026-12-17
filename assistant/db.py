"""Database access for the assistant. Connects only as the restricted, read-only MySQL user."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

import pymysql

from .config import settings


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list]


def _plain(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", "replace")
    return value


def connect(user: str | None = None, password: str | None = None):
    s = settings()
    conn = pymysql.connect(
        host=s.mysql_host, port=s.mysql_port, database=s.mysql_database,
        user=user or s.assistant_user, password=s.assistant_password if password is None else password,
        charset="utf8mb4", autocommit=True, connect_timeout=10,
        read_timeout=max(15, s.query_timeout_ms // 1000 + 10),
    )
    with conn.cursor() as cur:
        cur.execute("SET SESSION MAX_EXECUTION_TIME = %s", (s.query_timeout_ms,))  # server kills slow SELECTs
        cur.execute("SET SESSION TRANSACTION READ ONLY")
    return conn


def run_query(sql: str, conn=None) -> QueryResult:
    """Run SQL that has already passed guardrails.validate_sql."""
    own = conn is None
    conn = conn or connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            columns = [d[0] for d in cur.description or []]
            rows = [[_plain(v) for v in row] for row in cur.fetchall()]
        return QueryResult(columns, rows)
    finally:
        if own:
            conn.close()
