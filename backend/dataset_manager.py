"""Dataset upload, backend storage (Supabase/PostgreSQL or local SQLite), and auto-scrap lifecycle manager."""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Float,
    MetaData,
    Table,
    Text,
    create_engine,
    event,
    inspect,
    text,
)
from sqlalchemy.engine import Engine

from backend.config import Settings, get_settings
from backend.database import DatabaseManager
from backend.schema_rag import SchemaRetriever

logger = logging.getLogger("dataset_manager")

VALID_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]*$")


def sanitize_identifier(raw: str, fallback_prefix: str = "col") -> str:
    """Convert arbitrary filenames or CSV headers into clean SQL snake_case identifiers."""
    cleaned = raw.lstrip("\ufeff").strip().lower()
    cleaned = re.sub(r"\.csv$", "", cleaned)
    cleaned = re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")
    if not cleaned:
        cleaned = fallback_prefix
    if cleaned[0].isdigit():
        cleaned = f"{fallback_prefix}_{cleaned}"
    return cleaned[:60]


def _deduplicate_names(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    result: list[str] = []
    for name in names:
        if name not in seen:
            seen[name] = 1
            result.append(name)
        else:
            seen[name] += 1
            result.append(f"{name[:55]}_{seen[name]}")
    return result


def _decode_and_read_csv(raw_bytes: bytes) -> pd.DataFrame:
    last_err: Exception | None = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            df = pd.read_csv(io.BytesIO(raw_bytes), encoding=enc, low_memory=False)
            return df
        except Exception as exc:
            last_err = exc
    raise ValueError(f"Unable to parse CSV file: {last_err}")


def _infer_and_prepare_dataframe(df: pd.DataFrame) -> tuple[pd.DataFrame, list[tuple[str, Any]]]:
    """Normalize column names and infer SQLAlchemy types cleanly for SQLite & PostgreSQL."""
    sanitized_cols = _deduplicate_names(
        [sanitize_identifier(str(c), fallback_prefix="col") for c in df.columns]
    )
    df = df.copy()
    df.columns = sanitized_cols

    schema_cols: list[tuple[str, Any]] = []
    for col in df.columns:
        series = df[col]
        non_null = series.dropna()

        # Already numeric from pandas
        if pd.api.types.is_integer_dtype(series):
            df[col] = pd.to_numeric(series, errors="coerce").astype("Int64")
            schema_cols.append((col, BigInteger))
            continue

        if pd.api.types.is_float_dtype(series):
            # Check if all non-null floats are actually whole integers
            if len(non_null) > 0 and (non_null % 1 == 0).all():
                df[col] = pd.to_numeric(series, errors="coerce").astype("Int64")
                schema_cols.append((col, BigInteger))
            else:
                df[col] = pd.to_numeric(series, errors="coerce").astype(float)
                schema_cols.append((col, Float))
            continue

        # Try parsing strings as datetime if non-numeric and looks date-like
        if len(non_null) > 0:
            str_sample = non_null.astype(str).str.strip()
            sample_slice = str_sample.head(200)
            has_date_sep = sample_slice.str.contains(r"[-/:T]", regex=True).mean() >= 0.8
            if has_date_sep:
                parsed_sample = pd.to_datetime(sample_slice, errors="coerce", format="mixed")
                if parsed_sample.notna().mean() >= 0.85:
                    df[col] = pd.to_datetime(series, errors="coerce", format="mixed")
                    schema_cols.append((col, DateTime))
                    continue

        # Default to clean trimmed Text
        df[col] = series.where(series.notna(), None).map(
            lambda v: None if v is None or str(v).strip() == "" else str(v).strip()
        )
        schema_cols.append((col, Text))

    return df, schema_cols


def _df_to_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    records = df.to_dict(orient="records")
    out: list[dict[str, Any]] = []
    for row in records:
        item: dict[str, Any] = {}
        for k, v in row.items():
            if pd.isna(v):
                item[k] = None
            elif hasattr(v, "to_pydatetime"):
                item[k] = v.to_pydatetime()
            elif hasattr(v, "item"):
                item[k] = v.item()
            else:
                item[k] = v
        out.append(item)
    return out


class DatasetLifecycleManager:
    """Manages active dataset state, CSV ingestion, and automatic scrapping of stale datasets."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.storage_dir = Path(self.settings.storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.storage_dir / "active_state.json"

        self.pg_workspace_schema = self.settings.upload_workspace_schema
        if not VALID_IDENT_RE.match(self.pg_workspace_schema):
            raise ValueError(f"Invalid UPLOAD_WORKSPACE_SCHEMA: {self.pg_workspace_schema}")

        self.is_custom_dataset: bool = False
        self.dataset_name: str = "Olist E-Commerce (Default)"
        self.uploaded_at: str | None = None

        self.db: DatabaseManager = self._restore_or_default_db()
        if (
            not self.is_custom_dataset
            and self.storage_backend == "supabase_postgres"
            and not self.db.get_table_counts()
        ):
            self.dataset_name = "No Dataset Loaded (Upload CSV or Folder)"
        self.retriever: SchemaRetriever = self._build_retriever()

    @property
    def storage_backend(self) -> Literal["sqlite", "supabase_postgres"]:
        return (
            "supabase_postgres"
            if self.settings.resolved_database_url.lower().startswith("postgres")
            else "sqlite"
        )

    def _build_retriever(self) -> SchemaRetriever:
        return SchemaRetriever.from_engine(
            self.db.engine,
            schema=self.db.pg_schema,
            dataset_name=self.dataset_name,
        )

    def _restore_or_default_db(self) -> DatabaseManager:
        """Restore previously uploaded dataset if present; otherwise connect to default DB."""
        if self.state_file.exists():
            try:
                state = json.loads(self.state_file.read_text(encoding="utf-8"))
                if self.storage_backend == "supabase_postgres":
                    schema_name = state.get("pg_schema")
                    if schema_name and VALID_IDENT_RE.match(schema_name):
                        probe_engine = create_engine(self.settings.resolved_database_url, future=True)
                        try:
                            tables = inspect(probe_engine).get_table_names(schema=schema_name)
                        finally:
                            probe_engine.dispose()
                        if tables:
                            self.is_custom_dataset = True
                            self.dataset_name = state.get("dataset_name", "Uploaded Dataset")
                            self.uploaded_at = state.get("uploaded_at")
                            return DatabaseManager(
                                database_url=self.settings.resolved_database_url,
                                settings=self.settings,
                                pg_schema=schema_name,
                            )
                else:
                    db_path_str = state.get("sqlite_path")
                    if db_path_str and Path(db_path_str).exists():
                        self.is_custom_dataset = True
                        self.dataset_name = state.get("dataset_name", "Uploaded Dataset")
                        self.uploaded_at = state.get("uploaded_at")
                        return DatabaseManager(
                            database_url=f"sqlite:///{Path(db_path_str).as_posix()}",
                            settings=self.settings,
                        )
            except Exception as exc:
                logger.warning("Failed to restore active uploaded dataset state: %s", exc)

        self.is_custom_dataset = False
        self.dataset_name = "Olist E-Commerce (Default)"
        self.uploaded_at = None
        return DatabaseManager(settings=self.settings)

    def _scrap_previous_storage(self) -> bool:
        """Delete all old uploaded dataset tables/files from backend storage so zero waste remains."""
        scrapped = False

        # Close read-only connections before dropping schema or unlinking SQLite files
        if self.is_custom_dataset:
            self.db.dispose()

        if self.storage_backend == "supabase_postgres":
            write_engine: Engine | None = None
            try:
                write_engine = create_engine(self.settings.resolved_database_url, future=True)
                existing_tables = inspect(write_engine).get_table_names(
                    schema=self.pg_workspace_schema
                )
                if existing_tables:
                    scrapped = True
                with write_engine.begin() as conn:
                    conn.execute(
                        text(f'DROP SCHEMA IF EXISTS "{self.pg_workspace_schema}" CASCADE')
                    )
                logger.info("Scrapped PostgreSQL/Supabase workspace schema '%s'.", self.pg_workspace_schema)
            finally:
                if write_engine is not None:
                    write_engine.dispose()
        else:
            for stale_file in self.storage_dir.glob("upload_*.db*"):
                try:
                    stale_file.unlink()
                    scrapped = True
                except OSError as exc:
                    logger.warning("Could not immediately unlink %s: %s", stale_file, exc)

        if self.state_file.exists():
            try:
                self.state_file.unlink()
            except OSError:
                pass

        return scrapped

    def upload_csvs(
        self,
        files: list[tuple[str, bytes]],
        dataset_name: str | None = None,
        chunk_size: int = 5000,
    ) -> dict[str, Any]:
        """Scrap any previous uploaded dataset, ingest new CSVs into backend storage, and activate them."""
        if not files:
            raise ValueError("At least one CSV file must be provided.")

        total_bytes = sum(len(content) for _, content in files)
        max_bytes = self.settings.max_upload_mb * 1024 * 1024
        if total_bytes > max_bytes:
            raise ValueError(
                f"Total upload size ({total_bytes / (1024 * 1024):.1f} MB) exceeds {self.settings.max_upload_mb} MB limit."
            )

        # Parse & validate all CSVs BEFORE scrapping the current dataset so invalid uploads don't wipe working state
        parsed_tables: list[tuple[str, pd.DataFrame, list[tuple[str, Any]]]] = []
        raw_table_names = _deduplicate_names(
            [sanitize_identifier(Path(fname).name, fallback_prefix="table") for fname, _ in files]
        )
        for (fname, content), tbl_name in zip(files, raw_table_names):
            base_name = Path(fname).name
            if not base_name.lower().endswith(".csv"):
                raise ValueError(f"Unsupported file type '{base_name}'. Only .csv files are accepted.")
            if not content:
                raise ValueError(f"CSV file '{base_name}' is empty.")
            df_raw = _decode_and_read_csv(content)
            if len(df_raw.columns) == 0:
                raise ValueError(f"CSV file '{fname}' has no columns.")
            df_clean, schema_cols = _infer_and_prepare_dataframe(df_raw)
            parsed_tables.append((tbl_name, df_clean, schema_cols))

        # Scrap old dataset completely from Supabase / local storage
        scrapped_previous = self._scrap_previous_storage()

        resolved_name = (dataset_name or "").strip() or (
            Path(files[0][0]).stem if len(files) == 1 else f"Custom Dataset ({len(files)} tables)"
        )
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()

        if self.storage_backend == "supabase_postgres":
            write_engine = create_engine(self.settings.resolved_database_url, future=True)
            try:
                with write_engine.begin() as conn:
                    conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{self.pg_workspace_schema}"'))

                metadata = MetaData(schema=self.pg_workspace_schema)
                for tbl_name, df_clean, schema_cols in parsed_tables:
                    cols = [Column(cname, ctype, nullable=True) for cname, ctype in schema_cols]
                    Table(tbl_name, metadata, *cols)

                metadata.create_all(write_engine)

                for tbl_name, df_clean, _ in parsed_tables:
                    tbl_obj = metadata.tables[f"{self.pg_workspace_schema}.{tbl_name}"]
                    total = len(df_clean)
                    with write_engine.begin() as conn:
                        for start in range(0, total, chunk_size):
                            batch = _df_to_records(df_clean.iloc[start : start + chunk_size])
                            if batch:
                                conn.execute(tbl_obj.insert(), batch)
            finally:
                write_engine.dispose()

            self.state_file.write_text(
                json.dumps(
                    {
                        "dataset_name": resolved_name,
                        "uploaded_at": now_iso,
                        "pg_schema": self.pg_workspace_schema,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            new_db = DatabaseManager(
                database_url=self.settings.resolved_database_url,
                settings=self.settings,
                pg_schema=self.pg_workspace_schema,
            )
        else:
            new_db_path = self.storage_dir / f"upload_{uuid.uuid4().hex[:10]}.db"
            new_db_url = f"sqlite:///{new_db_path.as_posix()}"
            write_engine = create_engine(
                new_db_url,
                connect_args={"check_same_thread": False},
                future=True,
            )

            @event.listens_for(write_engine, "connect")
            def _write_pragmas(dbapi_conn: Any, _rec: Any) -> None:
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA journal_mode=DELETE;")
                cur.execute("PRAGMA synchronous=NORMAL;")
                cur.close()

            try:
                metadata = MetaData()
                for tbl_name, df_clean, schema_cols in parsed_tables:
                    cols = [Column(cname, ctype, nullable=True) for cname, ctype in schema_cols]
                    Table(tbl_name, metadata, *cols)

                metadata.create_all(write_engine)

                for tbl_name, df_clean, _ in parsed_tables:
                    tbl_obj = metadata.tables[tbl_name]
                    total = len(df_clean)
                    with write_engine.begin() as conn:
                        for start in range(0, total, chunk_size):
                            batch = _df_to_records(df_clean.iloc[start : start + chunk_size])
                            if batch:
                                conn.execute(tbl_obj.insert(), batch)
            finally:
                write_engine.dispose()

            self.state_file.write_text(
                json.dumps(
                    {
                        "dataset_name": resolved_name,
                        "uploaded_at": now_iso,
                        "sqlite_path": str(new_db_path),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            new_db = DatabaseManager(database_url=new_db_url, settings=self.settings)

        # Swap active DB & auto-introspected SchemaRetriever
        old_db = self.db
        self.db = new_db
        if old_db is not new_db:
            old_db.dispose()

        self.is_custom_dataset = True
        self.dataset_name = resolved_name
        self.uploaded_at = now_iso
        self.retriever = self._build_retriever()

        counts = self.db.get_table_counts()
        return {
            "dataset_name": self.dataset_name,
            "is_custom_dataset": self.is_custom_dataset,
            "storage_backend": self.storage_backend,
            "dialect": self.db.dialect,
            "pg_schema": self.db.pg_schema,
            "uploaded_at": self.uploaded_at,
            "scrapped_previous": scrapped_previous,
            "table_counts": counts,
            "total_rows": sum(counts.values()),
        }

    def scrap_active_dataset(self, clear_default_postgres: bool = False) -> dict[str, Any]:
        """Explicitly delete the active uploaded dataset from Supabase/storage and restore default DB.

        If clear_default_postgres=True in Supabase mode, also drops any user tables in the public
        schema so 0 bytes of project data remain in Supabase.
        """
        scrapped = self._scrap_previous_storage()

        old_db = self.db
        self.is_custom_dataset = False
        self.dataset_name = "Olist E-Commerce (Default)"
        self.uploaded_at = None

        if clear_default_postgres and self.storage_backend == "supabase_postgres":
            old_db.dispose()
            write_engine = create_engine(self.settings.resolved_database_url, future=True)
            try:
                pub_tables = inspect(write_engine).get_table_names(schema="public")
                with write_engine.begin() as conn:
                    for tbl in pub_tables:
                        if VALID_IDENT_RE.match(tbl):
                            conn.execute(text(f'DROP TABLE IF EXISTS "public"."{tbl}" CASCADE'))
                            scrapped = True
            finally:
                write_engine.dispose()
            self.dataset_name = "No Dataset Loaded (Empty Supabase)"
        else:
            old_db.dispose()

        self.db = DatabaseManager(settings=self.settings)
        self.retriever = self._build_retriever()
        counts = self.db.get_table_counts()
        if not counts and self.storage_backend == "supabase_postgres":
            self.dataset_name = "No Dataset Loaded (Upload CSV Folder)"
        return {
            "dataset_name": self.dataset_name,
            "is_custom_dataset": False,
            "storage_backend": self.storage_backend,
            "dialect": self.db.dialect,
            "pg_schema": self.db.pg_schema,
            "uploaded_at": None,
            "scrapped_previous": scrapped,
            "table_counts": counts,
            "total_rows": sum(counts.values()),
        }

    def get_status(self) -> dict[str, Any]:
        counts = self.db.get_table_counts()
        return {
            "dataset_name": self.dataset_name,
            "is_custom_dataset": self.is_custom_dataset,
            "storage_backend": self.storage_backend,
            "dialect": self.db.dialect,
            "pg_schema": self.db.pg_schema,
            "uploaded_at": self.uploaded_at,
            "scrapped_previous": False,
            "table_counts": counts,
            "total_rows": sum(counts.values()),
        }
