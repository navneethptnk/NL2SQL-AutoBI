"""Unified LLM client supporting Google GenAI SDK and OpenAI SDK."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from backend.config import Settings, get_settings


class LLMClientError(RuntimeError):
    """Raised when the configured LLM provider is unavailable or errors out."""


class LLMClient:
    """Thin abstraction over google-genai and openai SDKs."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.provider: Literal["gemini", "openai"] = self.settings.llm_provider
        self._gemini_client: Any = None
        self._openai_client: Any = None

    @property
    def model_name(self) -> str:
        if self.provider == "openai":
            return self.settings.openai_model
        return self.settings.gemini_model

    def _get_gemini(self) -> Any:
        if self._gemini_client is None:
            if not self.settings.gemini_api_key:
                raise LLMClientError("GEMINI_API_KEY is not configured in environment.")
            from google import genai
            from google.genai import types

            self._gemini_client = genai.Client(
                api_key=self.settings.gemini_api_key,
                http_options=types.HttpOptions(timeout=30000),
            )
        return self._gemini_client

    def _get_openai(self) -> Any:
        if self._openai_client is None:
            if not self.settings.openai_api_key:
                raise LLMClientError("OPENAI_API_KEY is not configured in environment.")
            from openai import OpenAI

            self._openai_client = OpenAI(api_key=self.settings.openai_api_key)
        return self._openai_client

    def complete(self, system_prompt: str, user_prompt: str, temperature: float = 0.0) -> str:
        """Execute a synchronous text completion against the configured provider."""
        if self.provider == "openai":
            client = self._get_openai()
            resp = client.chat.completions.create(
                model=self.settings.openai_model,
                temperature=temperature,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            )
            return (resp.choices[0].message.content or "").strip()

        client = self._get_gemini()
        from google.genai import types

        resp = client.models.generate_content(
            model=self.settings.gemini_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=temperature,
            ),
        )
        return (resp.text or "").strip()

    @staticmethod
    def extract_sql(raw_output: str) -> str:
        """Strip markdown fences or stray prose and return clean SQL."""
        text = raw_output.strip()
        fence_match = re.search(r"```(?:sql)?\s*(.*?)```", text, flags=re.IGNORECASE | re.DOTALL)
        if fence_match:
            text = fence_match.group(1).strip()
        # Strip leading 'sql:' prefix if present
        text = re.sub(r"^sql\s*:\s*", "", text, flags=re.IGNORECASE).strip()
        return text

    def generate_sql(
        self,
        question: str,
        schema_context: str,
        dialect: Literal["sqlite", "postgresql"] = "sqlite",
    ) -> str:
        dialect_notes = (
            "Target SQL dialect: SQLite. Use strftime('%Y-%m', col) for monthly grouping, "
            "julianday(a) - julianday(b) for day differences, and CAST(... AS REAL) or * 1.0 to avoid integer division."
            if dialect == "sqlite"
            else "Target SQL dialect: PostgreSQL. Use TO_CHAR(col, 'YYYY-MM') or DATE_TRUNC('month', col) for monthly grouping, "
            "EXTRACT(EPOCH FROM (a - b)) / 86400.0 for day differences, and ::numeric / NULLIF(..., 0)."
        )

        system_prompt = (
            "You are a Senior Analytics Engineer writing production SQL for the Olist Brazilian E-Commerce database.\n"
            "Rules:\n"
            "1. Output ONLY a single valid read-only SQL query starting with SELECT or WITH. No markdown, no explanations.\n"
            "2. Use ONLY the tables and columns provided in the schema context.\n"
            "3. Never join two 1-to-many child tables (order_items, order_payments, order_reviews) directly without pre-aggregating each CTE to the exact join/output grain (e.g., order_id or seller_id) first.\n"
            "4. Use clean, descriptive snake_case column aliases (e.g., total_gmv, order_count, avg_review_score).\n"
            "5. Round floating-point metrics cleanly with ROUND(..., 2) and guard divisors with NULLIF(..., 0).\n"
            f"6. {dialect_notes}"
        )

        user_prompt = f"{schema_context}\n\n### USER QUESTION\n{question}\n\nReturn ONLY the SQL query:"
        raw = self.complete(system_prompt, user_prompt, temperature=0.0)
        return self.extract_sql(raw)

    def repair_sql(
        self,
        question: str,
        failed_sql: str,
        error_message: str,
        schema_context: str,
        dialect: Literal["sqlite", "postgresql"] = "sqlite",
    ) -> str:
        system_prompt = (
            f"You are a Senior Analytics Engineer fixing a broken {dialect.upper()} query.\n"
            "Analyze the exact database/validation error and return ONLY the corrected single read-only SQL query "
            "(starting with SELECT or WITH). No markdown fences, no commentary."
        )
        user_prompt = (
            f"{schema_context}\n\n"
            f"### ORIGINAL QUESTION\n{question}\n\n"
            f"### FAILED SQL\n{failed_sql}\n\n"
            f"### EXACT ERROR\n{error_message}\n\n"
            "Return ONLY the corrected SQL query:"
        )
        raw = self.complete(system_prompt, user_prompt, temperature=0.0)
        return self.extract_sql(raw)

    def generate_insight_and_chart_hint(
        self,
        question: str,
        sql: str,
        columns: list[str],
        rows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Generate a 2-sentence executive insight and optional chart metadata JSON."""
        sample_rows = rows[:20]
        system_prompt = (
            "You are a Principal BI Analyst. Given a business question, SQL query, and result rows, "
            "return valid JSON with keys:\n"
            '- "chart_type": one of "bar", "line", "pie", "table"\n'
            '- "title": short crisp chart title (max 8 words)\n'
            '- "insight": EXACTLY 2 concise executive sentences citing specific numbers from the returned data.\n'
            "Output ONLY raw JSON without markdown fences."
        )
        user_prompt = (
            f"Question: {question}\n"
            f"Columns: {columns}\n"
            f"Row count returned: {len(rows)}\n"
            f"Top rows (JSON): {json.dumps(sample_rows, ensure_ascii=False)}\n"
            f"SQL: {sql}"
        )
        raw = self.complete(system_prompt, user_prompt, temperature=0.1)
        cleaned = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.IGNORECASE | re.MULTILINE).strip()
        return json.loads(cleaned)
