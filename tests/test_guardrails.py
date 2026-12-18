"""Unit tests for SQL read-only guardrails."""

import pytest

from backend.guardrails import validate_sql


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(*) AS total_orders FROM orders",
        "SELECT order_status, COUNT(*) FROM orders GROUP BY order_status;",
        "WITH cte AS (SELECT order_id, SUM(price) AS gmv FROM order_items GROUP BY order_id) SELECT * FROM cte LIMIT 10",
        "-- leading comment\nSELECT REPLACE(product_category_name, '_', ' ') AS cat FROM products LIMIT 5",
        "SELECT * FROM orders WHERE order_status = 'DROP TABLE' LIMIT 5",
        "SELECT order_id, review_comment_message AS comment FROM order_reviews LIMIT 5",
    ],
)
def test_valid_read_only_queries_pass(sql: str) -> None:
    res = validate_sql(sql)
    assert res.valid, f"Expected valid SQL, got error: {res.error}"
    assert res.cleaned_sql


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "   -- comment only",
        "DROP TABLE orders",
        "DELETE FROM orders WHERE order_id = '123'",
        "UPDATE orders SET order_status = 'canceled'",
        "INSERT INTO sellers VALUES ('1', '01000', 'sp', 'SP')",
        "ALTER TABLE orders ADD COLUMN foo TEXT",
        "PRAGMA table_info(orders)",
        "REPLACE INTO customers VALUES ('1', '2', '3', 'city', 'SP')",
        "SELECT * FROM orders; DROP TABLE orders",
        "WITH deleted AS (DELETE FROM orders RETURNING *) SELECT * FROM deleted",
        "SELECT * INTO OUTFILE '/tmp/out.csv' FROM orders",
        "SELECT * INTO evil_backup FROM orders",
        "SELECT load_extension('evil.dll')",
        "SELECT pg_sleep(30)",
    ],
)
def test_unsafe_or_mutating_queries_blocked(sql: str) -> None:
    res = validate_sql(sql)
    assert not res.valid, f"Expected unsafe SQL to be blocked: {sql}"
    assert res.error
