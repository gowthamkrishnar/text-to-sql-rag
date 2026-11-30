"use client";

import React, { useState } from 'react';
import { ShieldCheck, ShieldAlert, Shield, Wrench, ThumbsUp, ThumbsDown, ChevronDown, ChevronUp } from 'lucide-react';
import { QueryConfidence, SqlRepairInfo, sendQueryFeedback } from '@/services/api';

interface QueryQualityCardProps {
  prompt: string;
  sql: string;
  historyId?: number | null;
  confidence: QueryConfidence;
  repair?: SqlRepairInfo;
}

const LEVELS = {
  high: { label: 'High confidence', Icon: ShieldCheck, style: 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400' },
  medium: { label: 'Medium confidence', Icon: Shield, style: 'bg-amber-500/10 border-amber-500/30 text-amber-300' },
  low: { label: 'Low confidence', Icon: ShieldAlert, style: 'bg-rose-500/10 border-rose-500/30 text-rose-300' },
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
    <div className="w-full claude-card p-4 flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`text-xs px-2.5 py-1 rounded-lg border font-medium flex items-center gap-1.5 ${level.style}`}
            title={[
              confidence.table_score != null ? `best table match ${confidence.table_score}` : '',
              confidence.example_score != null ? `best example match ${confidence.example_score}` : '',
            ].filter(Boolean).join(' • ')}
          >
            <level.Icon className="w-3.5 h-3.5" />
            {level.label}
          </span>
          {repair?.repaired && (
            <span className="text-xs px-2.5 py-1 rounded-lg border bg-[#4f80e1]/10 border-[#4f80e1]/30 text-[#8fb0f0] font-medium flex items-center gap-1.5">
              <Wrench className="w-3.5 h-3.5" />
              Auto-fixed
            </span>
          )}
          {confidence.level === 'low' && <span className="text-xs text-rose-300">Please check this SQL before relying on it.</span>}
        </div>

        <div className="flex items-center gap-2 text-xs text-[#a1a19a]">
          <span aria-live="polite">{status === 'saved' ? 'Thanks for the feedback' : status === 'error' ? 'Could not save feedback' : 'Was this right?'}</span>
          <button
            onClick={() => rate(1)}
            disabled={status === 'saving'}
            aria-label="Thumbs up"
            aria-pressed={rating === 1}
            className={`p-1.5 rounded-md border transition-colors ${rating === 1 ? 'bg-emerald-500/20 border-emerald-500/40 text-emerald-400' : 'border-[#33332f] hover:bg-[#242421]'}`}
          >
            <ThumbsUp className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => rate(-1)}
            disabled={status === 'saving'}
            aria-label="Thumbs down"
            aria-pressed={rating === -1}
            className={`p-1.5 rounded-md border transition-colors ${rating === -1 ? 'bg-rose-500/20 border-rose-500/40 text-rose-300' : 'border-[#33332f] hover:bg-[#242421]'}`}
          >
            <ThumbsDown className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {confidence.reasons.length > 0 && (
        <p className="text-xs text-[#a1a19a]">Why: {confidence.reasons.join('; ')}.</p>
      )}

      {repair?.repaired && repair.original_sql && (
        <div className="text-xs">
          <button
            onClick={() => setShowOriginal((v) => !v)}
            aria-expanded={showOriginal}
            className="flex items-center gap-1 text-[#a1a19a] hover:text-[#f3f3ee]"
          >
            {showOriginal ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
            Show the first query and its error
          </button>
          {showOriginal && (
            <div className="mt-2 space-y-1.5">
              <pre className="p-2.5 rounded-lg bg-[#111110] border border-[#282824] font-mono text-[#a1a19a] whitespace-pre-wrap break-words">{repair.original_sql}</pre>
              {repair.original_error && <p className="text-rose-300 break-words">{repair.original_error}</p>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
