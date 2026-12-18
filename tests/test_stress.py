"""Adversarial security, concurrency, and retry stress tests."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.copilot import BICopilot
from backend.database import DatabaseManager
from backend.guardrails import validate_sql
from backend.main import create_app
from backend.schema_rag import SchemaRetriever


@pytest.mark.parametrize(
    "payload",
    [
        "DrOp TaBlE orders",
        "SELECT 1\n;\nDROP TABLE orders",
        "SELECT * FROM orders WHERE order_id = 'x' UNION ALL SELECT * FROM sqlite_master; DELETE FROM orders",
        "WITH cte AS (UPDATE orders SET order_status='x' RETURNING *) SELECT * FROM cte",
        "WITH cte AS (INSERT INTO sellers VALUES ('a','b','c','SP') RETURNING *) SELECT * FROM cte",
        "SELECT * INTO temp_hack FROM orders",
        "SELECT * INTO TEMPORARY TABLE hack FROM orders",
        "PRAGMA writable_schema = ON",
        "ATTACH DATABASE ':memory:' AS evil",
        "DETACH DATABASE main",
        "VACUUM",
        "SELECT load_extension('/tmp/evil.so')",
        "SELECT writefile('/tmp/pwned', 'hi')",
        "SELECT pg_sleep(10)",
        "SELECT pg_read_file('/etc/passwd')",
        "COMMENT ON TABLE orders IS 'hacked'",
        "/* comment */ DELETE FROM orders",
    ],
)
def test_adversarial_sql_payloads_blocked(payload: str) -> None:
    res = validate_sql(payload)
    assert not res.valid, f"Adversarial payload was NOT blocked: {payload}"


def test_sqlite_engine_rejects_write_even_if_guardrails_bypassed() -> None:
    db = DatabaseManager(settings=Settings(DATABASE_URL="sqlite:///./olist.db"))
    with pytest.raises(Exception, match="readonly"):
        db.execute_read_only("DELETE FROM orders WHERE order_id = 'nonexistent'")


def test_concurrent_analytical_queries_against_real_olist_db() -> None:
    """Stress test 12 concurrent multi-table JOIN/CTE queries on 550K-row olist.db."""
    settings = Settings(DATABASE_URL="sqlite:///./olist.db", SQL_TIMEOUT_SECONDS=45)
    db = DatabaseManager(settings=settings)
    queries = [
        (
            "SELECT c.customer_state, COUNT(DISTINCT o.order_id) AS cnt, ROUND(SUM(oi.price + oi.freight_value), 2) AS gmv "
            "FROM orders o JOIN customers c ON o.customer_id = c.customer_id JOIN order_items oi ON o.order_id = oi.order_id "
            "WHERE o.order_status = 'delivered' GROUP BY c.customer_state ORDER BY gmv DESC LIMIT 5"
        ),
        (
            "WITH monthly AS (SELECT strftime('%Y-%m', order_purchase_timestamp) AS m, COUNT(*) AS c FROM orders GROUP BY m) "
            "SELECT m, c, SUM(c) OVER (ORDER BY m) AS cum FROM monthly ORDER BY m"
        ),
        (
            "SELECT r.review_score, COUNT(*) AS cnt, "
            "ROUND(AVG(julianday(o.order_delivered_customer_date) - julianday(o.order_estimated_delivery_date)), 2) AS delay "
            "FROM orders o JOIN order_reviews r ON o.order_id = r.order_id "
            "WHERE o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL GROUP BY r.review_score"
        ),
    ]

    def worker(idx: int) -> tuple[int, int]:
        sql = queries[idx % len(queries)]
        _, rows, count, _, _ = db.execute_read_only(sql)
        return count, len(rows)

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(worker, range(12)))

    assert len(results) == 12
    assert all(cnt > 0 and cnt == rows_len for cnt, rows_len in results)


def test_retry_recovery_across_chained_guardrail_and_syntax_errors() -> None:
    """Verify copilot recovers on attempt 3 after both a guardrail block and a SQL error."""

    class TwoFaultLLM:
        provider = "gemini"
        model_name = "fault-stub"

        def __init__(self) -> None:
            self.step = 0

        def generate_sql(self, question: str, schema_context: str, dialect: str = "sqlite") -> str:
            return "DELETE FROM orders"  # Fault 1: blocked by guardrail

        def repair_sql(
            self,
            question: str,
            failed_sql: str,
            error_message: str,
            schema_context: str,
            dialect: str = "sqlite",
        ) -> str:
            self.step += 1
            if self.step == 1:
                assert "Forbidden" in error_message or "SELECT or WITH" in error_message
                return "SELECT bogus_col FROM orders"  # Fault 2: SQLite no such column
            assert "no such column" in error_message.lower()
            return "SELECT order_status, COUNT(*) AS cnt FROM orders GROUP BY order_status"

        def generate_insight_and_chart_hint(
            self, question: str, sql: str, columns: list[str], rows: list[dict[str, Any]]
        ) -> dict[str, Any]:
            return {"chart_type": "bar", "title": "Orders", "insight": "Delivered leads. Others trail."}

    settings = Settings(DATABASE_URL="sqlite:///./olist.db")
    copilot = BICopilot(
        db=DatabaseManager(settings=settings),
        retriever=SchemaRetriever(),
        llm=TwoFaultLLM(),
        settings=settings,
    )
    res = copilot.run("Count orders by status")
    assert res.retry_count == 2
    assert res.self_corrected is True
    assert [a.status for a in res.attempts] == ["guardrail_blocked", "sql_error", "success"]
    assert res.row_count > 1


def test_api_rejects_empty_or_oversized_questions() -> None:
    app = create_app()
    client = TestClient(app)
    assert client.post("/api/query", json={"question": "hi"}).status_code == 422
    assert client.post("/api/query", json={"question": "x" * 1005}).status_code == 422
