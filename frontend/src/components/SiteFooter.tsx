import React from 'react';

interface SiteFooterProps {
  modelName?: string;
}

// One quiet line: what the system is, and what it runs on
export default function SiteFooter({ modelName = 'Google Gemini AI' }: SiteFooterProps) {
  return (
    <footer className="mt-16 border-t border-rule">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-5 flex flex-wrap items-center justify-between gap-2 text-sm text-muted">
        <span>AI Text-to-SQL System with retrieval-augmented schema grounding</span>
        <span>
          Runs on <span className="measured text-ink-2" translate="no">{modelName}</span>, PostgreSQL 16 and Next.js 16
        </span>
      </div>
    </footer>
  );
}
