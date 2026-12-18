"""30-Question NL2SQL Evaluation Suite (10 Easy, 10 Medium, 10 Hard).

Runs the BICopilot against 30 realistic Olist business questions, compares
execution results against ground-truth SQL queries, and generates eval/report.md
with Execution Accuracy %, Self-Correction Recovery Rate %, and Average Latency.
"""

from __future__ import annotations

import argparse
import math
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import get_settings
from backend.copilot import BICopilot
from backend.database import DatabaseManager
from backend.llm_client import LLMClient
from backend.schema_rag import SchemaRetriever


@dataclass(frozen=True)
class BenchmarkCase:
    id: str
    difficulty: str  # Easy | Medium | Hard
    question: str
    ground_truth_sql: str
    ordered: bool = True


BENCHMARK_CASES: list[BenchmarkCase] = [
    # --- 10 EASY ---
    BenchmarkCase(
        id="E01",
        difficulty="Easy",
        question="How many total orders are in the orders table?",
        ground_truth_sql="SELECT COUNT(*) AS total_orders FROM orders",
        ordered=False,
    ),
    BenchmarkCase(
        id="E02",
        difficulty="Easy",
        question="How many orders are in each order_status, sorted from highest count to lowest?",
        ground_truth_sql=(
            "SELECT order_status, COUNT(*) AS order_count "
            "FROM orders GROUP BY order_status ORDER BY order_count DESC"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="E03",
        difficulty="Easy",
        question="How many distinct unique customers (customer_unique_id) are in the customers table?",
        ground_truth_sql="SELECT COUNT(DISTINCT customer_unique_id) AS unique_customers FROM customers",
        ordered=False,
    ),
    BenchmarkCase(
        id="E04",
        difficulty="Easy",
        question="Which top 5 customer states have the most customer records, ordered by count descending?",
        ground_truth_sql=(
            "SELECT customer_state, COUNT(*) AS customer_count "
            "FROM customers GROUP BY customer_state ORDER BY customer_count DESC LIMIT 5"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="E05",
        difficulty="Easy",
        question="What is the total payment value across all rows in order_payments rounded to 2 decimal places?",
        ground_truth_sql="SELECT ROUND(SUM(payment_value), 2) AS total_payment_value FROM order_payments",
        ordered=False,
    ),
    BenchmarkCase(
        id="E06",
        difficulty="Easy",
        question="What is the count of payments and total payment value (rounded to 2 decimals) for each payment_type, ordered by total payment value descending?",
        ground_truth_sql=(
            "SELECT payment_type, COUNT(*) AS payment_count, ROUND(SUM(payment_value), 2) AS total_payment_value "
            "FROM order_payments GROUP BY payment_type ORDER BY total_payment_value DESC"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="E07",
        difficulty="Easy",
        question="How many reviews exist for each review_score (1 to 5), ordered by review_score ascending?",
        ground_truth_sql=(
            "SELECT review_score, COUNT(*) AS review_count "
            "FROM order_reviews GROUP BY review_score ORDER BY review_score ASC"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="E08",
        difficulty="Easy",
        question="What is the overall average review_score across all order_reviews rounded to 2 decimal places?",
        ground_truth_sql="SELECT ROUND(AVG(review_score), 2) AS avg_review_score FROM order_reviews",
        ordered=False,
    ),
    BenchmarkCase(
        id="E09",
        difficulty="Easy",
        question="Which top 5 seller states have the highest number of registered sellers, ordered by seller count descending?",
        ground_truth_sql=(
            "SELECT seller_state, COUNT(*) AS seller_count "
            "FROM sellers GROUP BY seller_state ORDER BY seller_count DESC LIMIT 5"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="E10",
        difficulty="Easy",
        question="What is the order cancellation rate percentage (orders with order_status = 'canceled' out of all orders, rounded to 2 decimal places)?",
        ground_truth_sql=(
            "SELECT ROUND(100.0 * SUM(CASE WHEN order_status = 'canceled' THEN 1 ELSE 0 END) / COUNT(*), 2) AS cancel_rate_pct "
            "FROM orders"
        ),
        ordered=False,
    ),
    # --- 10 MEDIUM (Multi-table JOINs) ---
    BenchmarkCase(
        id="M01",
        difficulty="Medium",
        question="What are the top 5 product categories in English by total item price revenue (excluding freight, rounded to 2 decimals) for delivered orders?",
        ground_truth_sql=(
            "SELECT COALESCE(t.product_category_name_english, p.product_category_name, 'unknown') AS category, "
            "ROUND(SUM(oi.price), 2) AS total_revenue "
            "FROM order_items oi "
            "JOIN orders o ON oi.order_id = o.order_id "
            "JOIN products p ON oi.product_id = p.product_id "
            "LEFT JOIN product_category_name_translation t ON p.product_category_name = t.product_category_name "
            "WHERE o.order_status = 'delivered' "
            "GROUP BY category ORDER BY total_revenue DESC LIMIT 5"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="M02",
        difficulty="Medium",
        question="What are the top 5 product categories in English by total GMV (price + freight, rounded to 2 decimals) across delivered orders?",
        ground_truth_sql=(
            "SELECT COALESCE(t.product_category_name_english, p.product_category_name, 'unknown') AS category, "
            "ROUND(SUM(oi.price + oi.freight_value), 2) AS total_gmv "
            "FROM order_items oi "
            "JOIN orders o ON oi.order_id = o.order_id "
            "JOIN products p ON oi.product_id = p.product_id "
            "LEFT JOIN product_category_name_translation t ON p.product_category_name = t.product_category_name "
            "WHERE o.order_status = 'delivered' "
            "GROUP BY category ORDER BY total_gmv DESC LIMIT 5"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="M03",
        difficulty="Medium",
        question="What is the delivered order count and total GMV (price + freight, rounded to 2 decimals) for the top 5 customer states ordered by total GMV descending?",
        ground_truth_sql=(
            "SELECT c.customer_state, COUNT(DISTINCT o.order_id) AS delivered_orders, "
            "ROUND(SUM(oi.price + oi.freight_value), 2) AS total_gmv "
            "FROM orders o "
            "JOIN customers c ON o.customer_id = c.customer_id "
            "JOIN order_items oi ON o.order_id = oi.order_id "
            "WHERE o.order_status = 'delivered' "
            "GROUP BY c.customer_state ORDER BY total_gmv DESC LIMIT 5"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="M04",
        difficulty="Medium",
        question="What is the average review_score (rounded to 2 decimals) for each order_status where at least 100 reviews exist, ordered by average review score descending?",
        ground_truth_sql=(
            "SELECT o.order_status, ROUND(AVG(r.review_score), 2) AS avg_review_score "
            "FROM orders o "
            "JOIN order_reviews r ON o.order_id = r.order_id "
            "GROUP BY o.order_status HAVING COUNT(*) >= 100 "
            "ORDER BY avg_review_score DESC"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="M05",
        difficulty="Medium",
        question="For delivered orders with a non-null order_delivered_customer_date, what is the average delivery delay in days (actual minus estimated, rounded to 2 decimals) for each review_score (1 to 5), ordered by review_score ascending?",
        ground_truth_sql=(
            "SELECT r.review_score, "
            "ROUND(AVG(julianday(o.order_delivered_customer_date) - julianday(o.order_estimated_delivery_date)), 2) AS avg_delay_days "
            "FROM orders o "
            "JOIN order_reviews r ON o.order_id = r.order_id "
            "WHERE o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL "
            "GROUP BY r.review_score ORDER BY r.review_score ASC"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="M06",
        difficulty="Medium",
        question="Which top 5 sellers (seller_id and seller_state) generated the highest total item price revenue (excluding freight, rounded to 2 decimals) on delivered orders?",
        ground_truth_sql=(
            "SELECT s.seller_id, s.seller_state, ROUND(SUM(oi.price), 2) AS total_revenue "
            "FROM order_items oi "
            "JOIN orders o ON oi.order_id = o.order_id "
            "JOIN sellers s ON oi.seller_id = s.seller_id "
            "WHERE o.order_status = 'delivered' "
            "GROUP BY s.seller_id, s.seller_state ORDER BY total_revenue DESC LIMIT 5"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="M07",
        difficulty="Medium",
        question="What is the freight-to-price ratio percentage (100 * SUM(freight_value) / SUM(price), rounded to 2 decimals) for the top 5 customer states by total freight_value?",
        ground_truth_sql=(
            "SELECT c.customer_state, "
            "ROUND(100.0 * SUM(oi.freight_value) / NULLIF(SUM(oi.price), 0), 2) AS freight_to_price_pct "
            "FROM order_items oi "
            "JOIN orders o ON oi.order_id = o.order_id "
            "JOIN customers c ON o.customer_id = c.customer_id "
            "GROUP BY c.customer_state ORDER BY SUM(oi.freight_value) DESC LIMIT 5"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="M08",
        difficulty="Medium",
        question="For delivered orders, how many distinct orders and what total payment_value (rounded to 2 decimals) came from the top 5 customer states by total payment_value?",
        ground_truth_sql=(
            "SELECT c.customer_state, COUNT(DISTINCT o.order_id) AS order_count, "
            "ROUND(SUM(op.payment_value), 2) AS total_payment_value "
            "FROM orders o "
            "JOIN customers c ON o.customer_id = c.customer_id "
            "JOIN order_payments op ON o.order_id = op.order_id "
            "WHERE o.order_status = 'delivered' "
            "GROUP BY c.customer_state ORDER BY total_payment_value DESC LIMIT 5"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="M09",
        difficulty="Medium",
        question="What are the top 5 English product categories with the highest average review_score (rounded to 2 decimals) among categories with at least 100 reviewed order items?",
        ground_truth_sql=(
            "SELECT COALESCE(t.product_category_name_english, p.product_category_name, 'unknown') AS category, "
            "ROUND(AVG(r.review_score), 2) AS avg_review_score "
            "FROM order_items oi "
            "JOIN products p ON oi.product_id = p.product_id "
            "LEFT JOIN product_category_name_translation t ON p.product_category_name = t.product_category_name "
            "JOIN order_reviews r ON oi.order_id = r.order_id "
            "GROUP BY category HAVING COUNT(*) >= 100 "
            "ORDER BY avg_review_score DESC LIMIT 5"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="M10",
        difficulty="Medium",
        question="Among delivered orders with a non-null order_delivered_customer_date, return late_orders (where actual delivery > estimated delivery), total_delivered_orders, and late_delivery_rate_pct (rounded to 2 decimals).",
        ground_truth_sql=(
            "SELECT "
            "SUM(CASE WHEN order_delivered_customer_date > order_estimated_delivery_date THEN 1 ELSE 0 END) AS late_orders, "
            "COUNT(*) AS total_delivered_orders, "
            "ROUND(100.0 * SUM(CASE WHEN order_delivered_customer_date > order_estimated_delivery_date THEN 1 ELSE 0 END) / COUNT(*), 2) AS late_delivery_rate_pct "
            "FROM orders WHERE order_status = 'delivered' AND order_delivered_customer_date IS NOT NULL"
        ),
        ordered=False,
    ),
    # --- 10 HARD (CTEs, Window Functions, Cohorts, Anti-Fan-Out) ---
    BenchmarkCase(
        id="H01",
        difficulty="Hard",
        question="Using a CTE, show each month ('YYYY-MM') in 2017 with its delivered order count and total GMV (price + freight, rounded to 2 decimals), ordered by month ascending.",
        ground_truth_sql=(
            "WITH monthly AS ("
            "  SELECT strftime('%Y-%m', o.order_purchase_timestamp) AS order_month, "
            "  COUNT(DISTINCT o.order_id) AS order_count, "
            "  ROUND(SUM(oi.price + oi.freight_value), 2) AS total_gmv "
            "  FROM orders o JOIN order_items oi ON o.order_id = oi.order_id "
            "  WHERE o.order_status = 'delivered' AND strftime('%Y', o.order_purchase_timestamp) = '2017' "
            "  GROUP BY order_month"
            ") SELECT order_month, order_count, total_gmv FROM monthly ORDER BY order_month ASC"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="H02",
        difficulty="Hard",
        question="Using a CTE and LAG(), compute each month ('YYYY-MM') in 2018's delivered order GMV (price + freight, rounded to 2 decimals) and its month-over-month GMV growth percentage (rounded to 2 decimals), ordered by month ascending.",
        ground_truth_sql=(
            "WITH monthly AS ("
            "  SELECT strftime('%Y-%m', o.order_purchase_timestamp) AS order_month, "
            "  ROUND(SUM(oi.price + oi.freight_value), 2) AS total_gmv "
            "  FROM orders o JOIN order_items oi ON o.order_id = oi.order_id "
            "  WHERE o.order_status = 'delivered' AND strftime('%Y', o.order_purchase_timestamp) = '2018' "
            "  GROUP BY order_month"
            "), lagged AS ("
            "  SELECT order_month, total_gmv, LAG(total_gmv) OVER (ORDER BY order_month) AS prev_gmv "
            "  FROM monthly"
            ") SELECT order_month, total_gmv, "
            "ROUND(100.0 * (total_gmv - prev_gmv) / NULLIF(prev_gmv, 0), 2) AS mom_growth_pct "
            "FROM lagged ORDER BY order_month ASC"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="H03",
        difficulty="Hard",
        question="Using a CTE, compute total_unique_customers (distinct customer_unique_id), repeat_customers (placed > 1 order), and repeat_rate_pct (rounded to 2 decimals).",
        ground_truth_sql=(
            "WITH cust_orders AS ("
            "  SELECT c.customer_unique_id, COUNT(DISTINCT o.order_id) AS order_cnt "
            "  FROM customers c JOIN orders o ON c.customer_id = o.customer_id "
            "  GROUP BY c.customer_unique_id"
            ") SELECT COUNT(*) AS total_unique_customers, "
            "SUM(CASE WHEN order_cnt > 1 THEN 1 ELSE 0 END) AS repeat_customers, "
            "ROUND(100.0 * SUM(CASE WHEN order_cnt > 1 THEN 1 ELSE 0 END) / COUNT(*), 2) AS repeat_rate_pct "
            "FROM cust_orders"
        ),
        ordered=False,
    ),
    BenchmarkCase(
        id="H04",
        difficulty="Hard",
        question="Using a window function, find the #1 top-selling English product category by total item price revenue (excluding freight, rounded to 2 decimals) for delivered orders within each of customer states 'SP', 'RJ', and 'MG', ordered by total_revenue descending.",
        ground_truth_sql=(
            "WITH state_cat AS ("
            "  SELECT c.customer_state, "
            "  COALESCE(t.product_category_name_english, p.product_category_name, 'unknown') AS category, "
            "  ROUND(SUM(oi.price), 2) AS total_revenue "
            "  FROM order_items oi "
            "  JOIN orders o ON oi.order_id = o.order_id "
            "  JOIN customers c ON o.customer_id = c.customer_id "
            "  JOIN products p ON oi.product_id = p.product_id "
            "  LEFT JOIN product_category_name_translation t ON p.product_category_name = t.product_category_name "
            "  WHERE o.order_status = 'delivered' AND c.customer_state IN ('SP', 'RJ', 'MG') "
            "  GROUP BY c.customer_state, category"
            "), ranked AS ("
            "  SELECT customer_state, category, total_revenue, "
            "  ROW_NUMBER() OVER (PARTITION BY customer_state ORDER BY total_revenue DESC) AS rn "
            "  FROM state_cat"
            ") SELECT customer_state, category, total_revenue FROM ranked WHERE rn = 1 ORDER BY total_revenue DESC"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="H05",
        difficulty="Hard",
        question="Pre-aggregate order_items and order_payments at order_id grain in separate CTEs to avoid row fan-out: for delivered orders, how many orders have ABS(total_payment_value - total_gmv) > 1.00?",
        ground_truth_sql=(
            "WITH item_totals AS ("
            "  SELECT order_id, SUM(price + freight_value) AS total_gmv "
            "  FROM order_items GROUP BY order_id"
            "), pay_totals AS ("
            "  SELECT order_id, SUM(payment_value) AS total_payment "
            "  FROM order_payments GROUP BY order_id"
            ") SELECT COUNT(*) AS mismatched_orders "
            "FROM orders o "
            "JOIN item_totals i ON o.order_id = i.order_id "
            "JOIN pay_totals p ON o.order_id = p.order_id "
            "WHERE o.order_status = 'delivered' AND ABS(p.total_payment - i.total_gmv) > 1.0"
        ),
        ordered=False,
    ),
    BenchmarkCase(
        id="H06",
        difficulty="Hard",
        question="Compute the monthly delivered order count and its 3-month rolling average (current month and 2 preceding months, rounded to 2 decimals) across 2017 and 2018, ordered by month ascending.",
        ground_truth_sql=(
            "WITH monthly AS ("
            "  SELECT strftime('%Y-%m', order_purchase_timestamp) AS order_month, "
            "  COUNT(*) AS order_count "
            "  FROM orders "
            "  WHERE order_status = 'delivered' AND strftime('%Y', order_purchase_timestamp) IN ('2017', '2018') "
            "  GROUP BY order_month"
            ") SELECT order_month, order_count, "
            "ROUND(AVG(order_count) OVER (ORDER BY order_month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 2) AS rolling_3m_avg "
            "FROM monthly ORDER BY order_month ASC"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="H07",
        difficulty="Hard",
        question="Using a CTE and ROW_NUMBER(), find the top 3 sellers by total item price revenue (excluding freight, rounded to 2 decimals) on delivered orders in seller_state 'SP' and 'RJ', returning seller_state, seller_id, revenue, and state_rank ordered by seller_state, state_rank.",
        ground_truth_sql=(
            "WITH seller_rev AS ("
            "  SELECT s.seller_state, s.seller_id, ROUND(SUM(oi.price), 2) AS revenue "
            "  FROM order_items oi "
            "  JOIN orders o ON oi.order_id = o.order_id "
            "  JOIN sellers s ON oi.seller_id = s.seller_id "
            "  WHERE o.order_status = 'delivered' AND s.seller_state IN ('SP', 'RJ') "
            "  GROUP BY s.seller_state, s.seller_id"
            "), ranked AS ("
            "  SELECT seller_state, seller_id, revenue, "
            "  ROW_NUMBER() OVER (PARTITION BY seller_state ORDER BY revenue DESC) AS state_rank "
            "  FROM seller_rev"
            ") SELECT seller_state, seller_id, revenue, state_rank "
            "FROM ranked WHERE state_rank <= 3 ORDER BY seller_state ASC, state_rank ASC"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="H08",
        difficulty="Hard",
        question="Using CTEs, determine each unique customer's first purchase month ('YYYY-MM'). For cohorts in 2017, return cohort_month and the count of acquired unique customers who later placed at least one order in a subsequent month, ordered by cohort_month ascending.",
        ground_truth_sql=(
            "WITH cust_orders AS ("
            "  SELECT c.customer_unique_id, strftime('%Y-%m', o.order_purchase_timestamp) AS order_month "
            "  FROM orders o JOIN customers c ON o.customer_id = c.customer_id"
            "), cohorts AS ("
            "  SELECT customer_unique_id, MIN(order_month) AS cohort_month, MAX(order_month) AS last_month "
            "  FROM cust_orders GROUP BY customer_unique_id"
            ") SELECT cohort_month, COUNT(*) AS retained_customers "
            "FROM cohorts "
            "WHERE cohort_month LIKE '2017-%' AND last_month > cohort_month "
            "GROUP BY cohort_month ORDER BY cohort_month ASC"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="H09",
        difficulty="Hard",
        question="Using a CTE and window SUM(), compute each month ('YYYY-MM') in 2017's delivered GMV (price + freight, rounded to 2 decimals) and cumulative running GMV through the year, ordered by month ascending.",
        ground_truth_sql=(
            "WITH monthly AS ("
            "  SELECT strftime('%Y-%m', o.order_purchase_timestamp) AS order_month, "
            "  ROUND(SUM(oi.price + oi.freight_value), 2) AS monthly_gmv "
            "  FROM orders o JOIN order_items oi ON o.order_id = oi.order_id "
            "  WHERE o.order_status = 'delivered' AND strftime('%Y', o.order_purchase_timestamp) = '2017' "
            "  GROUP BY order_month"
            ") SELECT order_month, monthly_gmv, "
            "ROUND(SUM(monthly_gmv) OVER (ORDER BY order_month ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW), 2) AS cumulative_gmv "
            "FROM monthly ORDER BY order_month ASC"
        ),
        ordered=True,
    ),
    BenchmarkCase(
        id="H10",
        difficulty="Hard",
        question="For each payment_type, compute its total payment_value (rounded to 2 decimals) and its percentage share of overall payment_value (rounded to 2 decimals) using a window function SUM() OVER (), ordered by total_payment_value descending.",
        ground_truth_sql=(
            "WITH pay_by_type AS ("
            "  SELECT payment_type, SUM(payment_value) AS total_payment_value "
            "  FROM order_payments GROUP BY payment_type"
            ") SELECT payment_type, ROUND(total_payment_value, 2) AS total_payment_value, "
            "ROUND(100.0 * total_payment_value / SUM(total_payment_value) OVER (), 2) AS share_pct "
            "FROM pay_by_type ORDER BY total_payment_value DESC"
        ),
        ordered=True,
    ),
]


def _normalize_scalar(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        try:
            return float(s)
        except ValueError:
            return s.lower()
    return str(v).strip().lower()


def _values_match(a: Any, b: Any, tol: float = 0.05) -> bool:
    na = _normalize_scalar(a)
    nb = _normalize_scalar(b)
    if na is None and nb is None:
        return True
    if na is None or nb is None:
        return False
    if isinstance(na, float) and isinstance(nb, float):
        if math.isclose(na, nb, rel_tol=1e-3, abs_tol=tol):
            return True
        return False
    return na == nb


def _rows_equivalent(
    gt_cols: list[str],
    gt_rows: list[dict[str, Any]],
    pred_cols: list[str],
    pred_rows: list[dict[str, Any]],
    ordered: bool,
) -> tuple[bool, str]:
    """Compare execution results agnostically to column aliases and minor float rounding."""
    if len(gt_rows) != len(pred_rows):
        return False, f"Row count mismatch: expected {len(gt_rows)}, got {len(pred_rows)}"

    if not gt_rows:
        return True, "Both empty"

    gt_matrix = [[r[c] for c in gt_cols] for r in gt_rows]
    pred_matrix = [[r[c] for c in pred_cols] for r in pred_rows]

    # Map each ground-truth column index to a matching predicted column index
    # (handles extra or reordered columns in predicted SQL)
    if len(pred_cols) < len(gt_cols):
        return False, f"Column count too small: expected >={len(gt_cols)}, got {len(pred_cols)}"

    def row_matches_with_col_map(col_map: list[int]) -> bool:
        if ordered:
            for r_idx in range(len(gt_matrix)):
                for g_c, p_c in enumerate(col_map):
                    if not _values_match(gt_matrix[r_idx][g_c], pred_matrix[r_idx][p_c]):
                        return False
            return True
        else:
            used = [False] * len(pred_matrix)
            for g_row in gt_matrix:
                found = False
                for p_idx, p_row in enumerate(pred_matrix):
                    if used[p_idx]:
                        continue
                    if all(_values_match(g_row[g_c], p_row[p_c]) for g_c, p_c in enumerate(col_map)):
                        used[p_idx] = True
                        found = True
                        break
                if not found:
                    return False
            return True

    # Try identity mapping first if column counts match
    if len(gt_cols) == len(pred_cols) and row_matches_with_col_map(list(range(len(gt_cols)))):
        return True, "Exact match"

    # Greedy + backtracking column alignment based on row 0 (and verified across all rows)
    candidates_per_col: list[list[int]] = []
    for g_c in range(len(gt_cols)):
        cands = [
            p_c
            for p_c in range(len(pred_cols))
            if _values_match(gt_matrix[0][g_c], pred_matrix[0][p_c])
        ]
        if not cands:
            return False, f"Value mismatch at row 0 for expected column '{gt_cols[g_c]}' ({gt_matrix[0][g_c]})"
        candidates_per_col.append(cands)

    def backtrack(idx: int, chosen: list[int], used_cols: set[int]) -> list[int] | None:
        if idx == len(candidates_per_col):
            if row_matches_with_col_map(chosen):
                return chosen
            return None
        for p_c in candidates_per_col[idx]:
            if p_c in used_cols:
                continue
            used_cols.add(p_c)
            chosen.append(p_c)
            res = backtrack(idx + 1, chosen, used_cols)
            if res is not None:
                return res
            chosen.pop()
            used_cols.remove(p_c)
        return None

    matched = backtrack(0, [], set())
    if matched is not None:
        return True, "Matched (column-aligned)"
    return False, "Row values differed from ground truth"


def run_benchmark(limit: int | None = None, report_path: Path | None = None) -> dict[str, Any]:
    settings = get_settings()
    db = DatabaseManager(settings=settings)
    retriever = SchemaRetriever()
    llm = LLMClient(settings=settings)
    copilot = BICopilot(db=db, retriever=retriever, llm=llm, settings=settings)

    cases = BENCHMARK_CASES[:limit] if limit else BENCHMARK_CASES
    results: list[dict[str, Any]] = []

    print(f"Running NL2SQL benchmark ({len(cases)} questions) with model={llm.model_name}...")

    for case in cases:
        gt_cols, gt_rows, _, _, _ = db.execute_read_only(case.ground_truth_sql, max_rows=500)

        t0 = time.perf_counter()
        passed = False
        reason = ""
        retry_count = 0
        self_corrected = False
        pred_sql = ""
        latency_ms = 0.0
        sql_executed = False

        try:
            resp = copilot.run(case.question, max_rows=500, include_insight=False)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            pred_sql = resp.sql
            retry_count = resp.retry_count
            self_corrected = resp.self_corrected
            sql_executed = True

            passed, reason = _rows_equivalent(
                gt_cols=gt_cols,
                gt_rows=gt_rows,
                pred_cols=resp.columns,
                pred_rows=resp.rows,
                ordered=case.ordered,
            )
        except Exception as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            reason = f"Execution failed: {exc}"
            retry_count = settings.max_retry_attempts

        status_tag = "PASS" if passed else "FAIL"
        print(
            f"[{case.id} | {case.difficulty:<6}] {status_tag} | retries={retry_count} | "
            f"{latency_ms:>7.1f} ms | {reason}"
        )
        results.append(
            {
                "id": case.id,
                "difficulty": case.difficulty,
                "question": case.question,
                "passed": passed,
                "sql_executed": sql_executed,
                "retry_count": retry_count,
                "self_corrected": self_corrected,
                "latency_ms": latency_ms,
                "reason": reason,
                "pred_sql": pred_sql,
            }
        )

    total = len(results)
    passed_count = sum(1 for r in results if r["passed"])
    exec_accuracy = round(100.0 * passed_count / total, 2) if total else 0.0

    # Self-Correction Recovery Rate: among queries that hit an initial error (retry_count > 0),
    # what % recovered to produce a valid passing execution?
    triggered_retry = [r for r in results if r["retry_count"] > 0]
    recovered = [r for r in triggered_retry if r["sql_executed"] and r["passed"]]
    if triggered_retry:
        recovery_rate_str = f"{round(100.0 * len(recovered) / len(triggered_retry), 2)}% ({len(recovered)}/{len(triggered_retry)} retried queries)"
    else:
        recovery_rate_str = "N/A (0 queries required retry — 100% first-attempt execution)"

    latencies = [r["latency_ms"] for r in results]
    avg_latency = round(statistics.mean(latencies), 2) if latencies else 0.0
    p95_latency = round(sorted(latencies)[max(0, int(0.95 * len(latencies)) - 1)], 2) if latencies else 0.0

    # Breakdown by difficulty
    diff_summary: list[str] = []
    for diff in ("Easy", "Medium", "Hard"):
        subset = [r for r in results if r["difficulty"] == diff]
        if subset:
            acc = round(100.0 * sum(1 for r in subset if r["passed"]) / len(subset), 2)
            diff_avg_lat = round(statistics.mean(r["latency_ms"] for r in subset), 2)
            diff_summary.append(
                f"| {diff} | {sum(1 for r in subset if r['passed'])}/{len(subset)} | {acc}% | {diff_avg_lat} ms |"
            )

    out_path = report_path or (ROOT_DIR / "eval" / "report.md")
    lines = [
        "# NL2SQL & Automated BI Copilot — Evaluation Report",
        "",
        f"- **Model:** `{llm.model_name}` (`{llm.provider}`)",
        f"- **Dialect:** `{db.dialect}`",
        f"- **Total Questions Evaluated:** {total} (10 Easy, 10 Medium, 10 Hard)",
        "",
        "## Headline Metrics",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| **Execution Accuracy** | **{exec_accuracy}% ({passed_count}/{total})** |",
        f"| **Self-Correction Recovery Rate** | **{recovery_rate_str}** |",
        f"| **Average Latency** | **{avg_latency} ms** |",
        f"| **P95 Latency** | {p95_latency} ms |",
        "",
        "## Accuracy by Difficulty",
        "",
        "| Difficulty | Passed | Execution Accuracy | Avg Latency |",
        "|---|---|---|---|",
        *diff_summary,
        "",
        "## Per-Question Results",
        "",
        "| ID | Difficulty | Result | Retries | Latency (ms) | Notes |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        badge = "PASS" if r["passed"] else "FAIL"
        note = r["reason"].replace("|", "\\|").replace("\n", " ")[:120]
        lines.append(
            f"| {r['id']} | {r['difficulty']} | {badge} | {r['retry_count']} | {r['latency_ms']} | {note} |"
        )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nReport written to {out_path}")
    return {
        "total": total,
        "passed": passed_count,
        "execution_accuracy_pct": exec_accuracy,
        "avg_latency_ms": avg_latency,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 30-question NL2SQL evaluation benchmark.")
    parser.add_argument("--limit", type=int, default=None, help="Optionally limit to first N questions.")
    args = parser.parse_args()
    run_benchmark(limit=args.limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
