"use client";

import React, { useState } from 'react';
import { ArrowRight, Loader2 } from 'lucide-react';

interface PromptInputProps {
  onSubmit: (prompt: string) => void;
  isLoading: boolean;
  useRag?: boolean;
  onToggleRag?: (value: boolean) => void;
}

const SAMPLE_PROMPTS = [
  "Show all students with CGPA between 7 to 9",
  "Show all students with CGPA greater than 8",
  "Top 5 products by revenue",
  "Average salary per department",
  "List low stock products under 50 units"
];

export default function PromptInput({ onSubmit, isLoading, useRag = true, onToggleRag }: PromptInputProps) {
  const [prompt, setPrompt] = useState('');

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (prompt.trim() && !isLoading) {
      onSubmit(prompt.trim());
    }
  };

  const handleChipClick = (sample: string) => {
    setPrompt(sample);
    if (!isLoading) {
      onSubmit(sample);
    }
  };

  return (
    <div className="panel p-4 sm:p-5 space-y-4">
      <form onSubmit={handleSubmit} className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label htmlFor="question" className="text-sm font-medium text-ink">
            Ask a question about the data
          </label>
          {onToggleRag && (
            <button
              type="button"
              onClick={() => onToggleRag(!useRag)}
              disabled={isLoading}
              aria-pressed={useRag}
              title="Retrieval-Augmented Generation: add similar solved questions (and, for large databases, only relevant tables) to the prompt"
              className={`btn btn--sm ${useRag ? 'border-cool/40 text-cool' : 'text-muted'}`}
            >
              <span
                aria-hidden="true"
                className={`relative inline-block w-7 h-4 rounded-full border transition-colors duration-[var(--dur-short)] ${
                  useRag ? 'bg-cool-soft border-cool' : 'bg-paper-3 border-rule-2'
                }`}
              >
                <span
                  className={`absolute left-0 top-[2px] w-2.5 h-2.5 rounded-full transition-transform duration-[var(--dur-short)] ${
                    useRag ? 'translate-x-[14px] bg-cool' : 'translate-x-[2px] bg-muted'
                  }`}
                />
              </span>
              <span>Retrieval {useRag ? 'on' : 'off'}</span>
            </button>
          )}
        </div>

        <div className="flex flex-col sm:flex-row gap-2">
          <input
            id="question"
            type="text"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            name="question"
            autoComplete="off"
            placeholder="e.g. Top 5 products by revenue…"
            disabled={isLoading}
            className="field min-h-11 text-base"
          />
          <button type="submit" disabled={!prompt.trim() || isLoading} className="btn btn--primary min-h-11 px-5">
            {isLoading ? (
              <>
                <Loader2 className="w-4 h-4 spin" aria-hidden="true" />
                <span>Running…</span>
              </>
            ) : (
              <>
                <span>Run Query</span>
                <ArrowRight className="w-4 h-4" aria-hidden="true" />
              </>
            )}
          </button>
        </div>
      </form>

      <div className="flex flex-wrap items-center gap-x-1 gap-y-1">
        <span className="text-sm text-muted mr-1">Try</span>
        {SAMPLE_PROMPTS.map((sample, idx) => (
          <button
            key={idx}
            onClick={() => handleChipClick(sample)}
            disabled={isLoading}
            className="btn btn--quiet btn--sm text-ink-2"
          >
            {sample}
          </button>
        ))}
      </div>
    </div>
  );
}
