"use client";

import React, { useCallback, useEffect, useState } from 'react';
import { Play, RefreshCw } from 'lucide-react';
import {
  fetchRagAblation, RagAblation,
  fetchHistoryEval, runHistoryEval, HistoryEvalState,
  fetchBenchmarkStatus, triggerBenchmarkRun,
} from '@/services/api';

const pct = (v?: number | null) => (v == null ? '—' : `${(v * 100).toFixed(1)}%`);

// A hairline meter: static, so nothing animates width
function Meter({ value, tone = 'cool' }: { value: number; tone?: 'cool' | 'ok' }) {
  return (
    <div className="w-full h-1 bg-rule rounded-full overflow-hidden" aria-hidden="true">
      <div
        className={`h-1 rounded-full origin-left ${tone === 'ok' ? 'bg-ok' : 'bg-cool'}`}
        style={{ transform: `scaleX(${Math.max(0.01, Math.min(1, value))})` }}
      />
    </div>
  );
}

export default function RagImpactPanel() {
  const [abl, setAbl] = useState<RagAblation | null>(null);
  const [hist, setHist] = useState<HistoryEvalState | null>(null);
  const [benchRunning, setBenchRunning] = useState<'on' | 'off' | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setAbl(await fetchRagAblation()); } catch { /* panel simply stays empty */ }
    try { setHist(await fetchHistoryEval()); } catch { /* ignore */ }
  }, []);

  useEffect(() => { load(); }, [load]);

  const histRunning = !!hist?.status.is_running;

  // Poll while the past-queries run or a dashboard benchmark is in progress
  useEffect(() => {
    if (!histRunning && !benchRunning) return;
    const t = setInterval(async () => {
      try {
        if (histRunning) setHist(await fetchHistoryEval());
        if (benchRunning) {
          const st = await fetchBenchmarkStatus();
          if (st && !st.is_running) { setBenchRunning(null); setAbl(await fetchRagAblation()); }
        }
      } catch { /* keep polling */ }
    }, 2500);
    return () => clearInterval(t);
  }, [histRunning, benchRunning]);

  const startHistory = async () => {
    setMsg(null);
    try {
      const r = await runHistoryEval(200, 4);
      if (r.status === 'already_running') setMsg('A past-queries run is already in progress.');
      setHist(await fetchHistoryEval());
    } catch { setMsg('Could not start the past-queries run. Check that the backend is running.'); }
  };

  const startBench = async (rag: boolean) => {
    setMsg(null);
    try {
      const r = await triggerBenchmarkRun(undefined, undefined, rag);
      if (r.status === 'already_running') { setMsg('A benchmark is already running.'); return; }
      setBenchRunning(rag ? 'on' : 'off');
    } catch { setMsg('Could not start the benchmark. Check that the backend is running.'); }
  };

  const rows = abl?.ablation ? Object.entries(abl.ablation.summary) : [];
  const on = abl?.dashboard_runs?.on;
  const off = abl?.dashboard_runs?.off;
  const h = hist?.latest;
  const fractionDone = hist && hist.status.total ? hist.status.done / hist.status.total : 0;

  return (
    <section aria-labelledby="rag-impact-title" className="space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="rag-impact-title" className="text-2xl text-ink">Retrieval impact</h2>
        <button onClick={load} className="btn btn--sm">
          <RefreshCw className="w-4 h-4" aria-hidden="true" /><span>Refresh</span>
        </button>
      </div>

      {msg && <p role="status" className="panel px-4 py-3 text-sm text-ink-2">{msg}</p>}

      {/* 1. Dashboard benchmark: RAG on vs off */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-lg text-ink">30-question suite, retrieval on and off</h3>
          <div className="flex items-center gap-2">
            {(['off', 'on'] as const).map((mode) => (
              <button key={mode} onClick={() => startBench(mode === 'on')} disabled={!!benchRunning} className="btn btn--sm">
                {benchRunning === mode ? <RefreshCw className="w-4 h-4 spin" aria-hidden="true" /> : <Play className="w-4 h-4" aria-hidden="true" />}
                <span>{benchRunning === mode ? 'Running…' : `Run with Retrieval ${mode === 'on' ? 'On' : 'Off'}`}</span>
              </button>
            ))}
          </div>
        </div>
        <div className="panels grid-cols-1 sm:grid-cols-2">
          {([['off', off], ['on', on]] as const).map(([mode, r]) => (
            <div key={mode} className="px-4 py-4 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className={`chip ${mode === 'on' ? 'chip--instrument' : ''}`}>Retrieval {mode}</span>
                <span className="measured text-sm text-muted">{r ? new Date(r.run_timestamp).toLocaleString() : 'not run yet'}</span>
              </div>
              <p className="reading text-3xl">{r ? pct(r.metrics.execution_accuracy) : '—'}</p>
              <p className="text-sm text-muted">
                execution accuracy
                {r && (
                  <>
                    , <span className="measured">{r.total_cases}</span> cases, <span className="measured">{Math.round(r.metrics.avg_latency_ms)}</span> ms average
                  </>
                )}
              </p>
              <Meter value={r?.metrics.execution_accuracy ?? 0} />
            </div>
          ))}
        </div>
        <p className="text-sm text-muted max-w-[75ch]">
          With retrieval on, a benchmark question is never retrieved as its own example, so the score is not inflated.
        </p>
      </div>

      {/* 2. Ablation table */}
      {rows.length > 0 && (
        <div className="space-y-3">
          <h3 className="text-lg text-ink">
            Ablation
            {abl?.ablation?.run_timestamp && (
              <span className="measured text-sm text-muted ml-2">{new Date(abl.ablation.run_timestamp).toLocaleDateString()}</span>
            )}
          </h3>
          <div className="panel overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">Configuration</th>
                  <th scope="col" className="w-48">Execution accuracy</th>
                  <th scope="col" className="!text-right">Tables sent</th>
                  <th scope="col" className="!text-right">Prompt tokens</th>
                  <th scope="col" className="!text-right">Avg ms</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(([key, r]) => (
                  <tr key={key}>
                    <td className="text-ink"><span className="measured text-cool mr-2">{key}</span>{r.label}</td>
                    <td>
                      <div className="flex items-center gap-2"><span className="measured text-ink w-14">{pct(r.execution_accuracy)}</span><Meter value={r.execution_accuracy} /></div>
                    </td>
                    <td className="measured text-right">{r.avg_tables_in_prompt ? r.avg_tables_in_prompt.toFixed(1) : '-'}</td>
                    <td className="measured text-right">{Math.round(r.avg_prompt_tokens).toLocaleString()}</td>
                    <td className="measured text-right">{Math.round(r.avg_latency_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-sm text-muted max-w-[75ch]">
            Configuration A contains benchmark questions and answers in its prompt, so it scores higher than a fair test. Compare B (all tables, no examples) with C (retrieved tables only) and D (retrieved examples). One question is 3.3 points when n = 30, so treat 1-2 question gaps as noise.
          </p>
        </div>
      )}

      {/* 3. Past queries */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-lg text-ink">All past queries, retrieval on and off</h3>
          <button onClick={startHistory} disabled={histRunning} className="btn btn--primary btn--sm">
            {histRunning ? <RefreshCw className="w-4 h-4 spin" aria-hidden="true" /> : <Play className="w-4 h-4" aria-hidden="true" />}
            <span>{histRunning ? `Running ${hist?.status.done}/${hist?.status.total}…` : 'Re-run All Past Queries'}</span>
          </button>
        </div>

        {histRunning && (
          <div
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(fractionDone * 100)}
            aria-label="Past-queries run progress"
            className="w-full h-1.5 bg-rule rounded-full overflow-hidden"
          >
            <div
              className="h-1.5 bg-cool origin-left transition-transform duration-300"
              style={{ transform: `scaleX(${Math.max(0.01, fractionDone)})` }}
            />
          </div>
        )}
        {hist?.status.error && !histRunning && (
          <p role="alert" className="panel px-4 py-3 bg-bad-soft text-sm text-bad">{hist.status.error}</p>
        )}

        {h ? (
          <>
            <div className="panels grid-cols-1 sm:grid-cols-2">
              {([['off', h.off], ['on', h.on]] as const).map(([mode, side]) => (
                <div key={mode} className="px-4 py-4 space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className={`chip ${mode === 'on' ? 'chip--instrument' : ''}`}>Retrieval {mode}</span>
                    <span className="text-sm text-muted"><span className="measured">{side.prompts}</span> prompts</span>
                  </div>
                  <dl className="grid grid-cols-2 gap-3">
                    <div>
                      <dd className="reading text-2xl">{pct(side.executed_ok_rate)}</dd>
                      <dt className="text-sm text-muted mt-1">ran without error</dt>
                    </div>
                    <div>
                      <dd className="reading text-2xl text-cool">{pct(side.match_previous_rate)}</dd>
                      <dt className="text-sm text-muted mt-1">same rows as before (<span className="measured">{side.with_reference}</span>)</dt>
                    </div>
                  </dl>
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-rule text-sm text-muted">
                    <span>
                      <span className="measured text-ok">{side.guardrail_held}/{side.guardrail_total}</span> unsafe prompts blocked
                    </span>
                    <span><span className="measured">{Math.round(side.avg_latency_ms)}</span> ms</span>
                  </div>
                </div>
              ))}
            </div>
            <p className="text-sm text-muted">
              Retrieval fixed <span className="measured text-ink-2">{h.fixed}</span> and changed{' '}
              <span className="measured text-ink-2">{h.broke}</span> previously matching answers, across{' '}
              <span className="measured text-ink-2">{h.prompts}</span> prompts in{' '}
              <span className="measured text-ink-2">{h.runtime_seconds}</span> s with <span className="measured text-ink-2">{h.workers}</span> in parallel, on{' '}
              <span className="measured text-ink-2">{new Date(h.run_timestamp).toLocaleString()}</span>.
            </p>
          </>
        ) : (
          !histRunning && <p className="text-sm text-muted">Not run yet. This re-asks every prompt in your history, with and without retrieval, in parallel.</p>
        )}
        <p className="text-sm text-muted max-w-[75ch]">
          Past prompts have no hand-written correct answer. “Same rows as before” compares with the most recent successful SQL logged for the same prompt, so it measures consistency, not proven correctness.
        </p>
      </div>
    </section>
  );
}
