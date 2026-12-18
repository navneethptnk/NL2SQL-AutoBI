"""Integration tests for BICopilot, auto-retry self-correction, chart selection, and FastAPI."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.copilot import BICopilot, recommend_chart
from backend.database import DatabaseManager
from backend.main import create_app
from backend.schema_rag import SchemaRetriever


class StubLLM:
    """Deterministic LLM stub for testing copilot orchestration and retry loop."""

    provider = "gemini"
    model_name = "stub-model"

    def __init__(self, initial_sql: str, repaired_sql: list[str] | None = None) -> None:
        self.initial_sql = initial_sql
        self.repaired_sql = list(repaired_sql or [])
        self.repair_calls: list[str] = []

    def generate_sql(self, question: str, schema_context: str, dialect: str = "sqlite") -> str:
        return self.initial_sql

    def repair_sql(
        self,
        question: str,
        failed_sql: str,
        error_message: str,
        schema_context: str,
        dialect: str = "sqlite",
    ) -> str:
        self.repair_calls.append(error_message)
        if self.repaired_sql:
            return self.repaired_sql.pop(0)
        return failed_sql

    def generate_insight_and_chart_hint(
        self,
        question: str,
        sql: str,
        columns: list[str],
        rows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return {
            "chart_type": "bar",
            "title": "Order Status Breakdown",
            "insight": (
                "Delivered orders represent the vast majority of marketplace volume. "
                "Canceled orders remain a small fraction of total transactions."
            ),
        }


def test_copilot_executes_valid_sql_without_retry() -> None:
    settings = Settings(DATABASE_URL="sqlite:///./olist.db")
    db = DatabaseManager(settings=settings)
    llm = StubLLM(
        initial_sql="SELECT order_status, COUNT(*) AS order_count FROM orders GROUP BY order_status ORDER BY order_count DESC"
    )
    copilot = BICopilot(db=db, retriever=SchemaRetriever(), llm=llm, settings=settings)

    res = copilot.run("Count orders by status")
    assert res.retry_count == 0
    assert res.self_corrected is False
    assert res.row_count > 1
    assert res.chart.chart_type in ("bar", "pie")
    assert "Delivered orders" in res.insight


def test_copilot_auto_retries_and_self_corrects_sql_error() -> None:
    settings = Settings(DATABASE_URL="sqlite:///./olist.db")
    db = DatabaseManager(settings=settings)
    llm = StubLLM(
        initial_sql="SELECT nonexistent_column FROM orders LIMIT 5",
        repaired_sql=["SELECT order_status, COUNT(*) AS cnt FROM orders GROUP BY order_status"],
    )
    copilot = BICopilot(db=db, retriever=SchemaRetriever(), llm=llm, settings=settings)

    res = copilot.run("Count orders by status")
    assert res.retry_count == 1
    assert res.self_corrected is True
    assert len(llm.repair_calls) == 1
    assert "nonexistent_column" in llm.repair_calls[0]
    assert res.attempts[0].status == "sql_error"
    assert res.attempts[1].status == "success"


def test_copilot_exhausts_max_retries_and_raises() -> None:
    settings = Settings(DATABASE_URL="sqlite:///./olist.db")
    db = DatabaseManager(settings=settings)
    llm = StubLLM(
        initial_sql="DROP TABLE orders",
        repaired_sql=["DELETE FROM orders", "SELECT bad_col FROM orders"],
    )
    copilot = BICopilot(db=db, retriever=SchemaRetriever(), llm=llm, settings=settings)

    with pytest.raises(RuntimeError, match="failed after 3 attempts"):
        copilot.run("Drop orders")


def test_chart_recommendation_selects_line_for_monthly_series() -> None:
    rows = [
        {"order_month": "2018-01", "gmv": 100.0},
        {"order_month": "2018-02", "gmv": 120.0},
        {"order_month": "2018-03", "gmv": 140.0},
    ]
    cfg = recommend_chart("Monthly GMV trend", ["order_month", "gmv"], rows)
    assert cfg.chart_type == "line"
    assert cfg.x_key == "order_month"
    assert cfg.y_keys == ["gmv"]


def test_chart_recommendation_selects_pie_for_share_breakdown() -> None:
    rows = [
        {"payment_type": "credit_card", "total": 1000.0},
        {"payment_type": "boleto", "total": 300.0},
        {"payment_type": "voucher", "total": 80.0},
    ]
    cfg = recommend_chart("Share of payment value by payment type", ["payment_type", "total"], rows)
    assert cfg.chart_type == "pie"


def test_chart_recommendation_handles_numeric_dimension_not_first_column() -> None:
    rows = [
        {"avg_delay": -12.5, "review_score": 5},
        {"avg_delay": -8.1, "review_score": 4},
        {"avg_delay": -3.4, "review_score": 1},
    ]
    cfg = recommend_chart("Average delay by review score", ["avg_delay", "review_score"], rows)
    assert cfg.chart_type == "bar"
    assert cfg.x_key == "review_score"
    assert cfg.y_keys == ["avg_delay"]


def test_database_sqlite_progress_timeout_interrupts_runaway_query() -> None:
    short_settings = Settings(DATABASE_URL="sqlite:///./olist.db", SQL_TIMEOUT_SECONDS=1)
    db = DatabaseManager(settings=short_settings)
    # Recursive CTE generating millions of rows should be interrupted by SQLite progress handler
    runaway_sql = (
        "WITH RECURSIVE cnt(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM cnt WHERE x < 50000000) "
        "SELECT COUNT(*) FROM cnt"
    )
    with pytest.raises(Exception, match="interrupted"):
        db.execute_read_only(runaway_sql)


def test_fastapi_health_and_examples_endpoints() -> None:
    from unittest.mock import patch
    from backend.dataset_manager import DatasetLifecycleManager

    test_mgr = DatasetLifecycleManager(settings=Settings(DATABASE_URL="sqlite:///./olist.db"))
    app = create_app()
    with patch("backend.main.get_dataset_manager", return_value=test_mgr):
        client = TestClient(app)

        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["database_ready"] is True

        examples = client.get("/api/examples")
        assert examples.status_code == 200
        assert len(examples.json()) == 5
    test_mgr.db.dispose()
