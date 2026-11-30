"use client";

import React, { useEffect, useState, useMemo } from 'react';
import Navbar from '@/components/Navbar';
import SiteFooter from '@/components/SiteFooter';
import { Search, RefreshCw, Check, Copy, X } from 'lucide-react';
import { fetchDatabaseSchema } from '@/services/api';
import RagStatusCard from '@/components/RagStatusCard';
import Link from 'next/link';

interface TableDetails {
  columns: string[];
  detailed_columns: string[];
  foreign_keys: string[];
}

const DOMAIN_MAP: Record<string, { label: string; domain: 'academic' | 'ecommerce' | 'corporate' }> = {
  departments: { label: 'Academic', domain: 'academic' },
  instructors: { label: 'Academic', domain: 'academic' },
  students: { label: 'Academic', domain: 'academic' },
  courses: { label: 'Academic', domain: 'academic' },
  enrollments: { label: 'Academic', domain: 'academic' },
  customers: { label: 'E-Commerce', domain: 'ecommerce' },
  orders: { label: 'E-Commerce', domain: 'ecommerce' },
  products: { label: 'E-Commerce', domain: 'ecommerce' },
  order_items: { label: 'E-Commerce', domain: 'ecommerce' },
  corp_departments: { label: 'Corporate', domain: 'corporate' },
  employees: { label: 'Corporate', domain: 'corporate' },
};

function parseColumn(colStr: string) {
  const parts = colStr.trim().split(/\s+/);
  const name = parts[0] || '';
  const type = parts.slice(1).join(' ') || 'VARCHAR';
  return { name, type };
}

function parseForeignKey(fkStr: string) {
  const cleaned = fkStr.replace(/[\['"\]]/g, '');
  const parts = cleaned.split('->').map(s => s.trim());
  const fromCol = parts[0] || '';
  const toParts = (parts[1] || '').split('.');
  const toTable = toParts[0] || '';
  const toCol = toParts[1] || '';
  return { fromCol, toTable, toCol };
}

export default function SchemaPage() {
  const [schema, setSchema] = useState<Record<string, TableDetails>>({});
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [selectedDomain, setSelectedDomain] = useState<'all' | 'academic' | 'ecommerce' | 'corporate'>('all');
  const [copiedTable, setCopiedTable] = useState<string | null>(null);

  const loadSchema = async () => {
    try {
      setRefreshing(true);
      const res = await fetchDatabaseSchema();
      setSchema(res.tables || {});
    } catch (err) {
      console.error('Failed to load DB schema:', err);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  useEffect(() => {
    loadSchema();
  }, []);

  const handleCopyTableName = (tableName: string) => {
    navigator.clipboard.writeText(tableName);
    setCopiedTable(tableName);
    setTimeout(() => setCopiedTable(null), 1500);
  };

  // Compute schema stats
  const stats = useMemo(() => {
    const tableNames = Object.keys(schema);
    let totalCols = 0;
    let totalFKs = 0;

    tableNames.forEach((t) => {
      totalCols += schema[t].columns?.length || 0;
      totalFKs += schema[t].foreign_keys?.length || 0;
    });

    return {
      tableCount: tableNames.length,
      colCount: totalCols,
      fkCount: totalFKs,
    };
  }, [schema]);

  // Filtered tables
  const filteredTables = useMemo(() => {
    return Object.entries(schema).filter(([tableName, details]) => {
      // Domain filter
      const domainInfo = DOMAIN_MAP[tableName];
      if (selectedDomain !== 'all') {
        if (!domainInfo || domainInfo.domain !== selectedDomain) return false;
      }

      // Search query filter
      if (!searchQuery.trim()) return true;
      const q = searchQuery.toLowerCase().trim();
      const matchTable = tableName.toLowerCase().includes(q);
      const matchCols = details.columns?.some((c) => c.toLowerCase().includes(q));
      return matchTable || matchCols;
    });
  }, [schema, selectedDomain, searchQuery]);

  const DOMAIN_TABS = [
    { id: 'all' as const, label: 'All tables', count: stats.tableCount },
    { id: 'academic' as const, label: 'Academic', count: 5 },
    { id: 'ecommerce' as const, label: 'E-Commerce', count: 4 },
    { id: 'corporate' as const, label: 'Corporate', count: 2 },
  ];

  return (
    <div className="min-h-screen flex flex-col">
      <Navbar />

      <main id="main" className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
        {/* Screen head with the schema's own figures */}
        <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-5 pb-6 border-b border-rule">
          <div className="max-w-[60ch]">
            <h1 className="text-2xl sm:text-3xl text-ink">Database Schema Explorer</h1>
            <p className="text-lg text-ink-2 mt-2">
              Live reflection of tables, data types, and relational foreign keys fed into the Gemini AI system prompt.
            </p>
          </div>
          <div className="flex flex-wrap items-end gap-x-8 gap-y-4">
            <dl className="flex items-end gap-6">
              <div>
                <dt className="text-sm text-muted">Tables</dt>
                <dd className="reading text-3xl text-cool">{stats.tableCount}</dd>
              </div>
              <div>
                <dt className="text-sm text-muted">Columns</dt>
                <dd className="reading text-3xl text-cool">{stats.colCount}</dd>
              </div>
              <div>
                <dt className="text-sm text-muted">Foreign keys</dt>
                <dd className="reading text-3xl text-cool">{stats.fkCount}</dd>
              </div>
            </dl>
            <button onClick={loadSchema} disabled={refreshing} className="btn">
              <RefreshCw className={`w-4 h-4 ${refreshing ? 'spin' : ''}`} aria-hidden="true" />
              <span>{refreshing ? 'Refreshing…' : 'Refresh Schema'}</span>
            </button>
          </div>
        </div>

        <RagStatusCard />

        {/* Filters */}
        <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
          <div role="group" aria-label="Domain" className="inline-flex flex-wrap gap-1 p-0.5 rounded-[var(--radius-control)] border border-rule bg-paper-3 self-start">
            {DOMAIN_TABS.map((tab) => (
              <button
                key={tab.id}
                onClick={() => setSelectedDomain(tab.id)}
                aria-pressed={selectedDomain === tab.id}
                className={`min-h-8 px-3 rounded-[calc(var(--radius-control)-2px)] text-sm font-medium whitespace-nowrap transition-colors duration-[var(--dur-short)] border ${
                  selectedDomain === tab.id ? 'bg-paper-2 text-ink border-rule-2' : 'text-muted hover:text-ink border-transparent'
                }`}
              >
                {tab.label} <span className="measured text-muted ml-1">{tab.count}</span>
              </button>
            ))}
          </div>

          <div className="relative w-full sm:w-72">
            <Search className="w-4 h-4 text-muted absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" aria-hidden="true" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              name="schema-search"
              aria-label="Search tables and columns"
              autoComplete="off"
              spellCheck={false}
              placeholder="Search table or column…"
              className="field pl-8 pr-9"
            />
            {searchQuery && (
              <button
                onClick={() => setSearchQuery('')}
                aria-label="Clear search"
                className="absolute right-1 top-1/2 -translate-y-1/2 btn btn--quiet btn--sm !min-h-7 !px-2"
              >
                <X className="w-4 h-4" aria-hidden="true" />
              </button>
            )}
          </div>
        </div>

        {loading ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-5" aria-label="Loading schema…">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="panel px-4 py-4 space-y-3">
                <div className="skeleton h-5 w-1/3" />
                <div className="skeleton h-3.5 w-full" />
                <div className="skeleton h-3.5 w-full" />
                <div className="skeleton h-3.5 w-2/3" />
              </div>
            ))}
          </div>
        ) : filteredTables.length === 0 ? (
          <div className="panel px-5 py-8 max-w-xl">
            <h2 className="text-lg text-ink">No matching tables found</h2>
            <p className="text-sm text-muted mt-1">
              No tables or columns match &quot;{searchQuery}&quot; under the selected domain filter.
            </p>
            <button onClick={() => { setSearchQuery(''); setSelectedDomain('all'); }} className="btn mt-4">
              Reset Filters
            </button>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            {filteredTables.map(([tableName, details]) => {
              const domainInfo = DOMAIN_MAP[tableName] || { label: 'General', domain: 'academic' };
              const isCopied = copiedTable === tableName;
              const fks = details.foreign_keys || [];

              return (
                <section key={tableName} aria-labelledby={`table-${tableName}`} className="panel flex flex-col overflow-hidden">
                  <div className="flex items-start justify-between gap-2 px-4 pt-4 pb-3">
                    <div className="min-w-0">
                      <h2 id={`table-${tableName}`} className="measured text-lg tracking-[-0.02em] text-ink" translate="no">{tableName}</h2>
                      <p className="text-sm text-muted mt-1">
                        {domainInfo.label}, <span className="measured">{details.columns?.length || 0}</span> columns
                        {fks.length > 0 && <>, <span className="measured">{fks.length}</span> foreign keys</>}
                      </p>
                    </div>
                    <button
                      onClick={() => handleCopyTableName(tableName)}
                      aria-label={`Copy table name ${tableName}`}
                      title="Copy table name"
                      className="btn btn--quiet btn--sm"
                    >
                      {isCopied ? <Check className="w-4 h-4 text-ok" aria-hidden="true" /> : <Copy className="w-4 h-4" aria-hidden="true" />}
                    </button>
                  </div>

                  <div className="max-h-64 overflow-y-auto overscroll-contain border-t border-rule">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th scope="col">Column</th>
                          <th scope="col">Type</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(details.detailed_columns || []).map((colStr: string, idx: number) => {
                          const { name: colName, type: colType } = parseColumn(colStr);
                          const isPk = idx === 0 || colName.endsWith('_id') && colName.startsWith(tableName.slice(0, 3));
                          const isMatch = !!searchQuery && colName.toLowerCase().includes(searchQuery.toLowerCase().trim());
                          return (
                            <tr key={idx} className={isMatch ? '[&>td]:!bg-accent-soft' : ''}>
                              <td className="measured" translate="no">
                                <span className={isMatch ? 'text-accent' : 'text-ink'}>{colName}</span>
                                {isPk && <span className="chip ml-2 !py-0">primary key</span>}
                              </td>
                              <td className="measured text-muted" translate="no">{colType}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>

                  {fks.length > 0 && (
                    <div className="px-4 py-3 border-t border-rule">
                      <h3 className="text-sm text-muted mb-2">Foreign keys</h3>
                      <ul className="space-y-1">
                        {fks.map((fkStr: string, idx: number) => {
                          const { fromCol, toTable, toCol } = parseForeignKey(fkStr);
                          return (
                            <li key={idx} className="measured text-sm text-ink-2" translate="no">
                              {fromCol} <span className="text-muted font-sans">references</span>{' '}
                              <span className="text-cool">{toTable}</span>
                              <span className="text-muted">({toCol})</span>
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  )}

                  <div className="mt-auto flex items-center justify-between gap-2 px-4 py-3 border-t border-rule text-sm text-muted">
                    <span><span className="measured">{details.columns?.length}</span> indexed fields</span>
                    <Link href="/" className="link">Query It in the Workspace</Link>
                  </div>
                </section>
              );
            })}
          </div>
        )}
      </main>

      <SiteFooter />
    </div>
  );
}
