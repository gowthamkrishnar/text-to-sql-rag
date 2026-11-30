"use client";

import React from 'react';
import { ShieldAlert, Play, X } from 'lucide-react';
import Link from 'next/link';

interface SecurityRestrictionCardProps {
  blockedOperation?: string;
  blockedSql?: string;
  suggestedSafeSql?: string;
  explanation?: string;
  securityMessage?: string;
  onExecuteSafeAlternative?: (safeSql: string) => void;
  onDismiss?: () => void;
}

const RULES = [
  { statement: 'DELETE & DROP', verdict: 'Blocked permanently', allowed: false },
  { statement: 'UPDATE & ALTER', verdict: 'Blocked permanently', allowed: false },
  { statement: 'SELECT & JOINS', verdict: 'Allowed with audit logging', allowed: true },
];

export default function SecurityRestrictionCard({
  blockedOperation = 'DESTRUCTIVE_OPERATION',
  blockedSql,
  suggestedSafeSql,
  explanation,
  securityMessage,
  onExecuteSafeAlternative,
  onDismiss,
}: SecurityRestrictionCardProps) {
  return (
    <section role="alert" aria-labelledby="restriction-title" className="panel border-bad/50 overflow-hidden">
      <div className="flex items-start justify-between gap-3 px-4 py-4 bg-bad-soft border-b border-bad/30">
        <div className="flex items-start gap-3 min-w-0">
          <ShieldAlert className="w-4 h-4 text-bad shrink-0 mt-0.5" aria-hidden="true" />
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 id="restriction-title" className="text-lg text-ink">Security Restriction Triggered</h2>
              <span className="chip chip--bad measured" translate="no">{blockedOperation} blocked</span>
            </div>
            <p className="text-sm text-ink-2 mt-1">
              Destructive database modifications are strictly prohibited by zero-trust PostgreSQL security policies.
            </p>
          </div>
        </div>
        {onDismiss && (
          <button onClick={onDismiss} aria-label="Dismiss warning" className="btn btn--quiet btn--sm shrink-0">
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        )}
      </div>

      <div className="px-4 py-4 space-y-5">
        <div className="space-y-2 max-w-[75ch]">
          <h3 className="text-sm text-muted">Policy violation details</h3>
          <p className="text-base text-ink-2">
            {securityMessage || "Data modification commands (DELETE, DROP, TRUNCATE, UPDATE, ALTER) are permanently disabled. This database environment only permits read-only SELECT queries to maintain data integrity."}
          </p>
          {explanation && <p className="text-base text-muted">{explanation}</p>}
        </div>

        {blockedSql && (
          <div className="space-y-2">
            <h3 className="text-sm text-muted">Blocked destructive command</h3>
            <pre className="well px-3 py-3 measured text-sm text-bad line-through whitespace-pre-wrap break-words" translate="no">{blockedSql}</pre>
          </div>
        )}

        {suggestedSafeSql && (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base text-ink">Recommended non-destructive alternative</h3>
              <span className="chip chip--ok">Safe read-only preview</span>
            </div>
            <p className="text-sm text-muted">
              Instead of deleting or modifying records, safely preview the matching rows that would have been targeted:
            </p>
            <pre className="well px-3 py-3 measured text-sm text-cool whitespace-pre-wrap break-words" translate="no">{suggestedSafeSql}</pre>
            {onExecuteSafeAlternative && (
              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <span className="text-sm text-muted">Zero data mutation risk</span>
                <button onClick={() => onExecuteSafeAlternative(suggestedSafeSql)} className="btn btn--primary">
                  <Play className="w-4 h-4" aria-hidden="true" />
                  <span>Run the Safe SELECT</span>
                </button>
              </div>
            )}
          </div>
        )}

        <ul className="panels grid-cols-1 sm:grid-cols-3">
          {RULES.map((r) => (
            <li key={r.statement} className="px-4 py-3">
              <span className={`block measured text-sm ${r.allowed ? 'text-ok' : 'text-bad'}`} translate="no">{r.statement}</span>
              <span className="block text-sm text-muted">{r.verdict}</span>
            </li>
          ))}
        </ul>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <Link href="/settings" className="link text-sm">
            Inspect the allowed PostgreSQL schema
          </Link>
          {onDismiss && (
            <button onClick={onDismiss} className="btn btn--sm">
              Clear Warning
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
