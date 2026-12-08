"use client";

import React, { useState, useEffect } from 'react';
import Navbar from '@/components/Navbar';
import PromptInput from '@/components/PromptInput';
import SqlEditor from '@/components/SqlEditor';
import ResultsTable from '@/components/ResultsTable';
import Visualizer from '@/components/Visualizer';
import HistorySidebar from '@/components/HistorySidebar';
import ExportModal from '@/components/ExportModal';
import SecurityRestrictionCard from '@/components/SecurityRestrictionCard';
import RagContextCard from '@/components/RagContextCard';
import QueryQualityCard from '@/components/QueryQualityCard';
import SiteFooter from '@/components/SiteFooter';
import Link from 'next/link';
import { processTextToSqlQuery, apiClient, QueryResponse, fetchRagStatus, RagStatus } from '@/services/api';

function StepHead({ title, note }: { title: string; note?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 mb-3 min-h-7">
      <h2 className="text-lg text-ink">{title}</h2>
      {note && <p className="text-sm text-muted">{note}</p>}
    </div>
  );
}

export default function Dashboard() {
  const [loading, setLoading] = useState(false);
  const [currentQueryResponse, setCurrentQueryResponse] = useState<QueryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isExportOpen, setIsExportOpen] = useState(false);
  const [useRag, setUseRag] = useState(true);
  const [ragStatus, setRagStatus] = useState<RagStatus | null>(null);
  const [liveEa, setLiveEa] = useState<{ ea: number; total: number } | null>(null);

  // Initial empty state (user submits prompt on demand). Only cheap status calls - no model quota used.
  useEffect(() => {
    fetchRagStatus().then(setRagStatus).catch(() => setRagStatus(null));
    apiClient
      .get('/benchmarks')
      .then((res) => {
        const m = res.data?.metrics;
        if (m && typeof m.execution_accuracy === 'number') {
          setLiveEa({ ea: m.execution_accuracy, total: res.data.total_cases || 0 });
        }
      })
      .catch(() => setLiveEa(null));
  }, []);

  const handleQuerySubmit = async (promptText: string) => {
    setLoading(true);
    setError(null);
    try {
      const data = await processTextToSqlQuery(promptText, { rag: useRag });
      setCurrentQueryResponse(data);
      if (data.execution.error && !data.blocked && !data.execution.needs_confirmation) {
        setError(data.execution.error);
      }
    } catch (err: any) {
      console.error('Error running text-to-sql:', err);
      setError(err.response?.data?.detail || 'Failed to connect to AI Text-to-SQL engine. Check that the backend is running, then try again.');
    } finally {
      setLoading(false);
    }
  };

  const handleExecuteCustomSql = async (sql: string) => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.post('/execute-query', { sql_query: sql });
      const isBlocked = !!res.data.blocked;

      if (currentQueryResponse) {
        setCurrentQueryResponse({
          ...currentQueryResponse,
          generated_sql: sql,
          rag: undefined, // manually edited/executed SQL is no longer the retrieval-assisted output
          confidence: undefined,
          repair: undefined,
          history_id: undefined,
          blocked: isBlocked,
          is_safe: !isBlocked,
          blocked_sql: isBlocked ? sql : undefined,
          blocked_operation: isBlocked ? (res.data.error?.match(/'([A-Z]+)'/)?.[1] || 'RESTRICTED_QUERY') : undefined,
          security_message: isBlocked ? res.data.error : undefined,
          execution: res.data
        });
      } else {
        setCurrentQueryResponse({
          prompt: "Custom SQL Execution",
          generated_sql: sql,
          explanation: isBlocked ? "Operation was blocked by security policies." : "Manually executed query.",
          blocked: isBlocked,
          is_safe: !isBlocked,
          blocked_sql: isBlocked ? sql : undefined,
          blocked_operation: isBlocked ? (res.data.error?.match(/'([A-Z]+)'/)?.[1] || 'RESTRICTED_QUERY') : undefined,
          security_message: isBlocked ? res.data.error : undefined,
          execution: res.data
        });
      }

      if (res.data.error && !isBlocked && !res.data.needs_confirmation) {
        setError(res.data.error);
      }
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Error executing SQL query. Check the SQL, then run it again.');
    } finally {
      setLoading(false);
    }
  };

  // The user confirmed a query the planner estimated as very large: run it, keeping the rest of the answer
  const handleRunAnyway = async () => {
    if (!currentQueryResponse) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.post('/execute-query', {
        sql_query: currentQueryResponse.execution.sql_query || currentQueryResponse.generated_sql,
        confirm_expensive: true,
      });
      setCurrentQueryResponse({ ...currentQueryResponse, execution: res.data });
      if (res.data.error) setError(res.data.error);
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: string } } }).response?.data?.detail;
      setError(detail || 'Error executing SQL query. Check the SQL, then run it again.');
    } finally {
      setLoading(false);
    }
  };

  const resp = currentQueryResponse;
  const held = !!resp && !resp.blocked && !!resp.execution.needs_confirmation;
  const blocked = !!resp?.blocked;
  const succeeded = !!resp && !blocked && resp.execution.success;
  const retrievalOn = !!ragStatus?.available && useRag && (ragStatus.examples_enabled || ragStatus.schema_enabled);

  return (
    <div className="min-h-screen flex flex-col">
      <Navbar />

      <main id="main" className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-8">
        {/* Screen head: what this is, and the one figure that says how far to trust it */}
        <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4 pb-6 mb-8 border-b border-rule">
          <div className="max-w-[60ch]">
            <h1 className="text-2xl sm:text-3xl text-ink">Natural Language to SQL Workspace</h1>
            <p className="text-lg text-ink-2 mt-2">
              Ask database questions in plain English. Gemini writes a read-only PostgreSQL query, the app runs it and charts the rows.
            </p>
          </div>

          <dl className="flex items-end gap-6">
            <div>
              <dt className="text-sm text-muted">Execution accuracy</dt>
              <dd>
                <Link href="/benchmarks" className="reading text-3xl text-cool hover:text-accent transition-colors duration-[var(--dur-short)]" title="View live Spider benchmark accuracy">
                  {liveEa ? `${(liveEa.ea * 100).toFixed(1)}%` : '—'}
                </Link>
                {liveEa && <span className="block text-sm text-muted mt-1">on <span className="measured">{liveEa.total}</span> tests</span>}
              </dd>
            </div>
            {ragStatus?.available && (
              <div title={`Retrieval index: ${ragStatus.index_total ?? 0} solved questions, ${ragStatus.embedding_model || ''}`}>
                <dt className="text-sm text-muted">Retrieval</dt>
                <dd className={`text-base ${retrievalOn ? 'text-cool' : 'text-muted'}`}>
                  {retrievalOn
                    ? [ragStatus.schema_enabled ? 'tables' : '', ragStatus.examples_enabled ? `${ragStatus.index_project ?? ragStatus.index_total ?? 0} examples` : '']
                        .filter(Boolean)
                        .join(' and ')
                    : 'off'}
                </dd>
              </div>
            )}
          </dl>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_300px] gap-8">
          {/* The run record: question -> SQL -> result */}
          <ol className="trail" aria-label="Query run">
            <li className="trail-step">
              <span className="trail-mark trail-mark--person" aria-hidden="true">1</span>
              <div className="min-w-0">
                <StepHead title="Question" note="Your words; the model writes the SQL" />
                <PromptInput onSubmit={handleQuerySubmit} isLoading={loading} useRag={useRag} onToggleRag={setUseRag} />
              </div>
            </li>

            <li className="trail-step">
              <span className={`trail-mark ${blocked ? 'trail-mark--bad' : resp ? 'trail-mark--instrument' : ''}`} aria-hidden="true">2</span>
              <div className="min-w-0 space-y-3">
                <StepHead title="SQL" note={resp && !blocked ? 'Written by Gemini, checked by the validator' : undefined} />

                {loading && (
                  <div className="panel px-4 py-4 space-y-3" aria-label="Generating SQL…">
                    <div className="skeleton h-4 w-3/4" />
                    <div className="skeleton h-4 w-1/2" />
                    <div className="skeleton h-4 w-2/3" />
                  </div>
                )}

                {!loading && !resp && (
                  <p className="panel px-4 py-5 text-sm text-muted">
                    The generated SQL appears here. Ask a question above, or pick one of the examples.
                  </p>
                )}

                {!loading && blocked && resp && (
                  <SecurityRestrictionCard
                    blockedOperation={resp.blocked_operation || 'DESTRUCTIVE_OPERATION'}
                    blockedSql={resp.blocked_sql}
                    suggestedSafeSql={resp.suggested_safe_sql}
                    explanation={resp.explanation}
                    securityMessage={resp.security_message}
                    onExecuteSafeAlternative={(safeSql) => handleExecuteCustomSql(safeSql)}
                    onDismiss={() => setCurrentQueryResponse(null)}
                  />
                )}

                {!loading && resp && !blocked && (
                  <>
                    <SqlEditor
                      initialSql={resp.generated_sql}
                      explanation={resp.explanation}
                      onExecute={handleExecuteCustomSql}
                      isLoading={loading}
                      isBlocked={resp.blocked}
                    />
                    {resp.confidence && (
                      <QueryQualityCard
                        key={`${resp.history_id ?? ''}-${resp.generated_sql}`}
                        prompt={resp.prompt}
                        sql={resp.generated_sql}
                        historyId={resp.history_id}
                        confidence={resp.confidence}
                        repair={resp.repair}
                      />
                    )}
                    {resp.rag && <RagContextCard rag={resp.rag} />}
                  </>
                )}
              </div>
            </li>

            <li className="trail-step">
              <span className={`trail-mark ${error ? 'trail-mark--bad' : succeeded ? 'trail-mark--instrument' : ''}`} aria-hidden="true">3</span>
              <div className="min-w-0 space-y-3">
                <StepHead title="Result" note={succeeded ? 'Read straight from PostgreSQL' : undefined} />

                {error && (
                  <div role="alert" className="panel border-bad/50 px-4 py-3 bg-bad-soft">
                    <p className="text-sm text-bad mb-1">The query did not run</p>
                    <p className="measured text-sm text-ink-2 break-words">{error}</p>
                  </div>
                )}

                {loading && (
                  <div className="panel px-4 py-4 space-y-3" aria-label="Running the query…">
                    <div className="skeleton h-10 w-28" />
                    <div className="skeleton h-3.5 w-full" />
                    <div className="skeleton h-3.5 w-full" />
                    <div className="skeleton h-3.5 w-5/6" />
                  </div>
                )}

                {!loading && held && resp && (
                  <div role="alert" className="panel px-4 py-4 space-y-3">
                    <div>
                      <p className="text-base text-ink">This query was not run yet</p>
                      <p className="text-sm text-muted mt-1 max-w-[70ch]">{resp.execution.error}</p>
                    </div>
                    <p className="text-sm text-muted">
                      Add a filter or a LIMIT to the SQL above and run it again, or run it as it is. The 5-second time limit
                      and 1,000-row cap still apply.
                    </p>
                    <div className="flex flex-wrap gap-2">
                      <button onClick={handleRunAnyway} className="btn btn--primary">Run It Anyway</button>
                    </div>
                  </div>
                )}

                {!loading && !resp && !error && (
                  <p className="panel px-4 py-5 text-sm text-muted">Rows, timing and a chart appear here once the query runs.</p>
                )}

                {!loading && succeeded && resp && (
                  <>
                    <ResultsTable
                      columns={resp.execution.columns}
                      rows={resp.execution.rows}
                      rowCount={resp.execution.row_count}
                      truncated={resp.execution.truncated}
                      executionTimeMs={resp.execution.execution_time_ms}
                      plan={resp.execution.plan}
                      onExportClick={() => setIsExportOpen(true)}
                    />
                    <Visualizer
                      columns={resp.execution.columns}
                      rows={resp.execution.rows}
                      visualizationConfig={resp.execution.visualization}
                    />
                  </>
                )}
              </div>
            </li>
          </ol>

          <aside className="lg:pt-9">
            <HistorySidebar onSelectQuery={handleQuerySubmit} currentPrompt={resp?.prompt} />
          </aside>
        </div>
      </main>

      {succeeded && resp && (
        <ExportModal
          isOpen={isExportOpen}
          onClose={() => setIsExportOpen(false)}
          columns={resp.execution.columns}
          rows={resp.execution.rows}
          sqlQuery={resp.generated_sql}
        />
      )}

      <SiteFooter />
    </div>
  );
}
