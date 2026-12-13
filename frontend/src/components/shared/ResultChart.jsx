import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { formatValue } from "@/lib/utils";

const isNumber = (v) => typeof v === "number";
const hidden = (v) => typeof v === "string" && (v === "[MASKED]" || v.startsWith("suppressed (n <"));

// Does this result make a sensible chart? One label column + one number column, 2 to 40 rows.
function findChart(columns, rows) {
  const usable = rows.filter((row) => !columns.some((c) => hidden(row[c])));
  if (usable.length < 2 || usable.length > 40) return null;
  const numbers = columns.filter((c) => usable.every((row) => row[c] === null || isNumber(row[c])));
  const labels = columns.filter((c) => !numbers.includes(c));
  const time = columns.find((c) => /year|month|decade|date|week/i.test(c));
  const x = time || labels[0] || numbers[0];
  const values = numbers.filter((c) => c !== x && !/(^|_)id$/i.test(c));
  if (!x || !values.length) return null;
  return { data: usable, x, values, isTime: Boolean(time) };
}

export function ResultChart({ columns, rows }) {
  const chart = findChart(columns, rows);
  const [chosen, setChosen] = useState(null);
  const [kind, setKind] = useState(null);
  if (!chart) return null;

  const y = chart.values.includes(chosen) ? chosen : chart.values[0];
  const type = kind || (chart.isTime ? "line" : "bar");
  const Chart = type === "line" ? LineChart : BarChart;

  return (
    <div className="border-t px-4 py-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium">
          {y} by {chart.x}
        </h3>
        <div className="flex flex-wrap gap-2">
          {chart.values.length > 1 &&
            chart.values.map((c) => (
              <Button key={c} size="sm" aria-pressed={c === y} variant={c === y ? "primary" : "outline"} onClick={() => setChosen(c)}>
                {c}
              </Button>
            ))}
          <Button size="sm" variant="ghost" onClick={() => setKind(type === "line" ? "bar" : "line")}>
            Show as {type === "line" ? "bars" : "line"}
          </Button>
        </div>
      </div>
      <div className="h-72">
        <ResponsiveContainer width="100%" height="100%">
          <Chart data={chart.data} margin={{ left: 4, right: 12, top: 8 }}>
            <CartesianGrid vertical={false} stroke="var(--border)" />
            <XAxis dataKey={chart.x} tick={{ fill: "var(--muted-foreground)", fontSize: 12 }} stroke="var(--border)" minTickGap={12} />
            <YAxis
              tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
              stroke="transparent"
              width={64}
              tickFormatter={(v) => v.toLocaleString("en", { notation: "compact" })}
            />
            <Tooltip
              formatter={(v) => formatValue(v)}
              cursor={{ fill: "var(--muted)", stroke: "var(--border)" }}
              contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, color: "var(--foreground)" }}
              itemStyle={{ color: "var(--foreground)" }}
            />
            {type === "line" ? (
              <Line dataKey={y} stroke="var(--chart-1)" strokeWidth={2} dot={{ r: 4, fill: "var(--chart-1)" }} isAnimationActive={false} />
            ) : (
              <Bar dataKey={y} fill="var(--chart-1)" radius={[4, 4, 0, 0]} maxBarSize={44} isAnimationActive={false} />
            )}
          </Chart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
