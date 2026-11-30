"use client";

import React, { useState, useEffect } from 'react';
import { Download, X, Loader2, Check } from 'lucide-react';
import { exportQueryData } from '@/services/api';

interface ExportModalProps {
  isOpen: boolean;
  onClose: () => void;
  columns: string[];
  rows: Record<string, any>[];
  sqlQuery: string;
}

const EXPORT_FORMATS = [
  { id: 'csv' as const, title: 'CSV (.csv)', subtitle: 'Universal tabular data, RFC-4180 compliant' },
  { id: 'excel' as const, title: 'Excel workbook (.xlsx)', subtitle: 'Formatted spreadsheet with styled table headers and auto-fit columns' },
  { id: 'pdf' as const, title: 'PDF report (.pdf)', subtitle: 'Print-ready report containing the SQL query, metadata and data table' },
];

export default function ExportModal({ isOpen, onClose, columns, rows, sqlQuery }: ExportModalProps) {
  const [downloadingFormat, setDownloadingFormat] = useState<string | null>(null);
  const [successFormat, setSuccessFormat] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  // Close on Escape key press
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !downloadingFormat) {
        onClose();
      }
    };
    if (isOpen) {
      window.addEventListener('keydown', handleKeyDown);
    }
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, downloadingFormat, onClose]);

  if (!isOpen) return null;

  const handleExport = async (format: 'csv' | 'excel' | 'pdf') => {
    try {
      setExportError(null);
      setDownloadingFormat(format);
      await exportQueryData(columns, rows, sqlQuery, format);
      setSuccessFormat(format);
      setTimeout(() => {
        setSuccessFormat(null);
        onClose();
      }, 900);
    } catch (err: any) {
      console.error('Export failed:', err);
      setExportError(err?.response?.data?.detail || 'Export failed. Check that the backend is running, then try again.');
    } finally {
      setDownloadingFormat(null);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-paper-3/85 p-4 overscroll-contain">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="export-dialog-title"
        className="panel w-full max-w-lg overscroll-contain"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 px-5 py-4 border-b border-rule">
          <div>
            <h2 id="export-dialog-title" className="text-lg text-ink">Export query results</h2>
            <p className="text-sm text-muted mt-1">
              <span className="measured text-cool">{rows.length}</span> rows,{' '}
              <span className="measured text-cool">{columns.length}</span> columns
            </p>
          </div>
          <button onClick={onClose} disabled={!!downloadingFormat} aria-label="Close export dialog" className="btn btn--quiet btn--sm">
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>

        {exportError && (
          <p role="alert" className="px-5 py-3 border-b border-rule bg-bad-soft text-sm text-bad">
            {exportError}
          </p>
        )}

        <ul className="divide-y divide-rule">
          {EXPORT_FORMATS.map((fmt) => {
            const isCurrentDownloading = downloadingFormat === fmt.id;
            const isCurrentSuccess = successFormat === fmt.id;
            return (
              <li key={fmt.id}>
                <button
                  onClick={() => handleExport(fmt.id)}
                  disabled={!!downloadingFormat}
                  className="w-full flex items-center justify-between gap-3 px-5 py-4 text-left hover:bg-paper-3 transition-colors duration-[var(--dur-short)] disabled:opacity-50 group"
                >
                  <span className="min-w-0">
                    <span className="block text-base text-ink">{fmt.title}</span>
                    <span className="block text-sm text-muted">{fmt.subtitle}</span>
                  </span>
                  <span className="shrink-0 text-muted group-hover:text-accent" aria-live="polite">
                    {isCurrentDownloading ? (
                      <Loader2 className="w-4 h-4 spin" aria-label="Downloading…" />
                    ) : isCurrentSuccess ? (
                      <Check className="w-4 h-4 text-ok" aria-label="Downloaded" />
                    ) : (
                      <Download className="w-4 h-4" aria-hidden="true" />
                    )}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>

        <div className="flex items-center justify-between px-5 py-3 border-t border-rule">
          <span className="text-sm text-muted">Generated directly from PostgreSQL</span>
          <button onClick={onClose} disabled={!!downloadingFormat} className="btn btn--sm">
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}
