"use client";

import React, { useState } from 'react';
import {
  BarChart, Bar, LineChart, Line, PieChart, Pie, AreaChart, Area,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer, Cell
} from 'recharts';

interface VisualizerProps {
  columns: string[];
  rows: Record<string, any>[];
  visualizationConfig?: {
    recommended_chart: 'bar' | 'pie' | 'line' | 'area' | 'table';
    x_axis: string;
    y_axis: string[];
    numeric_columns: string[];
    string_columns: string[];
  };
}

// Colours come from the theme tokens in globals.css (--chart-1 … --chart-6)
const COLORS = ['var(--chart-1)', 'var(--chart-2)', 'var(--chart-3)', 'var(--chart-4)', 'var(--chart-5)', 'var(--chart-6)'];
const MAX_CHART_POINTS = 50;
const MAX_PIE_SLICES = 12;

const CHART_TYPES = [
  { id: 'bar', label: 'Bar' },
  { id: 'line', label: 'Line' },
  { id: 'area', label: 'Area' },
  { id: 'pie', label: 'Pie' },
] as const;

const AXIS = { stroke: 'var(--color-muted)', fontSize: 12, tickLine: false };
const GRID = { strokeDasharray: '2 4', stroke: 'var(--color-rule)', vertical: false };
const TOOLTIP = {
  contentStyle: {
    backgroundColor: 'var(--color-paper-3)',
    border: '1px solid var(--color-rule-2)',
    borderRadius: 'var(--radius-control)',
    color: 'var(--color-ink)',
    fontSize: 13,
  },
  cursor: { fill: 'var(--color-paper-3)' },
};
const LEGEND = { wrapperStyle: { fontSize: 13, color: 'var(--color-muted)', paddingTop: 8 } };

export default function Visualizer({ columns, rows, visualizationConfig }: VisualizerProps) {
  const [chartType, setChartType] = useState<'bar' | 'line' | 'pie' | 'area'>(
    (visualizationConfig?.recommended_chart as any) || 'bar'
  );

  if (!rows || rows.length === 0 || !columns || columns.length === 0) {
    return null;
  }

  // Determine X Axis and Y Axes
  const xAxisKey = visualizationConfig?.x_axis || columns.find((c) => typeof rows[0][c] === 'string') || columns[0];
  const yAxisKeys = visualizationConfig?.y_axis?.length
    ? visualizationConfig.y_axis
    : columns.filter((c) => c !== xAxisKey && typeof rows[0][c] === 'number');

  if (yAxisKeys.length === 0) {
    return (
      <section className="panel px-4 py-6">
        <p className="text-sm text-muted">No numeric column in this result, so there is nothing to chart. The table above has every row.</p>
      </section>
    );
  }

  // Charts become unreadable with many points (pie labels spill over the page), so plot only the first few
  const maxPoints = chartType === 'pie' ? MAX_PIE_SLICES : MAX_CHART_POINTS;
  const chartRows = rows.slice(0, maxPoints);
  const margin = { top: 8, right: 16, left: 0, bottom: 8 };

  return (
    <section aria-labelledby="chart-title" className="panel">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 border-b border-rule">
        <h3 id="chart-title" className="text-base text-ink">
          Chart of <span className="measured text-cool" translate="no">{yAxisKeys.join(', ')}</span> by{' '}
          <span className="measured text-cool" translate="no">{xAxisKey}</span>
        </h3>

        <div role="group" aria-label="Chart type" className="inline-flex p-0.5 rounded-[var(--radius-control)] border border-rule bg-paper-3">
          {CHART_TYPES.map((t) => (
            <button
              key={t.id}
              onClick={() => setChartType(t.id)}
              aria-label={`${t.label} chart`}
              aria-pressed={chartType === t.id}
              className={`min-h-8 px-3 rounded-[calc(var(--radius-control)-2px)] text-sm font-medium transition-colors duration-[var(--dur-short)] ${
                chartType === t.id ? 'bg-paper-2 text-ink border border-rule-2' : 'text-muted hover:text-ink border border-transparent'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {rows.length > maxPoints && (
        <p className="px-4 pt-3 text-sm text-muted">
          The chart shows the first <span className="measured">{maxPoints}</span> of <span className="measured">{rows.length}</span> rows. The table has all of them.
        </p>
      )}

      <div className="w-full h-80 px-2 py-3">
        <ResponsiveContainer width="100%" height="100%">
          {chartType === 'bar' ? (
            <BarChart data={chartRows} margin={margin}>
              <CartesianGrid {...GRID} />
              <XAxis dataKey={xAxisKey} {...AXIS} />
              <YAxis {...AXIS} />
              <Tooltip {...TOOLTIP} />
              {yAxisKeys.length > 1 && <Legend {...LEGEND} />}
              {yAxisKeys.map((yKey, idx) => (
                <Bar key={yKey} dataKey={yKey} fill={COLORS[idx % COLORS.length]} radius={[3, 3, 0, 0]} maxBarSize={48} />
              ))}
            </BarChart>
          ) : chartType === 'line' ? (
            <LineChart data={chartRows} margin={margin}>
              <CartesianGrid {...GRID} />
              <XAxis dataKey={xAxisKey} {...AXIS} />
              <YAxis {...AXIS} />
              <Tooltip {...TOOLTIP} cursor={{ stroke: 'var(--color-rule-2)' }} />
              {yAxisKeys.length > 1 && <Legend {...LEGEND} />}
              {yAxisKeys.map((yKey, idx) => (
                <Line key={yKey} type="monotone" dataKey={yKey} stroke={COLORS[idx % COLORS.length]} strokeWidth={2} dot={{ r: 3 }} />
              ))}
            </LineChart>
          ) : chartType === 'area' ? (
            <AreaChart data={chartRows} margin={margin}>
              <CartesianGrid {...GRID} />
              <XAxis dataKey={xAxisKey} {...AXIS} />
              <YAxis {...AXIS} />
              <Tooltip {...TOOLTIP} cursor={{ stroke: 'var(--color-rule-2)' }} />
              {yAxisKeys.length > 1 && <Legend {...LEGEND} />}
              {yAxisKeys.map((yKey, idx) => (
                <Area
                  key={yKey}
                  type="monotone"
                  dataKey={yKey}
                  stroke={COLORS[idx % COLORS.length]}
                  fill={COLORS[idx % COLORS.length]}
                  fillOpacity={0.18}
                />
              ))}
            </AreaChart>
          ) : (
            <PieChart>
              <Tooltip {...TOOLTIP} />
              <Legend {...LEGEND} />
              <Pie
                data={chartRows}
                dataKey={yAxisKeys[0]}
                nameKey={xAxisKey}
                cx="50%"
                cy="50%"
                outerRadius={95}
                stroke="var(--color-paper-2)"
                label
              >
                {chartRows.map((_, index) => (
                  <Cell key={`cell-${index}`} fill={COLORS[index % COLORS.length]} />
                ))}
              </Pie>
            </PieChart>
          )}
        </ResponsiveContainer>
      </div>
    </section>
  );
}
