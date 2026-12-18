"""Database engine and safe read-only query execution utilities."""

from __future__ import annotations

import datetime as dt
import decimal
import re
import time
from typing import Any, Literal

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine

from backend.config import Settings, get_settings

VALID_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]*$")


class DatabaseManager:
    """Manages SQLAlchemy engine and enforces read-only query execution."""

    def __init__(
        self,
        database_url: str | None = None,
        settings: Settings | None = None,
        pg_schema: str | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.database_url = database_url or self.settings.resolved_database_url
        self.dialect: Literal["sqlite", "postgresql"] = (
            "postgresql" if self.database_url.lower().startswith("postgres") else "sqlite"
        )
        if pg_schema and not VALID_IDENT_RE.match(pg_schema):
            raise ValueError(f"Invalid PostgreSQL schema identifier: {pg_schema}")
        self.pg_schema = pg_schema if self.dialect == "postgresql" else None
        self.engine = self._build_engine()

    def _build_engine(self) -> Engine:
        connect_args: dict[str, Any] = {}
        if self.dialect == "sqlite":
            connect_args["check_same_thread"] = False
            connect_args["timeout"] = self.settings.sql_timeout_seconds

        engine = create_engine(
            self.database_url,
            connect_args=connect_args,
            pool_pre_ping=True,
            future=True,
        )

        if self.dialect == "sqlite":

            @event.listens_for(engine, "connect")
            def _on_sqlite_connect(dbapi_conn: Any, _record: Any) -> None:
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA query_only = ON;")
                cursor.execute("PRAGMA temp_store = MEMORY;")
                cursor.close()

        return engine

    def dispose(self) -> None:
        """Close all pooled connections so underlying SQLite files can be safely deleted."""
        try:
            self.engine.dispose()
        except Exception:
            pass

    @staticmethod
    def _serialize_value(value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, (dt.datetime, dt.date)):
            return value.isoformat(sep=" ") if isinstance(value, dt.datetime) else value.isoformat()
        if isinstance(value, decimal.Decimal):
            return float(value)
        if isinstance(value, float):
            return round(value, 4)
        return value

    def execute_read_only(
        self,
        sql: str,
        max_rows: int | None = None,
    ) -> tuple[list[str], list[dict[str, Any]], int, bool, float]:
        """Execute a validated read-only SQL query and return serialized rows."""
        limit = max_rows or self.settings.max_sql_rows
        t0 = time.perf_counter()

        with self.engine.connect() as conn:
            raw_sqlite_conn = None
            if self.dialect == "postgresql":
                conn.execute(text("SET TRANSACTION READ ONLY"))
                if self.pg_schema:
                    conn.execute(text(f'SET LOCAL search_path TO "{self.pg_schema}"'))
                timeout_ms = int(self.settings.sql_timeout_seconds * 1000)
                conn.execute(text(f"SET LOCAL statement_timeout = {timeout_ms}"))
            elif self.dialect == "sqlite":
                deadline = time.perf_counter() + self.settings.sql_timeout_seconds
                raw_sqlite_conn = conn.connection.driver_connection
                if hasattr(raw_sqlite_conn, "set_progress_handler"):
                    raw_sqlite_conn.set_progress_handler(
                        lambda: 1 if time.perf_counter() > deadline else 0,
                        10000,
                    )

            try:
                result = conn.execute(text(sql))
                columns = list(result.keys())
                fetched = result.fetchmany(limit + 1)
                truncated = len(fetched) > limit
                rows_raw = fetched[:limit]

                rows: list[dict[str, Any]] = []
                for row in rows_raw:
                    mapping = row._mapping
                    rows.append({col: self._serialize_value(mapping[col]) for col in columns})
            finally:
                if raw_sqlite_conn is not None and hasattr(raw_sqlite_conn, "set_progress_handler"):
                    raw_sqlite_conn.set_progress_handler(None, 0)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return columns, rows, len(rows), truncated, elapsed_ms

    def get_table_counts(self) -> dict[str, int]:
        """Dynamically inspect active tables and return row counts."""
        counts: dict[str, int] = {}
        try:
            inspector = inspect(self.engine)
            table_names = inspector.get_table_names(schema=self.pg_schema)
            with self.engine.connect() as conn:
                if self.dialect == "postgresql" and self.pg_schema:
                    conn.execute(text(f'SET LOCAL search_path TO "{self.pg_schema}"'))
                for tbl in table_names:
                    if not VALID_IDENT_RE.match(tbl):
                        continue
                    try:
                        cnt = conn.execute(text(f'SELECT COUNT(*) FROM "{tbl}"')).scalar_one()
                        counts[tbl] = int(cnt)
                    except Exception:
                        continue
        except Exception:
            return {}
        return counts
