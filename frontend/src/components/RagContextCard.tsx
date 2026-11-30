"use client";

import React, { useState } from 'react';
import { ChevronDown, ChevronUp } from 'lucide-react';
import { RagMeta } from '@/services/api';

interface RagContextCardProps {
  rag?: RagMeta | null;
}

export default function RagContextCard({ rag }: RagContextCardProps) {
  const [open, setOpen] = useState(false);
  if (!rag) return null;

  const ex = rag.examples;
  const sc = rag.schema;
  const examplesUsed = !!ex?.used;
  const schemaUsed = !!sc?.used;
  const total = sc?.total_tables ?? 0;
  const retrievedTables = sc?.tables ?? [];
  const expanded = new Set(sc?.expanded ?? []);
  const notes = [
    rag.error,
    ex && ex.requested && !ex.used ? ex.reason : null,
    sc && sc.requested && !sc.used ? sc.reason : null,
  ].filter(Boolean) as string[];

  const facts = [
    { label: 'Examples', value: examplesUsed ? String(ex?.count) : 'built-in' },
    { label: 'Schema sent', value: schemaUsed ? `${retrievedTables.length} of ${total} tables` : `full, ${total} tables` },
    { label: 'Retrieval', value: rag.retrieval_ms != null ? `${Math.round(rag.retrieval_ms)} ms` : '—' },
    {
      label: 'Prompt size',
      value: rag.prompt_tokens
        ? `${rag.prompt_tokens.toLocaleString()} tokens`
        : rag.prompt_chars
          ? `~${Math.round(rag.prompt_chars / 4).toLocaleString()} tokens`
          : '—',
    },
  ];

  return (
    <section aria-labelledby="rag-context-title" className="panel">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
        <div className="flex items-center gap-2 min-w-0">
          <h3 id="rag-context-title" className="text-base text-ink">What retrieval sent to the model</h3>
          {examplesUsed ? (
            <span className="chip chip--instrument">{ex?.count} examples</span>
          ) : (
            <span className="chip">Built-in prompt</span>
          )}
        </div>
        <button onClick={() => setOpen(!open)} aria-expanded={open} className="btn btn--quiet btn--sm">
          {open ? <ChevronUp className="w-4 h-4" aria-hidden="true" /> : <ChevronDown className="w-4 h-4" aria-hidden="true" />}
          <span>{open ? 'Hide Details' : 'Show Details'}</span>
        </button>
      </div>

      <dl className="grid grid-cols-2 sm:grid-cols-4 border-t border-rule">
        {facts.map((f, i) => (
          <div key={f.label} className={`px-4 py-3 ${i > 0 ? 'border-l border-rule' : ''} ${i === 2 ? 'max-sm:border-l-0 max-sm:border-t' : ''} ${i === 3 ? 'max-sm:border-t' : ''}`}>
            <dt className="text-sm text-muted">{f.label}</dt>
            <dd className="measured text-base text-cool">{f.value}</dd>
          </div>
        ))}
      </dl>

      {notes.length > 0 && (
        <p className="px-4 py-3 border-t border-rule bg-paper-3 text-sm text-ink-2">
          {notes.join('; ')}. The original prompt was used instead.
        </p>
      )}

      {open && (
        <div className="px-4 py-4 border-t border-rule space-y-5">
          {schemaUsed && retrievedTables.length > 0 && (
            <div>
              <h4 className="text-sm text-muted mb-2">Tables sent to the model</h4>
              <ul className="flex flex-wrap gap-2">
                {retrievedTables.map((t) => (
                  <li key={t}>
                    <span
                      className={`chip measured ${expanded.has(t) ? '' : 'chip--instrument'}`}
                      title={expanded.has(t) ? 'Added through a foreign key' : 'Matched the question'}
                      translate="no"
                    >
                      {t}
                    </span>
                  </li>
                ))}
              </ul>
              <p className="text-sm text-muted mt-2">Blue tables matched the question; grey ones were added through a foreign key.</p>
            </div>
          )}

          {examplesUsed && ex && ex.items.length > 0 && (
            <div>
              <h4 className="text-sm text-muted mb-2">Similar solved questions used as examples</h4>
              <ol className="panels">
                {ex.items.map((it, i) => (
                  <li key={i} className="px-4 py-3 space-y-2">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <p className="text-base text-ink min-w-0">{it.question}</p>
                      <span className="flex items-center gap-2 shrink-0">
                        <span className="measured text-sm text-cool">{(it.score * 100).toFixed(0)}% match</span>
                        <span className="chip">{it.source === 'project' ? 'this database' : `other: ${it.db_id || 'spider'}`}</span>
                      </span>
                    </div>
                    <pre className="well px-3 py-2 measured text-sm text-cool whitespace-pre-wrap break-words" translate="no">{it.sql.trim()}</pre>
                  </li>
                ))}
              </ol>
            </div>
          )}

          <p className="text-sm text-muted max-w-[70ch]">
            Retrieval-Augmented Generation looks up the most similar solved questions and, for large databases, only the relevant
            tables, then adds them to the prompt. Use the retrieval switch above the question box to compare with the original prompt.
          </p>
        </div>
      )}
    </section>
  );
}
