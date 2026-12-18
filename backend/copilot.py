"""Core NL2SQL & Automated BI Copilot orchestrator with schema RAG, guardrails, and auto-retry."""

from __future__ import annotations

import re
import time
from typing import Any

from backend.config import Settings, get_settings
from backend.database import DatabaseManager
from backend.guardrails import validate_sql
from backend.llm_client import LLMClient
from backend.models import ChartConfig, ChartSeries, ExecutionAttempt, QueryResponse
from backend.schema_rag import SchemaRetriever

SERIES_PALETTE = ["#38bdf8", "#818cf8", "#34d399", "#fbbf24", "#f472b6"]
TIME_COLUMN_HINTS = ("month", "date", "year", "week", "day", "period", "quarter")


def _is_numeric(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _looks_like_time_series(col_name: str, rows: list[dict[str, Any]]) -> bool:
    lower = col_name.lower()
    if any(h in lower for h in TIME_COLUMN_HINTS):
        return True
    sample_vals = [str(r.get(col_name, "")) for r in rows[:5] if r.get(col_name) is not None]
    return bool(sample_vals) and all(
        re.match(r"^\d{4}(-\d{2})?(-\d{2})?$", v) for v in sample_vals
    )


def recommend_chart(
    question: str,
    columns: list[str],
    rows: list[dict[str, Any]],
    llm_hint: dict[str, Any] | None = None,
) -> ChartConfig:
    """Deterministically select the optimal visualization based on result shape, refined with LLM title."""
    title = (llm_hint or {}).get("title") or question[:60].rstrip("?")
    if not rows or not columns:
        return ChartConfig(
            chart_type="table",
            title=title,
            reason="Empty result set; displaying tabular view.",
        )

    if len(rows) == 1:
        return ChartConfig(
            chart_type="table",
            title=title,
            reason="Single-row summary metric result is clearest in tabular KPI format.",
        )

    numeric_cols = [
        c for c in columns if any(_is_numeric(r.get(c)) for r in rows[:10])
    ]
    categorical_cols = [c for c in columns if c not in numeric_cols]

    if not numeric_cols:
        return ChartConfig(
            chart_type="table",
            title=title,
            reason="No numeric measure columns detected; displaying table.",
        )

    dimension_suffixes = ("_score", "_id", "_year", "_month", "_quarter", "_rank", "installments")
    if categorical_cols:
        x_col = categorical_cols[0]
    else:
        discrete_dims = [
            c for c in columns if c.lower().endswith(dimension_suffixes) or c.lower() in TIME_COLUMN_HINTS
        ]
        x_col = discrete_dims[0] if discrete_dims else columns[0]
    y_cols = [c for c in numeric_cols if c != x_col][:4]
    if not y_cols:
        y_cols = numeric_cols[:1]

    series = [
        ChartSeries(
            key=col,
            label=col.replace("_", " ").title(),
            color=SERIES_PALETTE[idx % len(SERIES_PALETTE)],
        )
        for idx, col in enumerate(y_cols)
    ]

    # Decide between line, pie, bar, or table
    if _looks_like_time_series(x_col, rows) and len(rows) >= 3:
        return ChartConfig(
            chart_type="line",
            title=title,
            x_key=x_col,
            y_keys=y_cols,
            series=series,
            reason="Time-series dimension detected; selected line chart for trend visibility.",
        )

    q_lower = question.lower()
    wants_share = any(w in q_lower for w in ("share", "distribution", "breakdown", "proportion", "percentage"))
    if len(y_cols) == 1 and 2 <= len(rows) <= 7 and (wants_share or (llm_hint or {}).get("chart_type") == "pie"):
        # Pie charts require non-negative values
        if all((r.get(y_cols[0]) or 0) >= 0 for r in rows):
            return ChartConfig(
                chart_type="pie",
                title=title,
                x_key=x_col,
                y_keys=y_cols,
                series=series,
                reason="Low-cardinality categorical breakdown (<=7 slices) suits a pie chart.",
            )

    if len(rows) <= 30 and x_col:
        return ChartConfig(
            chart_type="bar",
            title=title,
            x_key=x_col,
            y_keys=y_cols,
            series=series,
            reason="Categorical comparison across discrete groups suits a bar chart.",
        )

    return ChartConfig(
        chart_type="table",
        title=title,
        x_key=x_col,
        y_keys=y_cols,
        series=series,
        reason="High-cardinality result (>30 rows) defaults to interactive table.",
    )


def _fallback_insight(question: str, columns: list[str], rows: list[dict[str, Any]]) -> str:
    """Deterministic 2-sentence executive summary fallback if LLM insight call fails."""
    if not rows:
        return (
            f"No records matched the query for '{question}'. "
            "Consider broadening the filter criteria or checking date boundaries."
        )
    first = rows[0]
    if len(rows) == 1:
        summary_parts = [f"{k.replace('_', ' ')}: {v}" for k, v in list(first.items())[:3]]
        return (
            f"The analysis returned a single consolidated record with {', '.join(summary_parts)}. "
            "This provides a direct baseline KPI for the requested business scope."
        )
    lead_dim = columns[0]
    lead_metric = columns[1] if len(columns) > 1 else columns[0]
    return (
        f"The query returned {len(rows)} rows, led by {first.get(lead_dim)} "
        f"with {lead_metric.replace('_', ' ')} = {first.get(lead_metric)}. "
        "Review the chart and table below to compare performance across the remaining segments."
    )


class BICopilot:
    """End-to-end NL2SQL + Automated BI pipeline."""

    def __init__(
        self,
        db: DatabaseManager | None = None,
        retriever: SchemaRetriever | None = None,
        llm: LLMClient | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.db = db or DatabaseManager(settings=self.settings)
        self.retriever = retriever or SchemaRetriever()
        self.llm = llm or LLMClient(settings=self.settings)

    def run(
        self,
        question: str,
        max_rows: int | None = None,
        include_insight: bool = True,
    ) -> QueryResponse:
        t_start = time.perf_counter()

        # 1. Schema-Aware RAG
        t_rag0 = time.perf_counter()
        ctx = self.retriever.retrieve(question)
        rag_ms = round((time.perf_counter() - t_rag0) * 1000.0, 2)

        # 2. Initial SQL Generation + Guardrail + Execution with Auto-Retry Loop (max 2 retries)
        t_sql0 = time.perf_counter()
        sql = self.llm.generate_sql(
            question=question,
            schema_context=ctx.prompt_context,
            dialect=self.db.dialect,
        )
        llm_sql_ms = round((time.perf_counter() - t_sql0) * 1000.0, 2)

        attempts: list[ExecutionAttempt] = []
        columns: list[str] = []
        rows: list[dict[str, Any]] = []
        row_count = 0
        truncated = False
        db_ms = 0.0
        final_sql = sql

        max_retries = self.settings.max_retry_attempts
        succeeded = False
        last_error = ""

        for attempt_idx in range(max_retries + 1):
            validation = validate_sql(sql)
            if not validation.valid:
                last_error = validation.error or "SQL validation failed."
                attempts.append(
                    ExecutionAttempt(
                        attempt=attempt_idx + 1,
                        sql=sql,
                        status="guardrail_blocked",
                        error=last_error,
                    )
                )
            else:
                cleaned_sql = validation.cleaned_sql
                try:
                    columns, rows, row_count, truncated, exec_ms = self.db.execute_read_only(
                        cleaned_sql,
                        max_rows=max_rows,
                    )
                    db_ms += exec_ms
                    final_sql = cleaned_sql
                    attempts.append(
                        ExecutionAttempt(
                            attempt=attempt_idx + 1,
                            sql=cleaned_sql,
                            status="success",
                        )
                    )
                    succeeded = True
                    break
                except Exception as exc:
                    last_error = str(exc).strip()
                    attempts.append(
                        ExecutionAttempt(
                            attempt=attempt_idx + 1,
                            sql=cleaned_sql,
                            status="sql_error",
                            error=last_error,
                        )
                    )

            # Retry if budget remains
            if attempt_idx < max_retries:
                t_repair0 = time.perf_counter()
                sql = self.llm.repair_sql(
                    question=question,
                    failed_sql=sql,
                    error_message=last_error,
                    schema_context=ctx.prompt_context,
                    dialect=self.db.dialect,
                )
                llm_sql_ms = round(llm_sql_ms + (time.perf_counter() - t_repair0) * 1000.0, 2)

        if not succeeded:
            raise RuntimeError(
                f"Query failed after {len(attempts)} attempts. Last error: {last_error}"
            )

        retry_count = len(attempts) - 1
        self_corrected = retry_count > 0

        # 3. Chart selection & 2-sentence Executive Insight
        t_ins0 = time.perf_counter()
        llm_hint: dict[str, Any] | None = None
        insight = ""
        if include_insight:
            try:
                llm_hint = self.llm.generate_insight_and_chart_hint(
                    question=question,
                    sql=final_sql,
                    columns=columns,
                    rows=rows,
                )
                insight = str(llm_hint.get("insight", "")).replace("**", "").strip()
            except Exception:
                llm_hint = None

        if not insight:
            insight = _fallback_insight(question, columns, rows)

        chart = recommend_chart(question, columns, rows, llm_hint=llm_hint)
        insight_ms = round((time.perf_counter() - t_ins0) * 1000.0, 2)
        total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)

        return QueryResponse(
            question=question,
            sql=final_sql,
            dialect=self.db.dialect,
            retrieved_tables=ctx.table_names,
            matched_metrics=ctx.matched_metrics,
            columns=columns,
            rows=rows,
            row_count=row_count,
            truncated=truncated,
            chart=chart,
            insight=insight,
            retry_count=retry_count,
            self_corrected=self_corrected,
            attempts=attempts,
            latency_ms={
                "total_ms": total_ms,
                "rag_ms": rag_ms,
                "llm_sql_ms": llm_sql_ms,
                "db_ms": round(db_ms, 2),
                "insight_ms": insight_ms,
            },
        )
