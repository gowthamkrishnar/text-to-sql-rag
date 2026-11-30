"use client";

import React, { useState, useMemo } from 'react';
import { Check, Copy, Play, ShieldCheck, ShieldAlert } from 'lucide-react';

interface SqlEditorProps {
  initialSql: string;
  explanation?: string;
  onExecute: (customSql: string) => void;
  isLoading: boolean;
  isBlocked?: boolean;
}

const FORBIDDEN_WORDS = [
  'DROP', 'DELETE', 'UPDATE', 'ALTER', 'TRUNCATE', 'INSERT',
  'CREATE', 'GRANT', 'REVOKE', 'EXEC', 'EXECUTE', 'PG_SLEEP'
];

export default function SqlEditor({ initialSql, explanation, onExecute, isLoading, isBlocked }: SqlEditorProps) {
  const [sql, setSql] = useState(initialSql);
  const [copied, setCopied] = useState(false);

  React.useEffect(() => {
    setSql(initialSql);
  }, [initialSql]);

  const handleCopy = () => {
    navigator.clipboard.writeText(sql);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  // Real-time safety validation of the SQL in the editor
  const safetyCheck = useMemo(() => {
    if (!sql || !sql.trim()) return { isSafe: true, reason: null };
    const upper = sql.toUpperCase();

    for (const kw of FORBIDDEN_WORDS) {
      const regex = new RegExp(`\\b${kw}\\b`, 'i');
      if (regex.test(upper)) {
        return {
          isSafe: false,
          reason: `Contains forbidden statement '${kw}'. Only read-only SELECT queries are allowed.`
        };
      }
    }

    const trimmed = upper.trim();
    if (!trimmed.startsWith('SELECT') && !trimmed.startsWith('WITH')) {
      return {
        isSafe: false,
        reason: "Must begin with SELECT or WITH."
      };
    }

    return { isSafe: true, reason: null };
  }, [sql]);

  const effectiveIsSafe = safetyCheck.isSafe && !isBlocked;
  // One spare row so the last line is never clipped
  const lineCount = Math.min(15, Math.max(3, sql.split('\n').length, Math.ceil(sql.length / 90)) + 1);

  return (
    <div className="panel overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 border-b border-rule">
        <div className="flex items-center gap-2">
          {effectiveIsSafe ? (
            <span className="chip chip--ok">
              <ShieldCheck className="w-4 h-4" aria-hidden="true" />
              Read-only, validated
            </span>
          ) : (
            <span className="chip chip--bad">
              <ShieldAlert className="w-4 h-4" aria-hidden="true" />
              Not allowed to run
            </span>
          )}
          <span className="text-sm text-muted hidden sm:inline">You can edit the SQL and run it again.</span>
        </div>

        <div className="flex items-center gap-2">
          <button onClick={handleCopy} className="btn btn--sm">
            {copied ? <Check className="w-4 h-4 text-ok" aria-hidden="true" /> : <Copy className="w-4 h-4" aria-hidden="true" />}
            <span aria-live="polite">{copied ? 'Copied' : 'Copy'}</span>
          </button>
          <button
            onClick={() => onExecute(sql)}
            disabled={isLoading || !sql.trim() || !effectiveIsSafe}
            title={effectiveIsSafe ? "Execute SQL query" : "Cannot execute restricted/unsafe SQL"}
            className="btn btn--sm"
          >
            <Play className="w-4 h-4" aria-hidden="true" />
            <span>Run Edited SQL</span>
          </button>
        </div>
      </div>

      {!safetyCheck.isSafe && (
        <p role="alert" className="px-4 py-3 border-b border-rule bg-bad-soft text-sm text-bad">
          {safetyCheck.reason}
        </p>
      )}

      <textarea
        value={sql}
        onChange={(e) => setSql(e.target.value)}
        name="sql"
        aria-label="Generated SQL (editable)"
        autoComplete="off"
        spellCheck={false}
        translate="no"
        rows={lineCount}
        className={`block w-full px-4 py-3 bg-paper-3 measured text-base leading-relaxed resize-y outline-none ${
          effectiveIsSafe ? 'text-cool' : 'text-bad'
        }`}
      />

      {explanation && (
        <div className="px-4 py-3 border-t border-rule">
          <p className="text-sm text-muted mb-1">Explanation</p>
          <p className="text-base text-ink-2 whitespace-pre-line">{explanation}</p>
        </div>
      )}
    </div>
  );
}
