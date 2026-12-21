import { useEffect, useState } from "react";
import { ResultsTable } from "@/components/shared/ResultsTable";
import { SqlBlock } from "@/components/shared/SqlBlock";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/field";
import { Message } from "@/components/ui/message";
import { getBenchmarks, getBenchmarkStatus, getHistoryEval, getRagAblation, runBenchmark, runHistoryEval } from "@/lib/api";
import "./ClassicBenchmarks.css";

const percent = (x) => (typeof x === "number" ? `${(100 * x).toFixed(1)}%` : "not measured");

// The benchmark of the original university / shop demo: 30 questions, run from here in the background.
export default function ClassicBenchmarks() {
  const [report, setReport] = useState(null);
  const [status, setStatus] = useState(null);
  const [ablation, setAblation] = useState(null);
  const [history, setHistory] = useState(null);
  const [problem, setProblem] = useState(null);
  const [search, setSearch] = useState("");
  const [show, setShow] = useState("all");

  useEffect(() => {
    getBenchmarks().then(setReport).catch((e) => setProblem(e.message));
    getRagAblation().then(setAblation).catch(() => setAblation(null));
    getHistoryEval().then(setHistory).catch(() => setHistory(null));
  }, []);

  // While a run is going on, ask for its progress every 2 seconds
  const running = status?.is_running || report?.is_running;
  const checking = history?.status?.is_running;
  useEffect(() => {
    if (!running && !checking) return;
    const timer = setInterval(async () => {
      if (running) {
        const now = await getBenchmarkStatus().catch(() => null);
        setStatus(now);
        if (now && !now.is_running) setReport(await getBenchmarks());
      }
      if (checking) setHistory(await getHistoryEval().catch(() => null));
    }, 2000);
    return () => clearInterval(timer);
  }, [running, checking]);

  async function start(action) {
    setProblem(null);
    try {
      await action();
      setStatus(await getBenchmarkStatus());
      setHistory(await getHistoryEval());
    } catch (error) {
      setProblem(error.message);
    }
  }

  const cases = (report?.cases || []).filter((c) => {
    const passed = show === "all" || (show === "passed") === c.exec_accuracy;
    return passed && c.prompt.toLowerCase().includes(search.toLowerCase());
  });
  const metrics = report?.metrics;
  const runs = ablation?.dashboard_runs || {};

  return (
    <Card>
      <CardHeader title="Original demo database" note="30 questions on the university, shop and HR tables">
        <span className="benchmark-buttons">
          <Button size="sm" disabled={running} onClick={() => start(() => runBenchmark(true))}>
            Run with retrieval
          </Button>
          <Button size="sm" disabled={running} onClick={() => start(() => runBenchmark(false))}>
            Run without
          </Button>
          <Button size="sm" disabled={checking} onClick={() => start(runHistoryEval)}>
            Replay past questions
          </Button>
        </span>
      </CardHeader>
      <div className="benchmark-body">
        {problem && <Message tone="bad">{problem}</Message>}
        {running && status && (
          <Message>
            Question {status.current_index} of {status.total_cases}: {status.current_prompt}
          </Message>
        )}
        {checking && (
          <Message>
            Replaying past questions: {history.status.done} of {history.status.total}
          </Message>
        )}
        {report && !metrics && <Message title="No results yet">Run the benchmark to create them.</Message>}
        {metrics && (
          <dl className="benchmark-numbers">
            {[
              ["Lenient accuracy", percent(metrics.execution_accuracy)],
              ["Strict accuracy", percent(metrics.execution_accuracy_strict)],
              ["Queries that ran", percent(metrics.generation_success_rate)],
              ["Same columns", percent(metrics.column_match_rate)],
              ["Average time", `${(metrics.avg_latency_ms / 1000).toFixed(1)} s`],
            ].map(([label, value]) => (
              <div key={label}>
                <dt className="small-text muted-text">{label}</dt>
                <dd className="benchmark-number">{value}</dd>
              </div>
            ))}
          </dl>
        )}
        {runs.on && runs.off && (
          <p className="small-text muted-text">
            Last run with retrieval: {percent(runs.on.metrics.execution_accuracy)}. Last run without:{" "}
            {percent(runs.off.metrics.execution_accuracy)} (lenient).
          </p>
        )}
        {ablation?.ablation?.summary && (
          <ul className="small-text muted-text">
            {Object.values(ablation.ablation.summary).map((row) => (
              <li key={row.label}>
                {row.label}: {percent(row.execution_accuracy)} of {row.n}, {Math.round(row.avg_prompt_tokens)} prompt tokens
              </li>
            ))}
          </ul>
        )}
        {history?.latest && (
          <p className="small-text muted-text">
            Replay of {history.latest.prompts} past questions: retrieval fixed {history.latest.fixed} and broke {history.latest.broke}.
          </p>
        )}
        {report?.cases?.length > 0 && (
          <details>
            <summary className="benchmark-summary">All {report.cases.length} questions</summary>
            <div className="benchmark-filters">
              <Input className="benchmark-search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search questions" aria-label="Search questions" />
              <Select label="Show" value={show} onChange={(e) => setShow(e.target.value)}>
                <option value="all">All</option>
                <option value="passed">Passed</option>
                <option value="failed">Failed</option>
              </Select>
            </div>
            <ul className="benchmark-questions divided-list">
              {cases.map((c) => (
                <li key={c.id}>
                  <details className="benchmark-question">
                    <summary className="small-text">
                      <Badge tone={c.exec_accuracy ? "good" : "bad"}>{c.exec_accuracy ? "passed" : "failed"}</Badge> {c.prompt}
                    </summary>
                    <SqlBlock sql={c.generated_sql || "-- no SQL"} />
                    {c.records?.length > 0 && <ResultsTable columns={c.columns} rows={c.records} />}
                  </details>
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </Card>
  );
}
