"""Pydantic request and response models for the BI Copilot API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=1000)
    max_rows: int | None = Field(default=None, ge=1, le=2000)


class ChartSeries(BaseModel):
    key: str
    label: str
    color: str | None = None


class ChartConfig(BaseModel):
    chart_type: Literal["bar", "line", "pie", "table"]
    title: str
    x_key: str | None = None
    y_keys: list[str] = Field(default_factory=list)
    series: list[ChartSeries] = Field(default_factory=list)
    reason: str = ""


class ExecutionAttempt(BaseModel):
    attempt: int
    sql: str
    status: Literal["success", "guardrail_blocked", "sql_error"]
    error: str | None = None


class QueryResponse(BaseModel):
    question: str
    sql: str
    dialect: Literal["sqlite", "postgresql"]
    retrieved_tables: list[str]
    matched_metrics: list[str]
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool = False
    chart: ChartConfig
    insight: str
    retry_count: int
    self_corrected: bool
    attempts: list[ExecutionAttempt]
    latency_ms: dict[str, float]


class HealthResponse(BaseModel):
    status: str
    dialect: str
    llm_provider: str
    model: str
    database_ready: bool
    dataset_name: str = "Olist E-Commerce (Default)"
    is_custom_dataset: bool = False
    storage_backend: str = "sqlite"
    table_counts: dict[str, int] = Field(default_factory=dict)


class ExampleQuestion(BaseModel):
    id: str
    title: str
    question: str
    category: str


class DatasetStatusResponse(BaseModel):
    dataset_name: str
    is_custom_dataset: bool
    storage_backend: Literal["sqlite", "supabase_postgres"]
    dialect: Literal["sqlite", "postgresql"]
    pg_schema: str | None = None
    uploaded_at: str | None = None
    scrapped_previous: bool = False
    table_counts: dict[str, int] = Field(default_factory=dict)
    total_rows: int = 0
