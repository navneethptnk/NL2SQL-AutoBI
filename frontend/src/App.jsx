import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Clock,
  Database,
  Loader2,
  Send,
  Sparkles,
  Terminal,
  Trash2,
  Upload,
} from "lucide-react";
import ChartPanel from "./components/ChartPanel";
import DataTable from "./components/DataTable";
import DatasetModal from "./components/DatasetModal";
import SqlViewer from "./components/SqlViewer";
import { apiUrl } from "./lib/api";

const FALLBACK_EXAMPLES = [
  {
    id: "ex-1",
    title: "Top Revenue Categories",
    question:
      "What are the top 10 product categories in English by total GMV (price + freight) for delivered orders?",
    category: "Merchandising",
  },
  {
    id: "ex-2",
    title: "Monthly Revenue Trend",
    question:
      "Show the monthly trend of delivered order count and total GMV across 2017 and 2018.",
    category: "Growth",
  },
  {
    id: "ex-3",
    title: "Delivery Delay vs Reviews",
    question:
      "Compare the average delivery delay in days and late delivery percentage across each review score (1 to 5).",
    category: "Logistics & CX",
  },
  {
    id: "ex-4",
    title: "Payment Method Mix",
    question:
      "What is the distribution of total payment value and order count across payment types?",
    category: "Payments",
  },
  {
    id: "ex-5",
    title: "Top States by AOV",
    question:
      "Which top 8 customer states generate the highest total GMV and what is their Average Order Value?",
    category: "Geography",
  },
];

export default function App() {
  const [question, setQuestion] = useState("");
  const [examples, setExamples] = useState(FALLBACK_EXAMPLES);
  const [health, setHealth] = useState(null);
  const [loading, setLoading] = useState(false);
  const [scrapping, setScrapping] = useState(false);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [result, setResult] = useState(null);
  const [uploadOpen, setUploadOpen] = useState(false);

  const refreshMetadata = useCallback(async () => {
    try {
      const [hResp, eResp] = await Promise.all([
        fetch(apiUrl("/api/health")),
        fetch(apiUrl("/api/examples")),
      ]);
      if (hResp.ok) {
        setHealth(await hResp.json());
      }
      if (eResp.ok) {
        const exData = await eResp.json();
        if (Array.isArray(exData)) {
          setExamples(exData);
        }
      }
    } catch {
      // ignore transient startup polling failures
    }
  }, []);

  useEffect(() => {
    refreshMetadata();
  }, [refreshMetadata]);

  const runQuery = async (qText) => {
    const trimmed = (qText ?? question).trim();
    if (!trimmed) return;
    setQuestion(trimmed);
    setLoading(true);
    setError(null);
    setNotice(null);

    try {
      const resp = await fetch(apiUrl("/api/query"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: trimmed }),
      });
      const payload = await resp.json();
      if (!resp.ok) {
        throw new Error(payload.detail || "Failed to execute query.");
      }
      setResult(payload);
    } catch (err) {
      setError(err.message || "Unexpected error contacting backend API.");
    } finally {
      setLoading(false);
    }
  };

  const handleDatasetUploaded = async (status) => {
    setResult(null);
    setQuestion("");
    setError(null);
    setNotice(
      `Activated "${status.dataset_name}" (${status.total_rows.toLocaleString()} rows across ${Object.keys(status.table_counts).length} table${Object.keys(status.table_counts).length === 1 ? "" : "s"}).${status.scrapped_previous ? " Previous uploaded dataset was deleted from storage." : ""}`
    );
    await refreshMetadata();
  };

  const handleScrapDataset = async () => {
    setScrapping(true);
    setError(null);
    try {
      const clearAll = !health?.is_custom_dataset && health?.storage_backend === "supabase_postgres";
      const resp = await fetch(apiUrl(`/api/datasets/active${clearAll ? "?clear_default=true" : ""}`), {
        method: "DELETE",
      });
      const payload = await resp.json();
      if (!resp.ok) {
        throw new Error(payload.detail || "Failed to scrap dataset.");
      }
      setResult(null);
      setQuestion("");
      setNotice(
        clearAll
          ? "Cleared all dataset tables from Supabase storage."
          : "Uploaded dataset deleted from backend storage. Restored default database."
      );
      await refreshMetadata();
    } catch (err) {
      setError(err.message || "Failed to scrap active dataset.");
    } finally {
      setScrapping(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    runQuery(question);
  };

  const totalRowsLoaded = health?.table_counts
    ? Object.values(health.table_counts).reduce((acc, n) => acc + n, 0)
    : 0;
  const tableCount = health?.table_counts ? Object.keys(health.table_counts).length : 0;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col">
      {/* Top Bar */}
      <header className="border-b border-slate-200 bg-white/95 backdrop-blur sticky top-0 z-20">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-8 h-8 rounded-lg bg-sky-50 border border-sky-200 flex items-center justify-center shrink-0">
              <Terminal className="w-4 h-4 text-sky-600" />
            </div>
            <div className="min-w-0">
              <h1 className="text-sm font-semibold tracking-tight text-slate-900">
                NL2SQL
              </h1>
              <p className="text-[11px] text-slate-500 hidden sm:block truncate">
                {health?.dataset_name || "Automated BI & SQL Analytics"}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 text-xs">
            {health ? (
              <>
                <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-slate-100 border border-slate-200 text-slate-700">
                  <Database className="w-3.5 h-3.5 text-emerald-600" />
                  <span className="uppercase font-medium">{health.dialect}</span>
                  {totalRowsLoaded > 0 && (
                    <span className="hidden md:inline text-slate-500">
                      · {tableCount} tbl · {totalRowsLoaded.toLocaleString()} rows
                    </span>
                  )}
                </span>
                <span className="hidden lg:inline-flex items-center px-2.5 py-1 rounded-full bg-slate-100 border border-slate-200 text-slate-600 font-mono">
                  {health.model}
                </span>
              </>
            ) : (
              <span className="text-slate-400 text-xs">Connecting...</span>
            )}

            <button
              type="button"
              onClick={() => setUploadOpen(true)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white hover:bg-slate-50 text-slate-700 border border-slate-200 shadow-sm font-medium transition-colors"
            >
              <Upload className="w-3.5 h-3.5 text-sky-600" />
              <span>Upload CSV</span>
            </button>

            {(health?.is_custom_dataset ||
              (health?.storage_backend === "supabase_postgres" && totalRowsLoaded > 0)) && (
              <button
                type="button"
                onClick={handleScrapDataset}
                disabled={scrapping}
                title="Delete active dataset from backend storage"
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 font-medium transition-colors disabled:opacity-50"
              >
                {scrapping ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Trash2 className="w-3.5 h-3.5" />
                )}
                <span className="hidden sm:inline">Scrap Dataset</span>
              </button>
            )}
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="flex-1 max-w-6xl w-full mx-auto px-4 sm:px-6 py-8 space-y-6">
        {notice && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50/80 px-4 py-3 text-xs sm:text-sm text-emerald-800 flex items-center justify-between gap-3">
            <span>{notice}</span>
            <button
              type="button"
              onClick={() => setNotice(null)}
              className="text-xs text-emerald-700 hover:underline shrink-0"
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Natural Language Query Input */}
        <section className="space-y-4">
          <form onSubmit={handleSubmit} className="relative">
            <input
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder={`Ask a business question about ${health?.is_custom_dataset ? health.dataset_name : "orders, GMV, delivery SLAs, sellers, or reviews"}...`}
              className="w-full rounded-xl border border-slate-200 bg-white shadow-sm pl-4 pr-32 py-3.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:border-sky-500 focus:ring-2 focus:ring-sky-500/20 transition-all"
            />
            <button
              type="submit"
              disabled={loading || !question.trim()}
              className="absolute right-2 top-1/2 -translate-y-1/2 inline-flex items-center gap-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 disabled:bg-slate-200 disabled:text-slate-400 text-white font-medium text-xs px-4 py-2 transition-colors shadow-sm"
            >
              {loading ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  Running
                </>
              ) : (
                <>
                  <Send className="w-3.5 h-3.5" />
                  Ask NL2SQL
                </>
              )}
            </button>
          </form>

          {/* Clickable Example Business Questions */}
          {examples.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {examples.map((ex) => (
                <button
                  key={ex.id}
                  type="button"
                  disabled={loading}
                  onClick={() => runQuery(ex.question)}
                  className="group text-left rounded-lg border border-slate-200 bg-white hover:bg-slate-50 hover:border-slate-300 shadow-sm px-3 py-2 transition-all disabled:opacity-50"
                >
                  <div className="flex items-center gap-1.5 text-[11px] font-medium text-sky-600">
                    <span>{ex.category}</span>
                    <span className="text-slate-300">·</span>
                    <span className="text-slate-700 group-hover:text-slate-950">{ex.title}</span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>

        {/* Error Banner */}
        {error && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 flex items-start gap-3 text-sm text-rose-800">
            <AlertCircle className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
            <div>
              <p className="font-medium text-rose-900">Query Execution Failed</p>
              <p className="text-xs text-rose-700 mt-1">{error}</p>
            </div>
          </div>
        )}

        {/* Loading Skeleton */}
        {loading && !result && (
          <div className="rounded-xl border border-slate-200 bg-white shadow-sm p-10 text-center space-y-2">
            <Loader2 className="w-6 h-6 animate-spin text-sky-600 mx-auto" />
            <p className="text-sm text-slate-600">
              Retrieving relevant schemas, generating validated SQL, and summarizing results...
            </p>
          </div>
        )}

        {/* Results Panels: Insight, Collapsible SQL, Chart, Data Table */}
        {result && (
          <div className="space-y-5">
            {/* (d) 2-Sentence Executive Insight */}
            <div className="rounded-xl border border-sky-200 bg-gradient-to-br from-sky-50/80 via-white to-white shadow-sm p-5">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-sky-700">
                  <Sparkles className="w-4 h-4" />
                  Executive Insight
                </div>
                <div className="inline-flex items-center gap-1.5 text-[11px] text-slate-500 font-mono">
                  <Clock className="w-3 h-3" />
                  {result.latency_ms?.total_ms} ms total (DB: {result.latency_ms?.db_ms} ms)
                </div>
              </div>
              <p className="text-sm sm:text-base leading-relaxed text-slate-800">{result.insight}</p>
            </div>

            {/* (a) Collapsible Generated SQL */}
            <SqlViewer
              sql={result.sql}
              dialect={result.dialect}
              retrievedTables={result.retrieved_tables}
              matchedMetrics={result.matched_metrics}
              retryCount={result.retry_count}
              selfCorrected={result.self_corrected}
            />

            {/* (b) Interactive Auto-Selected Chart */}
            <ChartPanel chart={result.chart} rows={result.rows} />

            {/* (c) Data Table */}
            <DataTable
              columns={result.columns}
              rows={result.rows}
              truncated={result.truncated}
            />
          </div>
        )}
      </main>

      <DatasetModal
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        onUploaded={handleDatasetUploaded}
        storageBackend={health?.storage_backend || "sqlite"}
        hasActiveCustom={Boolean(health?.is_custom_dataset)}
      />
    </div>
  );
}
