"use client";

import React, { useState } from 'react';
import { Search, ChevronLeft, ChevronRight, Download } from 'lucide-react';
import { QueryPlan } from '@/services/api';

interface ResultsTableProps {
  columns: string[];
  rows: Record<string, any>[];
  rowCount: number;
  truncated?: boolean;
  executionTimeMs: number;
  plan?: QueryPlan | null;
  onExportClick: () => void;
}

export default function ResultsTable({
  columns,
  rows,
  rowCount,
  truncated,
  executionTimeMs,
  plan,
  onExportClick
}: ResultsTableProps) {
  const [searchTerm, setSearchTerm] = useState('');
  const [currentPage, setCurrentPage] = useState(1);
  const pageSize = 10;

  // Filter rows based on search term
  const filteredRows = rows.filter((row) =>
    columns.some((col) => {
      const val = row[col];
      return val !== null && val !== undefined && String(val).toLowerCase().includes(searchTerm.toLowerCase());
    })
  );

  const totalPages = Math.max(1, Math.ceil(filteredRows.length / pageSize));
  const paginatedRows = filteredRows.slice((currentPage - 1) * pageSize, currentPage * pageSize);

  return (
    <section aria-labelledby="results-title" className="panel overflow-hidden">
      {/* The reading: how many rows came back and how long the database took */}
      <div className="flex flex-wrap items-end justify-between gap-4 px-4 py-4 border-b border-rule">
        <div className="flex items-end gap-6">
          <div>
            <h3 id="results-title" className="text-sm text-muted mb-2">Rows returned</h3>
            <p className="reading text-5xl text-cool">{rowCount.toLocaleString()}</p>
          </div>
          <div>
            <p className="text-sm text-muted mb-2">Database time</p>
            <p className="reading text-2xl text-ink-2">
              {executionTimeMs}
              <span className="text-base text-muted"> ms</span>
            </p>
          </div>
          {plan && (
            <div title="PostgreSQL planner estimate (EXPLAIN): a unitless measure of the work the query needs">
              <p className="text-sm text-muted mb-2">Planner cost</p>
              <p className="reading text-2xl text-ink-2">{plan.total_cost.toLocaleString()}</p>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="w-4 h-4 text-muted absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" aria-hidden="true" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => {
                setSearchTerm(e.target.value);
                setCurrentPage(1);
              }}
              name="result-filter"
              aria-label="Filter result rows"
              autoComplete="off"
              placeholder="Filter rows…"
              className="field pl-8 w-44"
            />
          </div>
          <button onClick={onExportClick} className="btn">
            <Download className="w-4 h-4" aria-hidden="true" />
            <span>Export</span>
          </button>
        </div>
      </div>

      {plan && (
        <p className="px-4 py-2 border-b border-rule text-sm text-muted">
          Plan: {plan.scan_count} table {plan.scan_count === 1 ? 'read' : 'reads'}
          {plan.seq_scans.length > 0 && (
            <>, full scan of <span className="measured text-ink-2" translate="no">{plan.seq_scans.join(', ')}</span></>
          )}
          {plan.index_scans.length > 0 && (
            <>, index on <span className="measured text-ink-2" translate="no">{plan.index_scans.join(', ')}</span></>
          )}
          , largest step about <span className="measured text-ink-2">{plan.largest_step_rows.toLocaleString()}</span> rows
        </p>
      )}

      {truncated && (
        <p role="status" className="px-4 py-3 border-b border-rule bg-paper-3 text-sm text-ink-2">
          Showing only the first <span className="measured">{rowCount}</span> rows. The query returned more; add a filter or LIMIT to narrow it.
        </p>
      )}

      <div className="overflow-auto max-h-[440px] overscroll-contain">
        {columns.length === 0 || paginatedRows.length === 0 ? (
          <p className="px-4 py-12 text-sm text-muted text-center">
            {searchTerm ? 'No rows match this filter. Clear it to see every row.' : 'The query ran but returned no rows.'}
          </p>
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                {columns.map((col, idx) => (
                  <th key={idx} scope="col" translate="no" className={typeof rows[0]?.[col] === 'number' ? '!text-right' : ''}>{col}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {paginatedRows.map((row, rIdx) => (
                <tr key={rIdx}>
                  {columns.map((col, cIdx) => {
                    const val = row[col];
                    const isNum = typeof val === 'number';
                    return (
                      <td key={cIdx} className={`whitespace-nowrap ${isNum ? 'measured text-right' : ''}`}>
                        {val === null || val === undefined ? <span className="text-muted">null</span> : String(val)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {totalPages > 1 && (
        <nav aria-label="Result pages" className="flex items-center justify-between px-4 py-2 border-t border-rule text-sm text-muted">
          <span>
            Page <span className="measured text-ink-2">{currentPage}</span> of <span className="measured text-ink-2">{totalPages}</span>
          </span>
          <div className="flex items-center gap-1">
            <button
              onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
              disabled={currentPage === 1}
              aria-label="Previous page"
              className="btn btn--quiet btn--sm"
            >
              <ChevronLeft className="w-4 h-4" aria-hidden="true" />
            </button>
            <button
              onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
              disabled={currentPage === totalPages}
              aria-label="Next page"
              className="btn btn--quiet btn--sm"
            >
              <ChevronRight className="w-4 h-4" aria-hidden="true" />
            </button>
          </div>
        </nav>
      )}
    </section>
  );
}
