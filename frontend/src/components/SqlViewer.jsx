import React, { useMemo, useState } from "react";
import { Check, ChevronDown, ChevronRight, Code2, Copy, RefreshCw, ShieldCheck } from "lucide-react";

const SQL_KEYWORDS = new Set([
  "SELECT", "FROM", "WHERE", "JOIN", "LEFT", "RIGHT", "INNER", "OUTER", "FULL",
  "ON", "AS", "GROUP", "BY", "ORDER", "HAVING", "LIMIT", "OFFSET", "WITH",
  "AND", "OR", "NOT", "IN", "IS", "NULL", "CASE", "WHEN", "THEN", "ELSE", "END",
  "DISTINCT", "ASC", "DESC", "UNION", "ALL", "OVER", "PARTITION", "ROWS", "BETWEEN",
  "CAST", "REAL", "INTEGER", "TEXT", "COALESCE", "NULLIF", "ROUND", "SUM", "COUNT",
  "AVG", "MIN", "MAX", "ROW_NUMBER", "RANK", "DENSE_RANK", "LAG", "LEAD", "STRFTIME",
  "JULIANDAY", "EXTRACT", "DATE_TRUNC", "TO_CHAR", "LIKE", "ILIKE", "EXISTS",
]);

function highlightSql(sql) {
  const tokenRegex = /(\/\*[\s\S]*?\*\/|'(?:''|[^'])*'|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b|--[^\n]*|\s+|[^\sA-Za-z0-9_']+)/g;
  const parts = sql.match(tokenRegex) || [sql];

  return parts.map((token, idx) => {
    if (token.startsWith("'")) {
      return (
        <span key={idx} className="text-emerald-700">
          {token}
        </span>
      );
    }
    if (token.startsWith("--") || token.startsWith("/*")) {
      return (
        <span key={idx} className="text-slate-400 italic">
          {token}
        </span>
      );
    }
    if (/^\d+(?:\.\d+)?$/.test(token)) {
      return (
        <span key={idx} className="text-amber-700">
          {token}
        </span>
      );
    }
    if (SQL_KEYWORDS.has(token.toUpperCase())) {
      return (
        <span key={idx} className="text-sky-700 font-semibold">
          {token}
        </span>
      );
    }
    return (
      <span key={idx} className="text-slate-800">
        {token}
      </span>
    );
  });
}

export default function SqlViewer({ sql, dialect, retrievedTables = [], matchedMetrics = [], retryCount = 0, selfCorrected = false }) {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);

  const highlighted = useMemo(() => highlightSql(sql || ""), [sql]);

  const handleCopy = async (e) => {
    e.stopPropagation();
    await navigator.clipboard.writeText(sql);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
      <div
        role="button"
        tabIndex={0}
        onClick={() => setOpen((prev) => !prev)}
        onKeyDown={(e) => e.key === "Enter" && setOpen((prev) => !prev)}
        className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 cursor-pointer hover:bg-slate-50 transition-colors"
      >
        <div className="flex items-center gap-2.5">
          {open ? (
            <ChevronDown className="w-4 h-4 text-slate-400" />
          ) : (
            <ChevronRight className="w-4 h-4 text-slate-400" />
          )}
          <Code2 className="w-4 h-4 text-sky-600" />
          <span className="text-sm font-medium text-slate-800">Generated SQL</span>
          <span className="text-[11px] uppercase tracking-wider px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-200">
            {dialect}
          </span>
          <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200">
            <ShieldCheck className="w-3 h-3" /> Read-Only Verified
          </span>
          {selfCorrected && (
            <span className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200">
              <RefreshCw className="w-3 h-3" /> Self-Corrected ({retryCount}x)
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          <div className="hidden md:flex flex-wrap items-center gap-1.5">
            {retrievedTables.map((tbl) => (
              <span
                key={tbl}
                className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-100 text-slate-600 border border-slate-200"
              >
                {tbl}
              </span>
            ))}
          </div>
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-md bg-slate-50 hover:bg-slate-100 text-slate-700 border border-slate-200 transition-colors"
          >
            {copied ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
            {copied ? "Copied" : "Copy"}
          </button>
        </div>
      </div>

      {open && (
        <div className="border-t border-slate-200 bg-slate-50/80 p-4">
          {matchedMetrics.length > 0 && (
            <div className="mb-3 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
              <span>RAG Metrics:</span>
              {matchedMetrics.map((m) => (
                <span key={m} className="px-2 py-0.5 rounded bg-sky-50 text-sky-700 border border-sky-200">
                  {m}
                </span>
              ))}
            </div>
          )}
          <pre className="font-mono text-xs sm:text-[13px] leading-relaxed overflow-x-auto whitespace-pre-wrap break-words">
            <code>{highlighted}</code>
          </pre>
        </div>
      )}
    </div>
  );
}
