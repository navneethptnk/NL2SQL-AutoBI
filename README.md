# Olist NL2SQL & Automated BI Copilot

A production-grade **Natural Language-to-SQL & Automated BI Copilot** built over the Kaggle Olist Brazilian E-Commerce dataset (~550,759 rows across 8 relational tables). It combines **Schema-Aware RAG with join-graph closure**, **defense-in-depth read-only SQL guardrails**, an **error-guided auto-retry loop**, and a **dark-mode React + Recharts BI dashboard** with auto-selected charts and 2-sentence executive insights.

---

## Architecture

```mermaid
flowchart LR
    U[User Question] --> API[FastAPI /api/query]
    API --> RAG[Schema-Aware RAG + Join-Graph Closure]
    RAG -->|Top-K Tables + Metrics + Anti-Fanout Rules| LLM[LLM Client: Gemini / OpenAI]
    LLM -->|Candidate SQL| GR{Read-Only Guardrails<br/>sqlparse + Regex}
    GR -->|Blocked| RETRY[Auto-Retry Loop<br/>max 2 retries]
    GR -->|Valid SELECT / WITH| DB[(SQLite olist.db<br/>or PostgreSQL / Supabase)]
    DB -->|SQL Syntax / Runtime Error| RETRY
    RETRY -->|Exact Error + Schema Context| LLM
    DB -->|Result Rows| VIZ[Shape-Based Chart Selector<br/>Bar / Line / Pie / Table]
    DB -->|Sample Rows| INS[2-Sentence Executive Insight]
    VIZ --> UI[Dark-Mode React + Recharts UI]
    INS --> UI
    GR --> UI
```

---

## Key Engineering Highlights

1. **Relational Data Pipeline (`scripts/load_db.py`)**
   - Normalizes and loads all 8 core Olist CSVs (`orders`, `order_items`, `order_payments`, `order_reviews`, `customers`, `sellers`, `products`, `product_category_name_translation`) into SQLite (`olist.db`) by default, or PostgreSQL/Supabase via `DATABASE_URL`.
   - Handles UTF-8 BOM headers (`product_category_name_translation.csv`), composite primary keys (`(review_id, order_id)` for Olist's multi-order reviews), foreign keys, and analytical indexes.

2. **Schema-Aware RAG & Join-Graph Closure (`backend/schema_registry.json`, `backend/schema_rag.py`)**
   - Retrieves only the relevant table schemas and business metric definitions (GMV, AOV, Delivery Delay, Late Delivery Rate, Cancellation Rate, Repeat Customer Rate, Freight Ratio) for each question.
   - Runs BFS shortest-path closure over the Olist join graph so disconnected entities (e.g., `customers` + `order_items`) automatically include the bridge table (`orders`).
   - Encodes analytical rules directly in the retrieved context (e.g., preventing `order_items` × `order_payments` fan-out joins without pre-aggregating at `order_id` grain).

3. **Defense-in-Depth SQL Guardrails (`backend/guardrails.py` & `backend/database.py`)**
   - Allows only single-statement `SELECT` or `WITH` CTE queries.
   - Combines `sqlparse` token/AST inspection with comment-stripped, string-masked regex checks to block `DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `PRAGMA`, `ATTACH`, `REPLACE INTO`, writable CTEs (`WITH ... DELETE`), and stacked `;` queries—while safely permitting scalar `REPLACE(...)` calls and string literals.
   - Executes inside read-only database sessions (`PRAGMA query_only = ON` for SQLite; `SET TRANSACTION READ ONLY` + `statement_timeout` for PostgreSQL) with a row cap (`MAX_SQL_ROWS`).

4. **Self-Correcting Auto-Retry Loop (`backend/copilot.py`)**
   - Up to 2 automatic repair retries: if guardrails reject a query or SQLite/PostgreSQL raises an error, the exact error message is fed back to the LLM to repair the SQL.

5. **Minimalist Dark-Mode BI Dashboard (`frontend/`)**
   - Natural language query bar + 5 clickable executive example questions.
   - Displays: **(a)** Collapsible syntax-highlighted SQL with RAG table/metric badges, **(b)** Auto-selected interactive Recharts visualization (`Line`, `Bar`, `Pie`, or KPI cards), **(c)** Sortable Data Table with CSV export, and **(d)** 2-sentence Executive Insight.

---

## Project Structure

```text
.
├── backend/
│   ├── config.py               # Pydantic settings (SQLite/Postgres, Gemini/OpenAI)
│   ├── copilot.py              # Orchestrator, auto-retry loop, chart selector
│   ├── database.py             # Read-only SQLAlchemy execution & serialization
│   ├── guardrails.py           # sqlparse + regex read-only SQL validator
│   ├── llm_client.py           # Google GenAI (google-genai) & OpenAI wrapper
│   ├── main.py                 # FastAPI endpoints (/api/health, /api/query, /api/examples, /api/schema)
│   ├── models.py               # Pydantic request/response contracts
│   ├── schema_rag.py           # Schema & metric retriever with BFS join closure
│   └── schema_registry.json    # Table grains, join graph, and BI metric definitions
├── eval/
│   ├── benchmark.py            # 30-question NL2SQL suite (10 Easy, 10 Medium, 10 Hard)
│   └── report.md               # Latest benchmark execution report
├── frontend/                   # React + Vite + Tailwind CSS + Recharts dark-mode UI
├── scripts/
│   └── load_db.py              # CSV-to-SQLite / PostgreSQL relational loader
├── tests/                      # Pytest unit & integration tests (28 tests)
├── .env.example
└── requirements.txt
```

---

## Setup & Running Locally

### 1. Environment & Dependencies
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and set your `GEMINI_API_KEY` (or switch `LLM_PROVIDER=openai` and set `OPENAI_API_KEY`):
```bash
cp .env.example .env
```

### 2. Load the Olist Database
Ensure the Kaggle Olist CSVs are in `./data/`, then run:
```bash
python scripts/load_db.py
```
To target PostgreSQL or Supabase instead of local SQLite (`olist.db`), set `DATABASE_URL=postgresql+psycopg://user:password@host:5432/dbname` in `.env` before running `load_db.py`.

### 3. Run the FastAPI Backend
```bash
uvicorn backend.main:app --reload --port 8000
```

### 4. Run the React Frontend
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`. (Vite proxies `/api/*` requests to `http://127.0.0.1:8000`.)

### 5. Run Tests & Evaluation Benchmark
```bash
# Unit & integration tests
python -m pytest -v

# 30-question NL2SQL benchmark (writes eval/report.md)
python -u eval/benchmark.py
```

---

## Evaluation Results (`eval/report.md`)

Evaluated against all 30 questions (10 Easy, 10 Medium multi-table JOINs, 10 Hard CTEs/window functions) on `olist.db` using `gemini-3.5-flash-lite`:

| Metric | Result |
|---|---|
| **Overall Execution Accuracy** | **100.0% (30/30)** |
| **Easy (10 questions)** | **100.0% (10/10)** — avg 1,059.52 ms |
| **Medium (10 questions)** | **100.0% (10/10)** — avg 2,810.77 ms |
| **Hard (10 questions)** | **100.0% (10/10)** — avg 2,457.10 ms |
| **Self-Correction Recovery Rate** | **0 retries triggered** across the 30 queries (100% first-attempt valid SQL; retry path verified via unit & stress tests) |
| **Average End-to-End Latency** | **2,109.13 ms** (P95: 3,658.32 ms) |

---

## Failure Cases & Trade-offs

1. **Semantic / Business-Definition Ambiguity & Multi-Child Fan-Out (Observed & Mitigated)**
   - **What happened:** In early runs, `H08` (2017 cohort retention) varied when the LLM inferred an implicit `order_status NOT IN ('canceled', 'unavailable')` filter, and an ad-hoc 5-table stress prompt (`sellers` + `order_items` + `order_reviews` + `orders` + `customers`) initially produced inflated GMV when two 1-to-many child tables were joined without pre-aggregation.
   - **Fix & Trade-off:** Added explicit rules in `schema_registry.json` stating not to filter `order_status` unless requested and never to join two 1-to-many child tables (`order_items`, `order_payments`, `order_reviews`) directly on `order_id` without pre-aggregating at `order_id` grain. This raised benchmark accuracy from 96.67% to **100.0% (30/30)**, at the cost of a slightly larger system prompt.

2. **Lexical Schema RAG vs. Vector Embeddings**
   - **Choice:** `SchemaRetriever` uses deterministic keyword/metric scoring plus BFS join-graph closure instead of embedding-based vector search.
   - **Trade-off:** With 8 tables, lexical scoring + join closure adds `< 2 ms` latency, has zero external embedding API dependencies, and guarantees connected join paths. If the warehouse grows to 100+ tables, swapping in hybrid BM25 + vector retrieval (`pgvector`) is straightforward.

3. **SQLite vs. PostgreSQL Dialect Portability**
   - **Choice:** Defaulting to SQLite (`olist.db`) makes local evaluation zero-config, while `DATABASE_URL` toggles PostgreSQL/Supabase with dialect-aware prompt hints (`strftime`/`julianday` vs. `DATE_TRUNC`/`EXTRACT`).
   - **Trade-off:** Complex analytical queries generated for SQLite (`julianday`) are not directly portable to PostgreSQL without regenerating against the active dialect; the copilot handles this dynamically at query time via `db.dialect`.

4. **LLM Latency vs. Model Tier**
   - **Choice:** Defaulting to `gemini-3.5-flash-lite` achieved ~1.95s average latency and 96.67% execution accuracy, whereas heavier reasoning models can add 5–15s+ per query (or risk gateway timeouts under tight SLAs).
   - **Trade-off:** Interactive BI users strongly prefer sub-3s responses; keeping SQL generation deterministic (`temperature=0.0`) and separating chart shape analysis into deterministic rules keeps latency predictable.
