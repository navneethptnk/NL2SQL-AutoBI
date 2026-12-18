"""Schema-Aware RAG with dynamic SQLAlchemy auto-introspection and optional curated overlay."""

from __future__ import annotations

import json
import re
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import inspect
from sqlalchemy.engine import Engine

REGISTRY_PATH = Path(__file__).resolve().parent / "schema_registry.json"

DEFAULT_GENERAL_RULES: list[str] = [
    "Use ONLY tables and columns present in the retrieved schema context.",
    "Guard all divisions with NULLIF(..., 0) and multiply integer numerators by 1.0 or 100.0 in SQLite to avoid integer division.",
    "When joining two 1-to-many child tables, pre-aggregate at the join key grain in separate CTEs to avoid row fan-out.",
    "Only query with SELECT or WITH (CTE). Include a reasonable LIMIT (e.g., 50 or 100) for row-level listings.",
]


@dataclass
class RetrievedSchemaContext:
    tables: list[dict[str, Any]]
    table_names: list[str]
    matched_metrics: list[str]
    prompt_context: str


class SchemaRetriever:
    """Retrieves relevant tables, join paths, and metric definitions per query."""

    def __init__(
        self,
        registry_path: Path | None = None,
        registry_data: dict[str, Any] | None = None,
        join_adjacency: dict[str, set[str]] | None = None,
        is_curated_olist: bool = True,
    ) -> None:
        self.registry_path = registry_path or REGISTRY_PATH
        if registry_data is not None:
            self.registry = registry_data
        else:
            with open(self.registry_path, encoding="utf-8") as f:
                self.registry = json.load(f)

        self.is_curated_olist = is_curated_olist
        self.tables_by_name: dict[str, dict[str, Any]] = {
            t["name"]: t for t in self.registry.get("tables", [])
        }
        self.join_adjacency: dict[str, set[str]] = (
            join_adjacency
            if join_adjacency is not None
            else self._build_adjacency(self.registry)
        )

    @classmethod
    def from_engine(
        cls,
        engine: Engine,
        schema: str | None = None,
        dataset_name: str | None = None,
        registry_path: Path | None = None,
    ) -> SchemaRetriever:
        """Auto-introspect an active SQLite or PostgreSQL database via SQLAlchemy."""
        path = registry_path or REGISTRY_PATH
        curated: dict[str, Any] = {}
        if path.exists():
            with open(path, encoding="utf-8") as f:
                curated = json.load(f)
        curated_tables = {t["name"]: t for t in curated.get("tables", [])}

        inspector = inspect(engine)
        table_names = sorted(inspector.get_table_names(schema=schema))

        # Detect if the active database matches the curated Olist schema
        olist_expected = set(curated_tables.keys())
        if olist_expected and olist_expected.issubset(set(table_names)) and schema is None:
            return cls(registry_path=path, registry_data=curated, is_curated_olist=True)

        introspected_tables: list[dict[str, Any]] = []
        join_graph: list[str] = []
        adjacency: dict[str, set[str]] = defaultdict(set)
        id_columns_by_col: dict[str, list[str]] = defaultdict(list)

        for tbl in table_names:
            cols_meta = inspector.get_columns(tbl, schema=schema)
            pk_info = inspector.get_pk_constraint(tbl, schema=schema) or {}
            pk_cols = list(pk_info.get("constrained_columns") or [])
            fks = inspector.get_foreign_keys(tbl, schema=schema) or []

            fk_entries: list[dict[str, str]] = []
            for fk in fks:
                ref_table = fk.get("referred_table")
                local_cols = fk.get("constrained_columns") or []
                ref_cols = fk.get("referred_columns") or []
                if ref_table and local_cols and ref_cols:
                    fk_entries.append(
                        {"column": local_cols[0], "references": f"{ref_table}.{ref_cols[0]}"}
                    )
                    edge = f"{tbl}.{local_cols[0]} = {ref_table}.{ref_cols[0]}"
                    if edge not in join_graph:
                        join_graph.append(edge)
                    adjacency[tbl].add(ref_table)
                    adjacency[ref_table].add(tbl)

            col_entries: list[dict[str, str]] = []
            keywords: set[str] = set(re.findall(r"[a-z0-9]+", tbl.lower()))
            for col in cols_meta:
                cname = col["name"]
                ctype = str(col["type"]).upper()
                col_entries.append(
                    {
                        "name": cname,
                        "type": ctype,
                        "description": f"Column {cname} of type {ctype}",
                    }
                )
                keywords.update(re.findall(r"[a-z0-9]+", cname.lower()))
                if cname.lower().endswith("_id") or cname.lower() == "id":
                    id_columns_by_col[cname.lower()].append(tbl)

            introspected_tables.append(
                {
                    "name": tbl,
                    "description": f"Introspected table `{tbl}` with {len(col_entries)} columns.",
                    "grain": f"1 row per ({', '.join(pk_cols)})" if pk_cols else f"Rows of {tbl}",
                    "primary_key": pk_cols or ([col_entries[0]["name"]] if col_entries else []),
                    "foreign_keys": fk_entries,
                    "columns": col_entries,
                    "keywords": sorted(keywords),
                }
            )

        # Infer join edges across uploaded CSV tables that share *_id columns
        if not join_graph and len(table_names) > 1:
            for col_lower, owners in id_columns_by_col.items():
                if len(owners) >= 2:
                    anchor = owners[0]
                    for other in owners[1:]:
                        edge = f"{anchor}.{col_lower} = {other}.{col_lower} (inferred shared key)"
                        join_graph.append(edge)
                        adjacency[anchor].add(other)
                        adjacency[other].add(anchor)

        registry_data = {
            "dataset": dataset_name or "Custom Introspected Dataset",
            "tables": introspected_tables,
            "join_graph": join_graph,
            "business_metrics": [],
            "critical_analytical_rules": DEFAULT_GENERAL_RULES,
        }
        return cls(
            registry_path=path,
            registry_data=registry_data,
            join_adjacency=dict(adjacency),
            is_curated_olist=False,
        )

    @staticmethod
    def _build_adjacency(registry: dict[str, Any]) -> dict[str, set[str]]:
        adj: dict[str, set[str]] = defaultdict(set)
        for edge in registry.get("join_graph", []):
            matches = re.findall(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\.[a-zA-Z_][a-zA-Z0-9_]*", edge)
            if len(matches) >= 2:
                a, b = matches[0], matches[1]
                adj[a].add(b)
                adj[b].add(a)
        return dict(adj)

    @staticmethod
    def _tokenize(text: str) -> set[str]:
        tokens = set(re.findall(r"[a-z0-9_]+", text.lower()))
        normalized = set(tokens)
        for tok in tokens:
            if len(tok) > 3 and tok.endswith("s"):
                normalized.add(tok[:-1])
        return normalized

    def _shortest_path(self, start: str, target: str) -> list[str]:
        if start == target:
            return [start]
        queue: deque[list[str]] = deque([[start]])
        visited = {start}
        while queue:
            path = queue.popleft()
            node = path[-1]
            for neighbor in self.join_adjacency.get(node, set()):
                if neighbor == target:
                    return path + [neighbor]
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(path + [neighbor])
        return []

    def _close_join_graph(self, selected: list[str]) -> list[str]:
        """Include intermediate bridge tables so selected tables form a connected join subgraph."""
        if len(selected) <= 1:
            return selected
        closed = list(selected)
        anchor = closed[0]
        for target in selected[1:]:
            path = self._shortest_path(anchor, target)
            for node in path:
                if node not in closed:
                    closed.append(node)
        return closed

    def retrieve(self, question: str, top_k: int = 5) -> RetrievedSchemaContext:
        if not self.tables_by_name:
            return RetrievedSchemaContext(
                tables=[],
                table_names=[],
                matched_metrics=[],
                prompt_context="No tables found in the active database.",
            )

        q_lower = question.lower()
        q_tokens = self._tokenize(question)

        table_scores: dict[str, float] = {name: 0.0 for name in self.tables_by_name}
        matched_metrics: list[dict[str, Any]] = []

        # 1. Score business metrics & boost their required tables
        for metric in self.registry.get("business_metrics", []):
            metric_score = 0.0
            for kw in metric.get("keywords", []):
                if kw in q_lower:
                    metric_score += 3.0
            name_tokens = self._tokenize(metric["name"])
            metric_score += len(q_tokens & name_tokens) * 1.5
            if metric_score >= 2.5:
                matched_metrics.append(metric)
                for req_tbl in metric.get("required_tables", []):
                    if req_tbl in table_scores:
                        table_scores[req_tbl] += 4.0

        # 2. Score each table from keywords, name, columns, and description
        for name, tbl in self.tables_by_name.items():
            score = table_scores[name]
            if name.lower() in q_lower or name.lower().rstrip("s") in q_tokens:
                score += 5.0

            for kw in tbl.get("keywords", []):
                if " " in kw:
                    if kw in q_lower:
                        score += 3.0
                elif kw in q_tokens:
                    score += 2.5

            for col in tbl.get("columns", []):
                col_tokens = self._tokenize(col["name"].replace("_", " ") + " " + col["description"])
                overlap = q_tokens & col_tokens
                if overlap:
                    score += min(len(overlap) * 0.8, 2.4)

            table_scores[name] = score

        # For compact custom datasets (<= 5 tables), include all tables if scores are low
        ranked = sorted(table_scores.items(), key=lambda x: x[1], reverse=True)
        selected = [name for name, sc in ranked if sc > 0][:top_k]
        if not selected:
            selected = list(self.tables_by_name.keys())[:top_k]

        if (
            self.is_curated_olist
            and "products" in selected
            and "product_category_name_translation" in self.tables_by_name
            and "product_category_name_translation" not in selected
        ):
            selected.append("product_category_name_translation")

        closed_names = self._close_join_graph(selected)
        selected_tables = [self.tables_by_name[n] for n in closed_names if n in self.tables_by_name]

        prompt_context = self._format_context(selected_tables, matched_metrics)
        return RetrievedSchemaContext(
            tables=selected_tables,
            table_names=[t["name"] for t in selected_tables],
            matched_metrics=[m["name"] for m in matched_metrics],
            prompt_context=prompt_context,
        )

    def suggest_example_questions(self) -> list[dict[str, str]]:
        """Generate up to 5 tailored example questions for custom introspected datasets."""
        if not self.tables_by_name:
            return []

        suggestions: list[dict[str, str]] = []
        tables = list(self.tables_by_name.values())
        primary = tables[0]
        p_name = primary["name"]
        cols = primary.get("columns", [])

        numeric_cols = [
            c["name"]
            for c in cols
            if any(t in c["type"] for t in ("INT", "FLOAT", "REAL", "DOUBLE", "NUMERIC", "DECIMAL"))
            and not c["name"].lower().endswith("_id")
            and c["name"].lower() != "id"
        ]
        text_cols = [
            c["name"]
            for c in cols
            if any(t in c["type"] for t in ("CHAR", "TEXT", "VARCHAR", "STRING"))
            and not c["name"].lower().endswith("_id")
        ]
        date_cols = [
            c["name"]
            for c in cols
            if any(t in c["type"] for t in ("DATE", "TIME"))
            or any(h in c["name"].lower() for h in ("date", "time", "created", "month", "year"))
        ]

        suggestions.append(
            {
                "id": "dyn-1",
                "title": f"{p_name.replace('_', ' ').title()} Count",
                "question": f"How many total rows are in {p_name}?",
                "category": "Overview",
            }
        )
        if text_cols and numeric_cols:
            suggestions.append(
                {
                    "id": "dyn-2",
                    "title": f"Top {text_cols[0].replace('_', ' ').title()}",
                    "question": f"Show the top 10 {text_cols[0]} values in {p_name} by total {numeric_cols[0]}.",
                    "category": "Breakdown",
                }
            )
        if text_cols:
            suggestions.append(
                {
                    "id": "dyn-3",
                    "title": f"Distribution by {text_cols[0].replace('_', ' ').title()}",
                    "question": f"What is the row count distribution across {text_cols[0]} in {p_name} (top 10)?",
                    "category": "Distribution",
                }
            )
        if date_cols and numeric_cols:
            suggestions.append(
                {
                    "id": "dyn-4",
                    "title": "Monthly Trend",
                    "question": f"Show the monthly trend of row count and total {numeric_cols[0]} by {date_cols[0]} in {p_name}.",
                    "category": "Trend",
                }
            )
        if numeric_cols:
            suggestions.append(
                {
                    "id": "dyn-5",
                    "title": f"Summary of {numeric_cols[0].replace('_', ' ').title()}",
                    "question": f"What are the minimum, average, and maximum values of {numeric_cols[0]} in {p_name}?",
                    "category": "Metrics",
                }
            )
        return suggestions[:5]

    def _format_context(
        self,
        tables: list[dict[str, Any]],
        matched_metrics: list[dict[str, Any]],
    ) -> str:
        selected_set = {t["name"] for t in tables}
        lines: list[str] = ["### RETRIEVED TABLES & COLUMNS"]
        for tbl in tables:
            pk = ", ".join(tbl.get("primary_key") or []) or "none"
            lines.append(f"- Table `{tbl['name']}` (Grain: {tbl['grain']} | PK: {pk})")
            lines.append(f"  Description: {tbl['description']}")
            for col in tbl["columns"]:
                lines.append(f"    - {col['name']} ({col['type']}): {col['description']}")

        relevant_joins = [
            edge
            for edge in self.registry.get("join_graph", [])
            if sum(1 for t in selected_set if f"{t}." in edge) >= 2
        ]
        if relevant_joins:
            lines.append("\n### RELEVANT JOIN PATHS")
            for j in relevant_joins:
                lines.append(f"- {j}")

        if matched_metrics:
            lines.append("\n### MATCHED BUSINESS METRIC DEFINITIONS")
            for m in matched_metrics:
                sql_hint = m.get("sql_pattern") or m.get("sql_pattern_sqlite", "")
                lines.append(f"- {m['name']}: {m['definition']} (Pattern: `{sql_hint}`)")

        lines.append("\n### CRITICAL ANALYTICAL RULES")
        for rule in self.registry.get("critical_analytical_rules", []):
            lines.append(f"- {rule}")

        return "\n".join(lines)

    def get_public_registry(self) -> dict[str, Any]:
        return self.registry
