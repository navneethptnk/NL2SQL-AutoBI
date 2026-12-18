import React, { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { BarChart3, LineChart as LineIcon, PieChart as PieIcon } from "lucide-react";

const COLORS = ["#0284c7", "#4f46e5", "#059669", "#d97706", "#db2777", "#e11d48", "#0d9488"];

function formatCompact(val) {
  if (typeof val !== "number") return val;
  if (Math.abs(val) >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`;
  if (Math.abs(val) >= 1_000) return `${(val / 1_000).toFixed(1)}K`;
  return Number.isInteger(val) ? String(val) : val.toFixed(2);
}

function CustomTooltip({ active, payload, label }) {
  if (!active || !payload || payload.length === 0) return null;
  return (
    <div className="rounded-lg border border-slate-200 bg-white/95 px-3 py-2 shadow-lg text-xs">
      <p className="font-medium text-slate-900 mb-1">{String(label ?? payload[0]?.name ?? "")}</p>
      {payload.map((entry, i) => (
        <div key={i} className="flex items-center justify-between gap-4 text-slate-600">
          <span className="flex items-center gap-1.5">
            <span
              className="inline-block w-2 h-2 rounded-full"
              style={{ backgroundColor: entry.color || COLORS[i % COLORS.length] }}
            />
            {entry.name}
          </span>
          <span className="font-mono font-semibold text-slate-900">
            {typeof entry.value === "number" ? entry.value.toLocaleString() : entry.value}
          </span>
        </div>
      ))}
    </div>
  );
}

export default function ChartPanel({ chart, rows }) {
  const [activeType, setActiveType] = useState(chart?.chart_type || "bar");

  useEffect(() => {
    setActiveType(chart?.chart_type || "bar");
  }, [chart]);

  if (!chart || !rows || rows.length === 0) {
    return null;
  }

  const hasAxis = chart.x_key && chart.y_keys && chart.y_keys.length > 0;
  if (!hasAxis || chart.chart_type === "table") {
    return (
      <div className="rounded-xl border border-slate-200 bg-white shadow-sm p-5">
        <div className="flex items-center justify-between mb-2">
          <h3 className="text-sm font-semibold text-slate-900">{chart.title}</h3>
          <span className="text-xs text-slate-500">KPI / Tabular Summary</span>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 mt-3">
          {Object.entries(rows[0]).map(([k, v]) => (
            <div key={k} className="rounded-lg border border-slate-200 bg-slate-50/80 p-3.5">
              <div className="text-[11px] uppercase tracking-wider text-slate-500">
                {k.replace(/_/g, " ")}
              </div>
              <div className="mt-1 text-xl font-semibold font-mono text-sky-600">
                {typeof v === "number" ? v.toLocaleString() : String(v ?? "—")}
              </div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  const chartData = rows.slice(0, 30);
  const primaryY = chart.y_keys[0];
  const hasNegativeValues = chartData.some((r) => typeof r[primaryY] === "number" && r[primaryY] < 0);
  const truncateLabel = (v) => {
    const s = String(v ?? "");
    return s.length > 18 ? `${s.slice(0, 16)}…` : s;
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-white shadow-sm p-5">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">{chart.title}</h3>
          {chart.reason && <p className="text-xs text-slate-500 mt-0.5">{chart.reason}</p>}
        </div>

        <div className="inline-flex items-center rounded-lg border border-slate-200 bg-slate-100 p-0.5">
          {[
            { id: "bar", label: "Bar", Icon: BarChart3 },
            { id: "line", label: "Line", Icon: LineIcon },
            { id: "pie", label: "Pie", Icon: PieIcon },
          ].map(({ id, label, Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setActiveType(id)}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs transition-colors ${
                activeType === id
                  ? "bg-white text-sky-600 font-medium shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className="h-80 w-full">
        <ResponsiveContainer width="100%" height="100%">
          {activeType === "line" ? (
            <LineChart data={chartData} margin={{ top: 8, right: 16, left: 4, bottom: 16 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis
                dataKey={chart.x_key}
                stroke="#94a3b8"
                tick={{ fill: "#475569", fontSize: 11 }}
                tickMargin={8}
              />
              <YAxis
                stroke="#94a3b8"
                tick={{ fill: "#475569", fontSize: 11 }}
                tickFormatter={formatCompact}
              />
              <Tooltip content={<CustomTooltip />} />
              <Legend wrapperStyle={{ fontSize: "12px", color: "#334155" }} />
              {chart.series.map((s, idx) => (
                <Line
                  key={s.key}
                  type="monotone"
                  dataKey={s.key}
                  name={s.label}
                  stroke={COLORS[idx % COLORS.length]}
                  strokeWidth={2.2}
                  dot={{ r: 3 }}
                  activeDot={{ r: 5 }}
                />
              ))}
            </LineChart>
          ) : activeType === "pie" ? (
            hasNegativeValues ? (
              <div className="h-full flex items-center justify-center text-xs text-slate-500">
                Pie chart requires non-negative values; switch to Bar or Line view.
              </div>
            ) : (
              <PieChart>
                <Tooltip content={<CustomTooltip />} />
                <Legend wrapperStyle={{ fontSize: "12px", color: "#334155" }} />
                <Pie
                  data={chartData.slice(0, 10)}
                  dataKey={primaryY}
                  nameKey={chart.x_key}
                  cx="50%"
                  cy="50%"
                  innerRadius={58}
                  outerRadius={112}
                  paddingAngle={2}
                >
                  {chartData.slice(0, 10).map((_entry, index) => (
                    <Cell key={`cell-${index}`} fill={COLORS[index % COLORS.length]} />
                  ))}
                </Pie>
              </PieChart>
            )
          ) : (
            <BarChart data={chartData} margin={{ top: 8, right: 16, left: 4, bottom: 24 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
              <XAxis
                dataKey={chart.x_key}
                stroke="#94a3b8"
                tick={{ fill: "#475569", fontSize: 11 }}
                interval={chartData.length > 15 ? "preserveStartEnd" : 0}
                tickFormatter={truncateLabel}
                angle={chartData.length > 7 ? -22 : 0}
                textAnchor={chartData.length > 7 ? "end" : "middle"}
                height={chartData.length > 7 ? 60 : 32}
              />
              <YAxis
                stroke="#94a3b8"
                tick={{ fill: "#475569", fontSize: 11 }}
                tickFormatter={formatCompact}
              />
              <Tooltip content={<CustomTooltip />} />
              <Legend wrapperStyle={{ fontSize: "12px", color: "#334155" }} />
              {chart.series.map((s, idx) => (
                <Bar
                  key={s.key}
                  dataKey={s.key}
                  name={s.label}
                  fill={COLORS[idx % COLORS.length]}
                  radius={[4, 4, 0, 0]}
                />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}
