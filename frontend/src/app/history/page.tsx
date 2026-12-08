"use client";

import React, { useEffect, useState } from 'react';
import Navbar from '@/components/Navbar';
import SiteFooter from '@/components/SiteFooter';
import { fetchQueryHistory, HistoryItem } from '@/services/api';
import Link from 'next/link';

export default function HistoryPage() {
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);

  useEffect(() => {
    const loadHistory = async () => {
      try {
        const res = await fetchQueryHistory();
        setHistory(res.history);
      } catch (err) {
        console.error('Failed to load history:', err);
      } finally {
        setLoading(false);
      }
    };
    loadHistory();
  }, []);

  const blockedCount = history.filter((h) => h.status === 'blocked').length;

  return (
    <div className="min-h-screen flex flex-col">
      <Navbar />

      <main id="main" className="flex-1 max-w-5xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4 pb-6 mb-8 border-b border-rule">
          <div className="max-w-[60ch]">
            <h1 className="text-2xl sm:text-3xl text-ink">Query Execution History</h1>
            <p className="text-lg text-ink-2 mt-2">
              Audit trail of all natural language prompts, generated SQL, security enforcement, and execution metrics.
            </p>
          </div>
          {!loading && history.length > 0 && (
            <dl className="flex items-end gap-6">
              <div>
                <dt className="text-sm text-muted">Logged</dt>
                <dd className="reading text-3xl text-cool">{history.length}</dd>
              </div>
              <div>
                <dt className="text-sm text-muted">Blocked</dt>
                <dd className={`reading text-3xl ${blockedCount ? 'text-bad' : 'text-ink-2'}`}>{blockedCount}</dd>
              </div>
            </dl>
          )}
        </div>

        {loading ? (
          <ol className="trail" aria-label="Loading history…">
            {[0, 1, 2].map((i) => (
              <li key={i} className="trail-step">
                <span className="trail-mark" aria-hidden="true" />
                <div className="panel px-4 py-4 space-y-3">
                  <div className="skeleton h-4 w-2/3" />
                  <div className="skeleton h-10 w-full" />
                </div>
              </li>
            ))}
          </ol>
        ) : history.length === 0 ? (
          <div className="panel px-5 py-8 max-w-xl">
            <p className="text-base text-ink">No query history records found.</p>
            <p className="text-sm text-muted mt-1">Every question you ask in the workspace is logged here with its SQL and timing.</p>
            <Link href="/" className="btn btn--primary mt-4">Ask a Question</Link>
          </div>
        ) : (
          <ol className="trail">
            {history.map((item) => {
              const isBlocked = item.status === 'blocked';
              const isError = item.status === 'error';
              return (
                <li key={item.id} className="trail-step">
                  <span className={`trail-mark ${isBlocked || isError ? 'trail-mark--bad' : 'trail-mark--person'}`} aria-hidden="true" />
                  <article className="panel overflow-hidden min-w-0">
                    <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 px-4 pt-3 pb-3">
                      <h2 className="text-lg tracking-[-0.01em] leading-snug text-accent min-w-0">{item.prompt}</h2>
                      <div className="flex items-center gap-3 text-sm shrink-0">
                        {isBlocked ? (
                          <span className="chip chip--bad">Blocked by the security guardrail</span>
                        ) : isError ? (
                          <span className="chip chip--bad">Failed</span>
                        ) : item.status === 'held' ? (
                          <span className="chip">Held: estimated too large to run</span>
                        ) : (
                          <>
                            <span className="measured text-cool">{item.row_count} rows</span>
                            <span className="measured text-muted">{item.execution_time_ms} ms</span>
                          </>
                        )}
                      </div>
                    </div>
                    <pre
                      className={`px-4 py-3 bg-paper-3 border-y border-rule measured text-sm whitespace-pre-wrap break-words ${
                        isBlocked ? 'text-bad line-through' : 'text-cool'
                      }`}
                      translate="no"
                    >
                      {item.sql_query}
                    </pre>
                    <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-sm text-muted">
                      <time dateTime={item.timestamp} className="measured">{new Date(item.timestamp).toLocaleString()}</time>
                      <Link href="/" className="link">Open the Workspace</Link>
                    </div>
                  </article>
                </li>
              );
            })}
          </ol>
        )}
      </main>

      <SiteFooter />
    </div>
  );
}
