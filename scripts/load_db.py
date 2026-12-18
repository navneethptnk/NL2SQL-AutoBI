"""Load Kaggle Olist Brazilian E-Commerce CSVs into SQLite or PostgreSQL/Supabase.

Creates a normalized relational schema with foreign keys and analytical indexes,
cleaning BOM headers and empty strings while handling dialect differences between
SQLite and PostgreSQL.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from typing import Any

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    event,
    text,
)
from sqlalchemy.engine import Engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger("load_db")

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = ROOT_DIR / "data"
DEFAULT_DB_URL = f"sqlite:///{(ROOT_DIR / 'olist.db').as_posix()}"


def build_metadata() -> MetaData:
    """Define the relational Olist schema using SQLAlchemy Core."""
    metadata = MetaData()

    Table(
        "product_category_name_translation",
        metadata,
        Column("product_category_name", String(128), primary_key=True),
        Column("product_category_name_english", String(128), nullable=False),
    )

    Table(
        "customers",
        metadata,
        Column("customer_id", String(64), primary_key=True),
        Column("customer_unique_id", String(64), nullable=False, index=True),
        Column("customer_zip_code_prefix", String(16), nullable=False),
        Column("customer_city", String(128), nullable=False),
        Column("customer_state", String(8), nullable=False, index=True),
    )

    Table(
        "sellers",
        metadata,
        Column("seller_id", String(64), primary_key=True),
        Column("seller_zip_code_prefix", String(16), nullable=False),
        Column("seller_city", String(128), nullable=False),
        Column("seller_state", String(8), nullable=False, index=True),
    )

    Table(
        "products",
        metadata,
        Column("product_id", String(64), primary_key=True),
        Column("product_category_name", String(128), nullable=True, index=True),
        Column("product_name_lenght", Integer, nullable=True),
        Column("product_description_lenght", Integer, nullable=True),
        Column("product_photos_qty", Integer, nullable=True),
        Column("product_weight_g", Integer, nullable=True),
        Column("product_length_cm", Integer, nullable=True),
        Column("product_height_cm", Integer, nullable=True),
        Column("product_width_cm", Integer, nullable=True),
    )

    Table(
        "orders",
        metadata,
        Column("order_id", String(64), primary_key=True),
        Column(
            "customer_id",
            String(64),
            ForeignKey("customers.customer_id"),
            nullable=False,
            index=True,
        ),
        Column("order_status", String(32), nullable=False, index=True),
        Column("order_purchase_timestamp", DateTime, nullable=False, index=True),
        Column("order_approved_at", DateTime, nullable=True),
        Column("order_delivered_carrier_date", DateTime, nullable=True),
        Column("order_delivered_customer_date", DateTime, nullable=True),
        Column("order_estimated_delivery_date", DateTime, nullable=True),
    )

    Table(
        "order_items",
        metadata,
        Column(
            "order_id",
            String(64),
            ForeignKey("orders.order_id"),
            primary_key=True,
        ),
        Column("order_item_id", Integer, primary_key=True),
        Column(
            "product_id",
            String(64),
            ForeignKey("products.product_id"),
            nullable=False,
            index=True,
        ),
        Column(
            "seller_id",
            String(64),
            ForeignKey("sellers.seller_id"),
            nullable=False,
            index=True,
        ),
        Column("shipping_limit_date", DateTime, nullable=False),
        Column("price", Float, nullable=False),
        Column("freight_value", Float, nullable=False),
    )

    Table(
        "order_payments",
        metadata,
        Column(
            "order_id",
            String(64),
            ForeignKey("orders.order_id"),
            primary_key=True,
        ),
        Column("payment_sequential", Integer, primary_key=True),
        Column("payment_type", String(32), nullable=False, index=True),
        Column("payment_installments", Integer, nullable=False),
        Column("payment_value", Float, nullable=False),
    )

    Table(
        "order_reviews",
        metadata,
        Column("review_id", String(64), primary_key=True),
        Column(
            "order_id",
            String(64),
            ForeignKey("orders.order_id"),
            primary_key=True,
            index=True,
        ),
        Column("review_score", Integer, nullable=False, index=True),
        Column("review_comment_title", Text, nullable=True),
        Column("review_comment_message", Text, nullable=True),
        Column("review_creation_date", DateTime, nullable=True),
        Column("review_answer_timestamp", DateTime, nullable=True),
    )

    Index(
        "idx_orders_status_purchase",
        metadata.tables["orders"].c.order_status,
        metadata.tables["orders"].c.order_purchase_timestamp,
    )
    return metadata


TABLE_SPECS: list[dict[str, Any]] = [
    {
        "table": "product_category_name_translation",
        "csv": "product_category_name_translation.csv",
        "str_cols": ["product_category_name", "product_category_name_english"],
    },
    {
        "table": "customers",
        "csv": "olist_customers_dataset.csv",
        "str_cols": [
            "customer_id",
            "customer_unique_id",
            "customer_zip_code_prefix",
            "customer_city",
            "customer_state",
        ],
    },
    {
        "table": "sellers",
        "csv": "olist_sellers_dataset.csv",
        "str_cols": [
            "seller_id",
            "seller_zip_code_prefix",
            "seller_city",
            "seller_state",
        ],
    },
    {
        "table": "products",
        "csv": "olist_products_dataset.csv",
        "str_cols": ["product_id", "product_category_name"],
        "int_cols": [
            "product_name_lenght",
            "product_description_lenght",
            "product_photos_qty",
            "product_weight_g",
            "product_length_cm",
            "product_height_cm",
            "product_width_cm",
        ],
    },
    {
        "table": "orders",
        "csv": "olist_orders_dataset.csv",
        "str_cols": ["order_id", "customer_id", "order_status"],
        "dt_cols": [
            "order_purchase_timestamp",
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
            "order_estimated_delivery_date",
        ],
    },
    {
        "table": "order_items",
        "csv": "olist_order_items_dataset.csv",
        "str_cols": ["order_id", "product_id", "seller_id"],
        "int_cols": ["order_item_id"],
        "float_cols": ["price", "freight_value"],
        "dt_cols": ["shipping_limit_date"],
    },
    {
        "table": "order_payments",
        "csv": "olist_order_payments_dataset.csv",
        "str_cols": ["order_id", "payment_type"],
        "int_cols": ["payment_sequential", "payment_installments"],
        "float_cols": ["payment_value"],
    },
    {
        "table": "order_reviews",
        "csv": "olist_order_reviews_dataset.csv",
        "str_cols": [
            "review_id",
            "order_id",
            "review_comment_title",
            "review_comment_message",
        ],
        "int_cols": ["review_score"],
        "dt_cols": ["review_creation_date", "review_answer_timestamp"],
    },
]


def _configure_engine(database_url: str) -> Engine:
    """Create SQLAlchemy engine with dialect-specific optimizations."""
    connect_args: dict[str, Any] = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    engine = create_engine(database_url, connect_args=connect_args, future=True)

    if database_url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_conn: Any, _connection_record: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.close()

    return engine


def _clean_dataframe(df: pd.DataFrame, spec: dict[str, Any]) -> pd.DataFrame:
    """Normalize types, strip BOM/whitespace, and preserve nulls cleanly."""
    df.columns = [c.lstrip("\ufeff").strip() for c in df.columns]

    for col in spec.get("str_cols", []):
        if col in df.columns:
            df[col] = df[col].where(df[col].notna(), None)
            df[col] = df[col].map(
                lambda v: v.strip() if isinstance(v, str) and v.strip() != "" else (None if v is None or str(v).strip() == "" else str(v))
            )

    for col in spec.get("int_cols", []):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")

    for col in spec.get("float_cols", []):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)

    for col in spec.get("dt_cols", []):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce")

    return df


def _to_python_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Convert DataFrame rows to native Python dicts with None instead of NaN/NaT."""
    records = df.to_dict(orient="records")
    cleaned: list[dict[str, Any]] = []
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
        cleaned.append(item)
    return cleaned


def load_database(
    database_url: str | None = None,
    data_dir: Path | None = None,
    chunk_size: int = 5000,
    drop_existing: bool = True,
) -> dict[str, int]:
    """Create schema and ingest all 8 Olist CSV datasets."""
    load_dotenv(ROOT_DIR / ".env")
    resolved_url = (database_url or os.getenv("DATABASE_URL") or DEFAULT_DB_URL).strip()
    if resolved_url.startswith("postgres://"):
        resolved_url = "postgresql+psycopg://" + resolved_url[len("postgres://") :]
    elif resolved_url.startswith("postgresql://"):
        resolved_url = "postgresql+psycopg://" + resolved_url[len("postgresql://") :]
    resolved_data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR

    if not resolved_data_dir.exists():
        raise FileNotFoundError(f"Data directory not found: {resolved_data_dir}")

    logger.info("Connecting to database: %s", resolved_url.split("@")[-1])
    engine = _configure_engine(resolved_url)
    metadata = build_metadata()

    if drop_existing:
        logger.info("Recreating relational schema...")
        metadata.drop_all(engine)
    metadata.create_all(engine)

    row_counts: dict[str, int] = {}
    for spec in TABLE_SPECS:
        table_name = spec["table"]
        csv_path = resolved_data_dir / spec["csv"]
        if not csv_path.exists():
            raise FileNotFoundError(f"Expected CSV not found: {csv_path}")

        dtype_overrides = {col: str for col in spec.get("str_cols", [])}
        df = pd.read_csv(csv_path, encoding="utf-8-sig", dtype=dtype_overrides)
        df = _clean_dataframe(df, spec)

        table = metadata.tables[table_name]
        total = len(df)
        with engine.begin() as conn:
            for start in range(0, total, chunk_size):
                batch = _to_python_records(df.iloc[start : start + chunk_size])
                if batch:
                    conn.execute(table.insert(), batch)

        with engine.connect() as conn:
            inserted = conn.execute(text(f"SELECT COUNT(*) FROM {table_name}")).scalar_one()
        row_counts[table_name] = int(inserted)
        logger.info("Loaded %-36s %d rows", table_name, inserted)

    engine.dispose()
    return row_counts


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Load Kaggle Olist CSVs into SQLite or PostgreSQL/Supabase."
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="Optional SQLAlchemy database URL (overrides DATABASE_URL env var).",
    )
    parser.add_argument(
        "--data-dir",
        default=str(DEFAULT_DATA_DIR),
        help="Directory containing Olist CSV files.",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=5000,
        help="Batch insert size.",
    )
    args = parser.parse_args()

    counts = load_database(
        database_url=args.database_url,
        data_dir=Path(args.data_dir),
        chunk_size=args.chunk_size,
        drop_existing=True,
    )
    logger.info("Database ingestion complete. Total rows: %d", sum(counts.values()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
