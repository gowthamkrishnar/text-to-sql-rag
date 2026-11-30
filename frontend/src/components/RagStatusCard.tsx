"use client";

import React, { useEffect, useState } from 'react';
import { fetchRagStatus, RagStatus } from '@/services/api';

function Flag({ on, label }: { on?: boolean; label: string }) {
  return (
    <span className={`chip ${on ? 'chip--ok' : ''}`}>
      {label}: {on ? 'on' : 'off'}
    </span>
  );
}

export default function RagStatusCard() {
  const [status, setStatus] = useState<RagStatus | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchRagStatus()
      .then(setStatus)
      .catch(() => setStatus(null))
      .finally(() => setLoading(false));
  }, []);

  const tables = status?.total_tables ?? 0;
  const minTables = status?.schema_min_tables ?? 1;
  const schemaWillRetrieve = !!status?.schema_enabled && tables >= minTables;

  return (
    <section aria-labelledby="rag-index-title" className="panel">
      <div className="flex items-center justify-between gap-2 px-4 py-3 border-b border-rule">
        <h2 id="rag-index-title" className="text-base text-ink">Retrieval index</h2>
        {status?.available && (
          <span className={`chip ${status.examples_enabled ? 'chip--ok' : ''}`}>{status.examples_enabled ? 'Active' : 'Disabled'}</span>
        )}
      </div>

      {loading ? (
        <div className="grid grid-cols-2 sm:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className={`px-4 py-3 space-y-2 ${i > 0 ? 'sm:border-l border-rule' : ''}`}>
              <div className="skeleton h-3 w-2/3" />
              <div className="skeleton h-6 w-1/2" />
            </div>
          ))}
        </div>
      ) : !status?.available ? (
        <p className="px-4 py-4 text-sm text-muted">
          Retrieval status is unavailable{status?.error ? ` (${status.error})` : ''}. Queries still work using the original prompt.
        </p>
      ) : (
        <>
          <dl className="grid grid-cols-2 sm:grid-cols-4">
            <div className="px-4 py-3">
              <dt className="text-sm text-muted">Solved questions</dt>
              <dd className="reading text-3xl text-cool mt-1">{status.index_total ?? '—'}</dd>
              <dd className="text-sm text-muted mt-1">
                <span className="measured">{status.index_project ?? 0}</span> this app, <span className="measured">{status.index_spider ?? 0}</span> Spider
              </dd>
            </div>
            <div className="px-4 py-3 border-l border-rule">
              <dt className="text-sm text-muted">Used for answers</dt>
              <dd className="measured text-base text-ink mt-1">{(status.example_sources || []).join(' + ')}</dd>
              <dd className="text-sm text-muted mt-1">top <span className="measured">{status.examples_top_k}</span> per question</dd>
            </div>
            <div className="px-4 py-3 max-sm:border-t sm:border-l border-rule">
              <dt className="text-sm text-muted">Table retrieval</dt>
              <dd className="text-base text-ink mt-1">{schemaWillRetrieve ? 'Active' : 'Standby'}</dd>
              <dd className="text-sm text-muted mt-1">
                <span className="measured">{tables}</span> tables, top <span className="measured">{status.schema_top_k}</span> plus linked
              </dd>
            </div>
            <div className="px-4 py-3 border-l border-rule max-sm:border-t">
              <dt className="text-sm text-muted">Embeddings</dt>
              <dd className="measured text-base text-ink mt-1 break-all" translate="no">{status.embedding_model || '—'}</dd>
              <dd className="text-sm text-muted mt-1">store: <span className="measured">{status.vector_store}</span></dd>
            </div>
          </dl>

          <div className="flex flex-wrap items-center gap-2 px-4 py-3 border-t border-rule">
            <Flag on={status.schema_descriptions} label="Table descriptions in prompt" />
            <Flag on={status.schema_value_hints} label="Allowed column values in prompt" />
            {status.index_error && <span className="text-sm text-bad">Index unavailable: {status.index_error}</span>}
          </div>
        </>
      )}
    </section>
  );
}
