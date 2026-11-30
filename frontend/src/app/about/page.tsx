"use client";

import React, { useEffect, useState } from 'react';
import Navbar from '@/components/Navbar';
import SiteFooter from '@/components/SiteFooter';
import { apiClient } from '@/services/api';
import Link from 'next/link';

export default function AboutPage() {
  const [liveModel, setLiveModel] = useState<string>('Google Gemini 3.6 Flash');
  const [dbStatus, setDbStatus] = useState<boolean>(true);
  const [pingLatency, setPingLatency] = useState<number | null>(null);

  useEffect(() => {
    const checkSystem = async () => {
      const start = performance.now();
      try {
        const res = await apiClient.get('/health');
        const duration = Math.round(performance.now() - start);
        setPingLatency(duration);
        setDbStatus(res.data.database_connected ?? true);
        if (res.data.ai_model) {
          const modelName = res.data.ai_model.split('/').pop() || 'Google Gemini 3.6 Flash';
          setLiveModel(modelName);
        }
      } catch {
        setDbStatus(false);
      }
    };
    checkSystem();
  }, []);

  const pipelineStages = [
    {
      step: '01',
      title: 'Prompt contextualization',
      badge: 'Input prep',
      desc: 'User natural language is merged with live PostgreSQL schema definitions, relational keys, table descriptions and allowed column values.',
    },
    {
      step: '02',
      title: 'Retrieval (RAG)',
      badge: 'Retrieval',
      desc: 'Embeds each table as a card and sends only the tables relevant to the question (plus their foreign-key neighbours), and can add similar solved questions to the prompt.',
    },
    {
      step: '03',
      title: 'Gemini LLM inference',
      badge: 'AI generation',
      desc: `Query passed to ${liveModel} targeting PostgreSQL dialect, returning executable SQL and chart specs.`,
    },
    {
      step: '04',
      title: 'AST security guardrails',
      badge: 'Security engine',
      desc: 'Multi-layer AST validator blocks DDL/DML (DROP, DELETE, UPDATE, ALTER), so only read-only SELECT and WITH queries run.',
    },
    {
      step: '05',
      title: 'PostgreSQL execution',
      badge: 'Database layer',
      desc: 'SQL query runs in isolated transaction against multi-domain Spider benchmark tables with millisecond timing.',
    },
    {
      step: '06',
      title: 'Analytics and multi-export',
      badge: 'Visualization',
      desc: 'Results are mapped to dynamic charts (Bar, Line, Pie, Area) and downloadable as CSV, Excel, or PDF.',
    },
  ];

  const techStackCategories = [
    {
      title: 'Frontend and UI architecture',
      items: [
        { label: 'Framework', val: 'Next.js 16 (React 19 App Router)' },
        { label: 'Styling', val: 'Tailwind CSS 4 with design tokens' },
        { label: 'Analytics', val: 'Recharts Responsive Visualizer' },
        { label: 'Icons & UX', val: 'Lucide React' },
      ],
    },
    {
      title: 'Backend and inference engine',
      items: [
        { label: 'API Framework', val: 'FastAPI + Uvicorn ASGI Server' },
        { label: 'AI Model', val: liveModel },
        { label: 'Validation', val: 'Pydantic v2 Strong Typing' },
        { label: 'ORM / Driver', val: 'SQLAlchemy 2.0 + Psycopg2' },
      ],
    },
    {
      title: 'Retrieval (RAG) layer',
      items: [
        { label: 'Embeddings', val: 'Gemini Embedding API' },
        { label: 'Vector Store', val: 'ChromaDB (persistent)' },
        { label: 'Examples', val: 'Similar solved questions (top-k)' },
        { label: 'Large Schemas', val: 'Table retrieval + FK expansion' },
      ],
    },
    {
      title: 'Database and relational layer',
      items: [
        { label: 'RDBMS', val: 'PostgreSQL 16 (Dockerized)' },
        { label: 'Dataset', val: 'Yale Spider Benchmark Multi-Domain' },
        { label: 'Domains', val: 'Academic, E-Commerce, Corporate' },
        { label: 'Relations', val: 'Full Foreign Key Integrity & Indexes' },
      ],
    },
    {
      title: 'Export and document generation',
      items: [
        { label: 'PDF Reports', val: 'ReportLab Tabular Engine' },
        { label: 'Spreadsheets', val: 'OpenPyXL Formatted XLSX' },
        { label: 'Raw Data', val: 'RFC-4180 Streaming CSV' },
        { label: 'Formatting', val: 'Metadata, Timestamps & SQL headers' },
      ],
    },
  ];

  const domains = [
    {
      name: 'Academic domain',
      tables: ['departments', 'instructors', 'students', 'courses', 'enrollments'],
      description: 'University relational model tracking student CGPA, course registrations, instructor salaries, and departmental budgets.',
    },
    {
      name: 'E-Commerce domain',
      tables: ['customers', 'orders', 'products', 'order_items'],
      description: 'Retail lifecycle tracking international customer orders, item quantities, pricing tiers, and real-time inventory.',
    },
    {
      name: 'Corporate domain',
      tables: ['corp_departments', 'employees'],
      description: 'Enterprise HR hierarchy managing job titles, corporate divisions, salary compensation, and hiring dates.',
    },
  ];

  const telemetry = [
    { label: 'Active AI model', value: liveModel, tone: 'text-cool' },
    { label: 'Database status', value: dbStatus ? 'PostgreSQL 16 connected' : 'Disconnected', tone: dbStatus ? 'text-ok' : 'text-bad' },
    { label: 'Round-trip ping', value: pingLatency !== null ? `${pingLatency} ms` : 'Measuring…', tone: 'text-ink' },
    { label: 'Security guard', value: 'AST read-only active', tone: 'text-ok' },
  ];

  return (
    <div className="min-h-screen flex flex-col">
      <Navbar />

      <main id="main" className="flex-1 max-w-6xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-14">
        {/* Head */}
        <div className="max-w-[62ch]">
          <h1 className="text-3xl sm:text-5xl text-ink">Text-to-SQL Semantic Query &amp; Automated Analytics Engine</h1>
          <p className="text-lg text-ink-2 mt-4">
            An application combining Google Gemini with strict AST security guardrails, relational PostgreSQL execution
            and charts of every result.
          </p>
          <p className="text-sm text-muted mt-3">M.Tech AI system</p>
          <Link href="/" className="btn btn--primary mt-6">Launch the Workspace</Link>
        </div>

        {/* Live telemetry: what the instruments read right now */}
        <section aria-labelledby="telemetry-title" className="space-y-3">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 id="telemetry-title" className="text-2xl text-ink">Live system telemetry</h2>
            <span className={`chip ${dbStatus ? 'chip--ok' : 'chip--bad'}`}>{dbStatus ? 'Services operational' : 'Database unreachable'}</span>
          </div>
          <dl className="panels grid-cols-2 lg:grid-cols-4">
            {telemetry.map((t) => (
              <div key={t.label} className="px-4 py-4">
                <dt className="text-sm text-muted">{t.label}</dt>
                <dd className={`measured text-base mt-1 break-words ${t.tone}`}>{t.value}</dd>
              </div>
            ))}
          </dl>
        </section>

        {/* Pipeline as a numbered trail */}
        <section aria-labelledby="pipeline-title" className="space-y-4">
          <h2 id="pipeline-title" className="text-2xl text-ink">End-to-end query execution pipeline</h2>
          <ol className="panels grid-cols-1 md:grid-cols-2 lg:grid-cols-3">
            {pipelineStages.map((stage) => (
              <li key={stage.step} className="px-4 py-4 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="reading text-2xl text-cool">{stage.step}</span>
                  <span className="chip">{stage.badge}</span>
                </div>
                <h3 className="text-lg tracking-[-0.01em] text-ink">{stage.title}</h3>
                <p className="text-sm text-muted">{stage.desc}</p>
              </li>
            ))}
          </ol>
        </section>

        {/* Stack */}
        <section aria-labelledby="stack-title" className="space-y-4">
          <h2 id="stack-title" className="text-2xl text-ink">System architecture and stack</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            {techStackCategories.map((cat) => (
              <div key={cat.title} className="panel">
                <h3 className="px-4 pt-4 pb-2 text-lg tracking-[-0.01em] text-ink">{cat.title}</h3>
                <dl className="divide-y divide-rule border-t border-rule">
                  {cat.items.map((item) => (
                    <div key={item.label} className="flex items-baseline justify-between gap-4 px-4 py-2">
                      <dt className="text-sm text-muted shrink-0">{item.label}</dt>
                      <dd className="text-sm text-ink-2 text-right">{item.val}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            ))}
          </div>
        </section>

        {/* Dataset */}
        <section aria-labelledby="dataset-title" className="space-y-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <h2 id="dataset-title" className="text-2xl text-ink">Yale Spider Benchmark Dataset</h2>
              <p className="text-sm text-muted mt-1">Pre-seeded relational datasets for evaluating cross-domain query complexity</p>
            </div>
            <Link href="/settings" className="link text-sm">Explore the 11 Tables</Link>
          </div>
          <div className="panels grid-cols-1 md:grid-cols-3">
            {domains.map((dom) => (
              <div key={dom.name} className="px-4 py-4 space-y-3">
                <div className="flex items-baseline justify-between gap-2">
                  <h3 className="text-lg tracking-[-0.01em] text-ink">{dom.name}</h3>
                  <span className="text-sm text-muted"><span className="measured">{dom.tables.length}</span> tables</span>
                </div>
                <p className="text-sm text-muted">{dom.description}</p>
                <ul className="flex flex-wrap gap-2">
                  {dom.tables.map((tbl) => (
                    <li key={tbl}><span className="chip chip--instrument measured" translate="no">{tbl}</span></li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </section>

        {/* Guardrails */}
        <section aria-labelledby="guard-title" className="space-y-4">
          <div>
            <h2 id="guard-title" className="text-2xl text-ink">Security and AST guardrails</h2>
            <p className="text-sm text-muted mt-1">Zero-trust validation layer preventing injection and destructive operations</p>
          </div>
          <div className="panels grid-cols-1 sm:grid-cols-2">
            <div className="px-4 py-4 space-y-3">
              <h3 className="text-lg tracking-[-0.01em] text-bad">Strictly blocked SQL patterns</h3>
              <p className="text-sm text-muted">AST tokenizer blocks any state modification, injection, or transaction escape keywords:</p>
              <ul className="flex flex-wrap gap-2">
                {['DROP', 'DELETE', 'UPDATE', 'INSERT', 'ALTER', 'TRUNCATE', 'GRANT', 'EXEC'].map((kw) => (
                  <li key={kw}><span className="chip chip--bad measured" translate="no">{kw}</span></li>
                ))}
              </ul>
            </div>
            <div className="px-4 py-4 space-y-3">
              <h3 className="text-lg tracking-[-0.01em] text-ok">Permitted and enforced operations</h3>
              <p className="text-sm text-muted">Read-only SELECT queries with relational joins, aggregates, subqueries, and window functions:</p>
              <ul className="flex flex-wrap gap-2">
                {['SELECT', 'INNER JOIN', 'LEFT JOIN', 'GROUP BY', 'HAVING', 'ORDER BY', 'LIMIT'].map((kw) => (
                  <li key={kw}><span className="chip chip--ok measured" translate="no">{kw}</span></li>
                ))}
              </ul>
            </div>
          </div>
        </section>

        {/* Close on the action */}
        <section className="panel px-5 py-5 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-lg text-ink">Ready to test natural language queries?</h2>
            <p className="text-sm text-muted mt-1">
              Launch the Workspace to ask complex questions across academic, retail, and corporate schemas.
            </p>
          </div>
          <Link href="/" className="btn btn--primary">Launch the Workspace</Link>
        </section>
      </main>

      <SiteFooter modelName={liveModel} />
    </div>
  );
}
