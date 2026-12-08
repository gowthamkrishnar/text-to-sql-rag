"use client";

import React, { useEffect, useState } from 'react';
import { fetchQueryHistory, HistoryItem } from '@/services/api';

interface HistorySidebarProps {
  onSelectQuery: (prompt: string) => void;
  currentPrompt?: string;
}

export default function HistorySidebar({ onSelectQuery, currentPrompt }: HistorySidebarProps) {
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);

  useEffect(() => {
    const loadHistory = async () => {
      try {
        const res = await fetchQueryHistory();
        setHistory(res.history);
      } catch (err) {
        console.error('Error fetching history:', err);
      } finally {
        setLoading(false);
      }
    };
    loadHistory();
  }, [currentPrompt]);

  return (
    <section aria-labelledby="recent-title" className="panel flex flex-col">
      <div className="flex items-center justify-between px-4 py-3 border-b border-rule">
        <h2 id="recent-title" className="text-base text-ink">Recent queries</h2>
        <span className="measured text-sm text-muted">{history.length}</span>
      </div>

      <div className="overflow-y-auto max-h-[560px] overscroll-contain">
        {loading ? (
          <ul aria-label="Loading history…" className="divide-y divide-rule">
            {[0, 1, 2, 3].map((i) => (
              <li key={i} className="px-4 py-3 space-y-2">
                <div className="skeleton h-3.5 w-4/5" />
                <div className="skeleton h-3 w-1/3" />
              </li>
            ))}
          </ul>
        ) : history.length === 0 ? (
          <p className="px-4 py-8 text-sm text-muted">No questions asked yet. Your queries will be listed here.</p>
        ) : (
          <ul className="divide-y divide-rule">
            {history.map((item) => {
              const isBlocked = item.status === 'blocked';
              return (
                <li key={item.id}>
                  <button
                    onClick={() => onSelectQuery(item.prompt)}
                    className="w-full text-left px-4 py-3 hover:bg-paper-3 transition-colors duration-[var(--dur-short)] group"
                  >
                    <span className="block text-sm text-ink-2 group-hover:text-ink line-clamp-2">{item.prompt}</span>
                    <span className="mt-2 flex items-center gap-3 text-sm">
                      {isBlocked ? (
                        <span className="text-bad">Blocked</span>
                      ) : item.status === 'error' ? (
                        <span className="text-bad">Failed</span>
                      ) : item.status === 'held' ? (
                        <span className="text-muted">Held, too large to run</span>
                      ) : (
                        <span className="measured text-cool">{item.row_count} rows</span>
                      )}
                      {!isBlocked && <span className="measured text-muted">{item.execution_time_ms} ms</span>}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}
