"use client";

import React, { useState, useEffect, useMemo } from 'react';
import Navbar from '@/components/Navbar';
import SiteFooter from '@/components/SiteFooter';
import RagImpactPanel from '@/components/RagImpactPanel';
import Link from 'next/link';
import { Play, RefreshCw, Search, ChevronDown, ChevronUp, Copy, Check } from 'lucide-react';
import staticBenchmarkData from '@/data/benchmark.json';
import {
  fetchBenchmarks, fetchBenchmarkStatus, triggerBenchmarkRun,
  BenchmarkReport, BenchmarkCase
} from '@/services/api';

function CaseRecordsTable({
  records,
  columns,
  rowCount,
  prompt
}: {
  records?: Record<string, any>[];
  columns?: string[];
  rowCount?: number;
  sqlQuery: string;
  prompt: string;
}) {
  const [searchTerm, setSearchTerm] = useState('');
  const [page, setPage] = useState(1);
  const pageSize = 8;

  const displayCols = columns && columns.length > 0
    ? columns
    : (records && records.length > 0 ? Object.keys(records[0]) : []);

  const filtered = (records || []).filter(r => {
    if (!searchTerm.trim()) return true;
    const q = searchTerm.toLowerCase();
    return Object.values(r).some(val => String(val).toLowerCase().includes(q));
  });

  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const paginated = filtered.slice((page - 1) * pageSize, page * pageSize);

  return (
    <div className="panel overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 border-b border-rule">
        <h4 className="text-base text-ink">
          Database records output{' '}
          <span className="text-sm text-muted ml-1">
            <span className="measured text-cool">{rowCount || records?.length || 0}</span> rows from PostgreSQL
          </span>
        </h4>
        <div className="flex items-center gap-2">
          {records && records.length > 0 && (
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => {
                setSearchTerm(e.target.value);
                setPage(1);
              }}
              name="record-filter"
              aria-label="Filter records"
              autoComplete="off"
              placeholder="Filter records…"
              className="field btn--sm !min-h-8 w-40"
            />
          )}
          <Link
            href={`/?prompt=${encodeURIComponent(prompt)}`}
            className="btn btn--sm"
            title="Open query in Workspace to see charts & visual analytics"
          >
            Open in Workspace
          </Link>
        </div>
      </div>

      {(!records || records.length === 0) ? (
        <p className="px-4 py-8 text-sm text-muted">No records returned or query produced an empty result set.</p>
      ) : (
        <>
          <div className="overflow-auto max-h-[280px] overscroll-contain">
            <table className="data-table">
              <thead>
                <tr>
                  {displayCols.map((col, idx) => (
                    <th key={idx} scope="col" translate="no">{col}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {paginated.map((row, rIdx) => (
                  <tr key={rIdx}>
                    {displayCols.map((col, cIdx) => (
                      <td key={cIdx} className={`whitespace-nowrap ${typeof row[col] === 'number' ? 'measured text-right' : ''}`}>
                        {String(row[col] ?? '')}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {totalPages > 1 && (
            <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 border-t border-rule text-sm text-muted">
              <span>
                Showing <span className="measured">{(page - 1) * pageSize + 1}</span> to{' '}
                <span className="measured">{Math.min(filtered.length, page * pageSize)}</span> of{' '}
                <span className="measured">{filtered.length}</span> records
              </span>
              <div className="flex items-center gap-2">
                <button disabled={page <= 1} onClick={() => setPage(p => p - 1)} className="btn btn--sm">Previous</button>
                <span className="measured">{page} / {totalPages}</span>
                <button disabled={page >= totalPages} onClick={() => setPage(p => p + 1)} className="btn btn--sm">Next</button>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default function BenchmarksPage() {
  const [data, setData] = useState<BenchmarkReport>(staticBenchmarkData as unknown as BenchmarkReport);
  const [loading, setLoading] = useState<boolean>(false);
  const [isRunning, setIsRunning] = useState<boolean>(false);
  const [liveStatus, setLiveStatus] = useState<any>(null);
  const [selectedDomain, setSelectedDomain] = useState<string>('All');
  const [selectedDiff, setSelectedDiff] = useState<string>('All');
  const [selectedStatus, setSelectedStatus] = useState<string>('All');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // Load benchmark metrics from backend on mount
  const loadBenchmarks = async () => {
    setLoading(true);
    try {
      const res = await fetchBenchmarks();
      if (res && res.metrics) {
        if (res.cases && res.cases.length > 0) {
          setData(res);
        } else {
          setData(prev => ({
            ...res,
            cases: (prev.cases && prev.cases.length > 0) ? prev.cases : (staticBenchmarkData as any).cases,
            total_cases: (prev.cases && prev.cases.length > 0) ? prev.cases.length : (staticBenchmarkData as any).total_cases
          }));
        }
        if (res.is_running) {
          setIsRunning(true);
        }
      }
    } catch (err) {
      console.warn("Could not fetch live benchmarks from API, using bundled data:", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadBenchmarks();
  }, []);

  // Poll while running
  useEffect(() => {
    let interval: NodeJS.Timeout | null = null;
    if (isRunning) {
      interval = setInterval(async () => {
        try {
          const status = await fetchBenchmarkStatus();
          setLiveStatus(status);
          if (status && !status.is_running) {
            setIsRunning(false);
            loadBenchmarks();
          }
        } catch (e) {
          console.error("Error polling benchmark status:", e);
        }
      }, 1500);
    }
    return () => {
      if (interval) clearInterval(interval);
    };
  }, [isRunning]);

  const handleStartRun = async () => {
    if (isRunning) return;
    setIsRunning(true);
    try {
      await triggerBenchmarkRun();
    } catch (err) {
      console.error("Failed to trigger benchmark run:", err);
      setIsRunning(false);
    }
  };

  const handleCopy = (id: string, text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  const metrics = data?.metrics || {
    execution_accuracy: 0.967,
    generation_success_rate: 1.0,
    column_match_rate: 0.80,
    exact_match_rate: 0.367,
    avg_latency_ms: 2362,
    blocked_count: 0
  };

  const cases = data?.cases || [];
  const totalCases = data?.total_cases || cases.length;

  const toPct = (val: number) => ((val || 0) * 100).toFixed(1) + '%';

  // Domain counts for the filter
  const domainCounts = useMemo(() => {
    const counts: Record<string, number> = { All: cases.length };
    cases.forEach((c: BenchmarkCase) => {
      if (c.domain) {
        counts[c.domain] = (counts[c.domain] || 0) + 1;
      }
    });
    return counts;
  }, [cases]);

  // Filter cases
  const filteredCases = useMemo(() => {
    return cases.filter((c: BenchmarkCase) => {
      if (selectedDomain !== 'All' && c.domain?.trim().toLowerCase() !== selectedDomain.trim().toLowerCase()) return false;
      if (selectedDiff !== 'All' && c.difficulty?.trim().toLowerCase() !== selectedDiff.trim().toLowerCase()) return false;
      if (selectedStatus === 'Passed' && !c.exec_accuracy) return false;
      if (selectedStatus === 'Failed' && c.exec_accuracy) return false;
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase();
        const pMatch = c.prompt.toLowerCase().includes(q);
        const sMatch = (c.generated_sql || '').toLowerCase().includes(q);
        const idMatch = c.id.toLowerCase().includes(q);
        if (!pMatch && !sMatch && !idMatch) return false;
      }
      return true;
    });
  }, [cases, selectedDomain, selectedDiff, selectedStatus, searchQuery]);

  const domainList = ['All', 'University', 'E-Commerce', 'Corporate', 'Cross-Domain'];
  const runIndex = liveStatus?.current_index || 1;
  const runTotal = liveStatus?.total_cases || totalCases;

  // The secondary readings; execution accuracy leads on its own
  const secondary = [
    {
      label: 'Generation success',
      value: toPct(metrics.generation_success_rate),
      note: <>Zero syntax crashes, <span className="measured">{totalCases}/{totalCases}</span> clean</>,
    },
    {
      label: 'Exact match (EM)',
      value: toPct(metrics.exact_match_rate),
      note: <>Identical SQL syntax, <span className="measured">{Math.round(metrics.exact_match_rate * totalCases)}/{totalCases}</span> strict</>,
      claim: 'Spider EM',
    },
    {
      label: 'Average latency',
      value: `${(metrics.avg_latency_ms || 0).toFixed(0)} ms`,
      note: <>Generation + DB execution</>,
    },
  ];

  return (
    <div className="min-h-screen flex flex-col">
      <Navbar />

      <main id="main" className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-12">
        {/* Head */}
        <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4 pb-6 border-b border-rule">
          <div className="max-w-[60ch]">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <h1 className="text-2xl sm:text-3xl text-ink">AI Accuracy Benchmarks &amp; Records</h1>
              <span className="chip chip--ok">Live</span>
            </div>
            <p className="text-lg text-ink-2 mt-2">
              Spider-standard Text-to-SQL evaluation on 30 cross-domain queries, run on PostgreSQL 16.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button onClick={loadBenchmarks} disabled={loading || isRunning} className="btn" title="Refresh benchmark data from server">
              <RefreshCw className={`w-4 h-4 ${loading ? 'spin' : ''}`} aria-hidden="true" />
              <span>Refresh</span>
            </button>
            <button onClick={handleStartRun} disabled={isRunning} className="btn btn--primary">
              {isRunning ? (
                <>
                  <RefreshCw className="w-4 h-4 spin" aria-hidden="true" />
                  <span>Evaluating {runIndex}/{runTotal}…</span>
                </>
              ) : (
                <>
                  <Play className="w-4 h-4" aria-hidden="true" />
                  <span>Run Live Benchmark</span>
                </>
              )}
            </button>
          </div>
        </div>

        {/* Live run */}
        {isRunning && (
          <section aria-live="polite" className="panel px-4 py-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <span className="text-ink">
                Running the Spider evaluation: case <span className="measured">{runIndex}</span> of <span className="measured">{runTotal}</span>
              </span>
              <span className="measured text-cool">{liveStatus?.current_case_id || 'Evaluating'}</span>
            </div>
            <div
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={runTotal}
              aria-valuenow={runIndex}
              aria-label="Benchmark progress"
              className="w-full h-1.5 bg-rule rounded-full overflow-hidden"
            >
              <div className="h-1.5 bg-cool origin-left transition-transform duration-300" style={{ transform: `scaleX(${Math.min(1, runIndex / runTotal)})` }} />
            </div>
            <p className="measured text-sm text-muted truncate">
              {liveStatus?.current_prompt || 'Generating SQL with Google Gemini AI…'}
            </p>
          </section>
        )}

        {/* Readings: execution accuracy leads, the rest sit beside it */}
        <section aria-label="Benchmark metrics" className="panels grid-cols-1 lg:grid-cols-[1.4fr_1fr_1fr_1fr]">
          <div className="px-5 py-5">
            <div className="flex flex-wrap items-baseline justify-between gap-x-2">
              <h2 className="text-sm text-muted">Execution accuracy</h2>
            </div>
            <p className="reading text-5xl text-cool mt-3">{toPct(metrics.execution_accuracy)}</p>
            <p className="text-sm text-muted mt-3">
              Spider EA metric, <span className="measured text-ok">{Math.round(metrics.execution_accuracy * totalCases)}/{totalCases}</span> passed
            </p>
          </div>
          {secondary.map((m) => (
            <div key={m.label} className="px-5 py-5">
              <div className="flex flex-wrap items-baseline justify-between gap-x-2">
                <h2 className="text-sm text-muted">{m.label}</h2>
                {m.claim && <span className="text-sm text-muted">{m.claim}</span>}
              </div>
              <p className="reading text-3xl mt-3">{m.value}</p>
              <p className="text-sm text-muted mt-3">{m.note}</p>
            </div>
          ))}
        </section>

        <RagImpactPanel />

        {/* Cases */}
        <section aria-labelledby="cases-title" className="space-y-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 id="cases-title" className="text-2xl text-ink">
              Benchmark questions and records{' '}
              <span className="text-base text-muted">
                <span className="measured">{filteredCases.length}</span> of <span className="measured">{totalCases}</span> queries
              </span>
            </h2>
            <span className="text-sm text-muted">
              Last evaluated <span className="measured">{new Date(data?.run_timestamp || Date.now()).toLocaleTimeString()}</span>
            </span>
          </div>

          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
            <div role="group" aria-label="Domain" className="inline-flex flex-wrap gap-1 p-0.5 rounded-[var(--radius-control)] border border-rule bg-paper-3 self-start">
              {domainList.map(dom => (
                <button
                  key={dom}
                  onClick={() => setSelectedDomain(dom)}
                  aria-pressed={selectedDomain === dom}
                  className={`min-h-8 px-3 rounded-[calc(var(--radius-control)-2px)] text-sm font-medium whitespace-nowrap transition-colors duration-[var(--dur-short)] border ${
                    selectedDomain === dom ? 'bg-paper-2 text-ink border-rule-2' : 'text-muted hover:text-ink border-transparent'
                  }`}
                >
                  {dom} <span className="measured text-muted ml-1">{domainCounts[dom] || 0}</span>
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select value={selectedStatus} aria-label="Filter by status" onChange={(e) => setSelectedStatus(e.target.value)} className="field !w-auto">
                <option value="All">All statuses</option>
                <option value="Passed">Passed</option>
                <option value="Failed">Failed</option>
              </select>
              <select value={selectedDiff} aria-label="Filter by difficulty" onChange={(e) => setSelectedDiff(e.target.value)} className="field !w-auto">
                <option value="All">All difficulties</option>
                <option value="easy">Easy</option>
                <option value="medium">Medium</option>
                <option value="hard">Hard</option>
              </select>
              <div className="relative w-full sm:w-64">
                <Search className="w-4 h-4 text-muted absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" aria-hidden="true" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  name="benchmark-search"
                  aria-label="Search prompts, SQL and records"
                  autoComplete="off"
                  placeholder="Search prompt, SQL, or ID…"
                  className="field pl-8"
                />
              </div>
            </div>
          </div>

          <div className="panel overflow-x-auto">
            {filteredCases.length === 0 ? (
              <div className="px-5 py-8">
                <p className="text-base text-ink">No questions match these filters.</p>
                <button
                  onClick={() => { setSelectedDomain('All'); setSelectedDiff('All'); setSelectedStatus('All'); setSearchQuery(''); }}
                  className="btn mt-3"
                >
                  Reset Filters
                </button>
              </div>
            ) : (
              <table className="data-table">
                <thead>
                  <tr>
                    <th scope="col" className="w-[90px]">Status</th>
                    <th scope="col" className="w-[90px]">ID</th>
                    <th scope="col" className="w-[110px]">Domain</th>
                    <th scope="col" className="w-[90px]">Difficulty</th>
                    <th scope="col">Natural language prompt</th>
                    <th scope="col" className="w-[90px] !text-right">Records</th>
                    <th scope="col" className="w-[90px] !text-right">Latency</th>
                    <th scope="col" className="w-[70px]"><span className="sr-only">Details</span></th>
                  </tr>
                </thead>
                <tbody>
                  {filteredCases.map((c: BenchmarkCase, i: number) => {
                    const isExpanded = expandedId === c.id;
                    const rowCount = c.generated_row_count ?? c.records?.length ?? 0;
                    const toggle = () => setExpandedId(isExpanded ? null : c.id);

                    return (
                      <React.Fragment key={c.id || i}>
                        <tr onClick={toggle} className={`cursor-pointer ${isExpanded ? '[&>td]:!bg-paper-3' : ''}`}>
                          <td>
                            <span className={`chip ${c.exec_accuracy ? 'chip--ok' : 'chip--bad'}`}>{c.exec_accuracy ? 'Passed' : 'Failed'}</span>
                          </td>
                          <td className="measured text-muted whitespace-nowrap">{c.id}</td>
                          <td className="text-muted whitespace-nowrap">{c.domain}</td>
                          <td className="text-muted whitespace-nowrap capitalize">{c.difficulty}</td>
                          <td>
                            <div className="text-ink">{c.prompt}</div>
                            <div className="measured text-sm text-muted truncate max-w-xl mt-0.5" translate="no">
                              {c.generated_sql || 'No SQL generated'}
                            </div>
                          </td>
                          <td className="measured text-cool text-right whitespace-nowrap">{rowCount}</td>
                          <td className="measured text-right whitespace-nowrap">{(c.latency_ms || 0).toFixed(0)} ms</td>
                          <td className="text-right">
                            <button
                              onClick={(e) => { e.stopPropagation(); toggle(); }}
                              aria-expanded={isExpanded}
                              aria-label={`${isExpanded ? 'Hide' : 'Show'} details for ${c.id}`}
                              className="btn btn--quiet btn--sm"
                            >
                              {isExpanded ? <ChevronUp className="w-4 h-4" aria-hidden="true" /> : <ChevronDown className="w-4 h-4" aria-hidden="true" />}
                            </button>
                          </td>
                        </tr>

                        {isExpanded && (
                          <tr>
                            <td colSpan={8} className="!bg-paper-3 !p-4 sm:!p-5">
                              <div className="space-y-4">
                                <CaseRecordsTable
                                  records={c.records}
                                  columns={c.columns}
                                  rowCount={c.generated_row_count}
                                  sqlQuery={c.generated_sql}
                                  prompt={c.prompt}
                                />

                                {/* Generated vs gold, as one diff panel */}
                                <div className="panels grid-cols-1 lg:grid-cols-2">
                                  {([
                                    { id: '-gen', title: 'AI generated SQL', sql: c.generated_sql || 'No SQL generated', copy: c.generated_sql, tone: 'text-cool' },
                                    { id: '-gold', title: 'Spider gold ground-truth SQL', sql: c.gold_sql, copy: c.gold_sql, tone: 'text-ink-2' },
                                  ] as const).map((s) => (
                                    <div key={s.id} className="px-4 py-3 space-y-2">
                                      <div className="flex items-center justify-between gap-2">
                                        <h4 className="text-sm text-muted">{s.title}</h4>
                                        <button
                                          onClick={(e) => { e.stopPropagation(); handleCopy(c.id + s.id, s.copy); }}
                                          aria-label={`Copy ${s.title}`}
                                          className="btn btn--quiet btn--sm"
                                        >
                                          {copiedId === c.id + s.id ? <Check className="w-4 h-4 text-ok" aria-hidden="true" /> : <Copy className="w-4 h-4" aria-hidden="true" />}
                                        </button>
                                      </div>
                                      <pre className={`well px-3 py-3 measured text-sm whitespace-pre-wrap break-words leading-relaxed ${s.tone}`} translate="no">{s.sql}</pre>
                                    </div>
                                  ))}
                                </div>

                                <div className="flex flex-wrap items-center gap-2 text-sm">
                                  <span className="text-muted mr-1">Evaluation</span>
                                  <span className={`chip ${c.exec_accuracy ? 'chip--ok' : 'chip--bad'}`}>
                                    Execution accuracy: {c.exec_accuracy ? 'passed' : 'failed'}
                                  </span>
                                  <span className={`chip ${c.generation_success ? 'chip--ok' : 'chip--bad'}`}>
                                    Syntax: {c.generation_success ? 'valid' : 'invalid'}
                                  </span>
                                  <span className={`chip ${c.exact_match ? 'chip--ok' : ''}`}>
                                    Exact clause match: {c.exact_match ? 'yes' : 'semantic variant'}
                                  </span>
                                  <span className="ml-auto text-muted">
                                    Latency <span className="measured text-ink-2">{c.latency_ms?.toFixed(1)} ms</span>
                                  </span>
                                </div>
                              </div>
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}
