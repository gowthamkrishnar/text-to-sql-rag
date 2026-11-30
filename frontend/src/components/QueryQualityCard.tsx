"use client";

import React, { useState } from 'react';
import { Wrench, ThumbsUp, ThumbsDown, ChevronDown, ChevronUp } from 'lucide-react';
import { QueryConfidence, SqlRepairInfo, sendQueryFeedback } from '@/services/api';

interface QueryQualityCardProps {
  prompt: string;
  sql: string;
  historyId?: number | null;
  confidence: QueryConfidence;
  repair?: SqlRepairInfo;
}

const LEVELS = {
  high: { label: 'High confidence', chip: 'chip--ok' },
  medium: { label: 'Medium confidence', chip: '' },
  low: { label: 'Low confidence', chip: 'chip--bad' },
};

export default function QueryQualityCard({ prompt, sql, historyId, confidence, repair }: QueryQualityCardProps) {
  const [rating, setRating] = useState<1 | -1 | null>(null);
  const [status, setStatus] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const [showOriginal, setShowOriginal] = useState(false);
  const level = LEVELS[confidence.level] ?? LEVELS.medium;

  const rate = async (value: 1 | -1) => {
    setRating(value);
    setStatus('saving');
    try {
      await sendQueryFeedback({ history_id: historyId, prompt, sql_query: sql, rating: value });
      setStatus('saved');
    } catch {
      setStatus('error');
    }
  };

  return (
    <div className="panel">
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`chip ${level.chip}`}>{level.label}</span>
          {confidence.table_score != null && (
            <span className="text-sm text-muted">
              table match <span className="measured text-cool">{confidence.table_score.toFixed(2)}</span>
            </span>
          )}
          {confidence.example_score != null && (
            <span className="text-sm text-muted">
              example match <span className="measured text-cool">{confidence.example_score.toFixed(2)}</span>
            </span>
          )}
          {repair?.repaired && (
            <span className="chip chip--instrument">
              <Wrench className="w-4 h-4" aria-hidden="true" />
              Auto-fixed
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 text-sm text-muted">
          <span aria-live="polite" className="mr-1">
            {status === 'saved' ? 'Thanks for the feedback' : status === 'error' ? 'Could not save feedback; try again' : 'Was this right?'}
          </span>
          <button
            onClick={() => rate(1)}
            disabled={status === 'saving'}
            aria-label="Thumbs up"
            aria-pressed={rating === 1}
            className={`btn btn--sm ${rating === 1 ? 'border-ok text-ok bg-ok-soft' : ''}`}
          >
            <ThumbsUp className="w-4 h-4" aria-hidden="true" />
          </button>
          <button
            onClick={() => rate(-1)}
            disabled={status === 'saving'}
            aria-label="Thumbs down"
            aria-pressed={rating === -1}
            className={`btn btn--sm ${rating === -1 ? 'border-bad text-bad bg-bad-soft' : ''}`}
          >
            <ThumbsDown className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      {(confidence.reasons.length > 0 || confidence.level === 'low') && (
        <p className="px-4 pb-3 -mt-1 text-sm text-muted">
          {confidence.level === 'low' && <span className="text-bad">Please check this SQL before relying on it. </span>}
          {confidence.reasons.length > 0 && <>Why: {confidence.reasons.join('; ')}.</>}
        </p>
      )}

      {repair?.repaired && repair.original_sql && (
        <div className="px-4 py-3 border-t border-rule">
          <button onClick={() => setShowOriginal((v) => !v)} aria-expanded={showOriginal} className="btn btn--quiet btn--sm -ml-3">
            {showOriginal ? <ChevronUp className="w-4 h-4" aria-hidden="true" /> : <ChevronDown className="w-4 h-4" aria-hidden="true" />}
            Show the First Query and Its Error
          </button>
          {showOriginal && (
            <div className="mt-2 space-y-2">
              <pre className="well px-3 py-2 measured text-sm text-muted line-through whitespace-pre-wrap break-words" translate="no">{repair.original_sql}</pre>
              {repair.original_error && <p className="measured text-sm text-bad break-words">{repair.original_error}</p>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
