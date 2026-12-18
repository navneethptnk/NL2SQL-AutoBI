# NL2SQL & Automated BI Copilot — Evaluation Report

- **Model:** `gemini-3.5-flash-lite` (`gemini`)
- **Dialect:** `sqlite`
- **Total Questions Evaluated:** 30 (10 Easy, 10 Medium, 10 Hard)

## Headline Metrics

| Metric | Value |
|---|---|
| **Execution Accuracy** | **100.0% (30/30)** |
| **Self-Correction Recovery Rate** | **N/A (0 queries required retry — 100% first-attempt execution)** |
| **Average Latency** | **2109.13 ms** |
| **P95 Latency** | 3658.32 ms |

## Accuracy by Difficulty

| Difficulty | Passed | Execution Accuracy | Avg Latency |
|---|---|---|---|
| Easy | 10/10 | 100.0% | 1059.52 ms |
| Medium | 10/10 | 100.0% | 2810.77 ms |
| Hard | 10/10 | 100.0% | 2457.1 ms |

## Per-Question Results

| ID | Difficulty | Result | Retries | Latency (ms) | Notes |
|---|---|---|---|---|---|
| E01 | Easy | PASS | 0 | 2125.87 | Exact match |
| E02 | Easy | PASS | 0 | 1056.57 | Exact match |
| E03 | Easy | PASS | 0 | 760.95 | Exact match |
| E04 | Easy | PASS | 0 | 1206.59 | Matched (column-aligned) |
| E05 | Easy | PASS | 0 | 505.01 | Exact match |
| E06 | Easy | PASS | 0 | 632.87 | Exact match |
| E07 | Easy | PASS | 0 | 1018.11 | Exact match |
| E08 | Easy | PASS | 0 | 1787.04 | Exact match |
| E09 | Easy | PASS | 0 | 912.73 | Exact match |
| E10 | Easy | PASS | 0 | 589.49 | Exact match |
| M01 | Medium | PASS | 0 | 3658.32 | Exact match |
| M02 | Medium | PASS | 0 | 3363.61 | Exact match |
| M03 | Medium | PASS | 0 | 3328.02 | Exact match |
| M04 | Medium | PASS | 0 | 2184.33 | Matched (column-aligned) |
| M05 | Medium | PASS | 0 | 1991.39 | Exact match |
| M06 | Medium | PASS | 0 | 2123.17 | Exact match |
| M07 | Medium | PASS | 0 | 3621.82 | Matched (column-aligned) |
| M08 | Medium | PASS | 0 | 3590.95 | Exact match |
| M09 | Medium | PASS | 0 | 2347.15 | Matched (column-aligned) |
| M10 | Medium | PASS | 0 | 1898.97 | Exact match |
| H01 | Hard | PASS | 0 | 1761.34 | Exact match |
| H02 | Hard | PASS | 0 | 1782.9 | Exact match |
| H03 | Hard | PASS | 0 | 2933.02 | Exact match |
| H04 | Hard | PASS | 0 | 4404.22 | Exact match |
| H05 | Hard | PASS | 0 | 1898.69 | Exact match |
| H06 | Hard | PASS | 0 | 1228.03 | Exact match |
| H07 | Hard | PASS | 0 | 2406.96 | Exact match |
| H08 | Hard | PASS | 0 | 5683.76 | Exact match |
| H09 | Hard | PASS | 0 | 1632.88 | Exact match |
| H10 | Hard | PASS | 0 | 839.21 | Exact match |
