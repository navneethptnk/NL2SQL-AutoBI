import React, { useMemo, useState } from "react";
import { ArrowDownUp, Download, Table as TableIcon } from "lucide-react";

export default function DataTable({ columns = [], rows = [], truncated = false }) {
  const [sortConfig, setSortConfig] = useState({ key: null, direction: "desc" });

  const sortedRows = useMemo(() => {
    if (!sortConfig.key) return rows;
    const { key, direction } = sortConfig;
    return [...rows].sort((a, b) => {
      const av = a[key];
      const bv = b[key];
      if (av === null || av === undefined) return 1;
      if (bv === null || bv === undefined) return -1;
      if (typeof av === "number" && typeof bv === "number") {
        return direction === "asc" ? av - bv : bv - av;
      }
      return direction === "asc"
        ? String(av).localeCompare(String(bv))
        : String(bv).localeCompare(String(av));
    });
  }, [rows, sortConfig]);

  const handleSort = (col) => {
    setSortConfig((prev) => ({
      key: col,
      direction: prev.key === col && prev.direction === "desc" ? "asc" : "desc",
    }));
  };

  const handleDownloadCsv = () => {
    const escape = (val) => {
      const s = val === null || val === undefined ? "" : String(val);
      return `"${s.replace(/"/g, '""')}"`;
    };
    const header = columns.map(escape).join(",");
    const body = sortedRows.map((row) => columns.map((c) => escape(row[c])).join(",")).join("\n");
    const blob = new Blob([`${header}\n${body}`], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "nl2sql_results.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 border-b border-slate-200 bg-white">
        <div className="flex items-center gap-2">
          <TableIcon className="w-4 h-4 text-sky-600" />
          <h3 className="text-sm font-semibold text-slate-900">Query Results</h3>
          <span className="text-xs text-slate-500">
            {rows.length} {rows.length === 1 ? "row" : "rows"}
            {truncated ? " (capped)" : ""}
          </span>
        </div>

        {rows.length > 0 && (
          <button
            type="button"
            onClick={handleDownloadCsv}
            className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-md bg-slate-50 hover:bg-slate-100 text-slate-700 border border-slate-200 transition-colors"
          >
            <Download className="w-3.5 h-3.5" />
            Export CSV
          </button>
        )}
      </div>

      {rows.length === 0 ? (
        <div className="p-8 text-center text-sm text-slate-500">No rows returned.</div>
      ) : (
        <div className="overflow-x-auto max-h-[420px]">
          <table className="w-full text-left border-collapse text-xs sm:text-sm">
            <thead className="sticky top-0 bg-slate-50/95 backdrop-blur border-b border-slate-200 z-10">
              <tr>
                {columns.map((col) => (
                  <th
                    key={col}
                    onClick={() => handleSort(col)}
                    className="px-4 py-2.5 font-medium text-slate-600 cursor-pointer hover:text-sky-600 whitespace-nowrap select-none"
                  >
                    <span className="inline-flex items-center gap-1">
                      {col}
                      <ArrowDownUp className="w-3 h-3 text-slate-400" />
                    </span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {sortedRows.map((row, rIdx) => (
                <tr key={rIdx} className="hover:bg-slate-50/80 transition-colors">
                  {columns.map((col) => {
                    const val = row[col];
                    return (
                      <td key={col} className="px-4 py-2.5 whitespace-nowrap text-slate-800 font-mono text-xs">
                        {val === null || val === undefined ? (
                          <span className="text-slate-400 italic">NULL</span>
                        ) : typeof val === "number" ? (
                          val.toLocaleString()
                        ) : (
                          String(val)
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
