import { useEffect, useState } from "react";
import { ArrowRight, Loader2, Play, ThumbsDown, ThumbsUp } from "lucide-react";
import { ExportButtons } from "@/components/shared/ExportButtons";
import { ResultChart } from "@/components/shared/ResultChart";
import { ResultsTable } from "@/components/shared/ResultsTable";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Textarea } from "@/components/ui/field";
import { Message } from "@/components/ui/message";
import { askClassic, executeSql, getHistory, getRagStatus, sendFeedback } from "@/lib/api";

const EXAMPLES = [
  "Show students with a CGPA above 9",
  "Total revenue per product category",
  "Average salary per corporate department",
  "Which courses have the most enrollments?",
];
const CONFIDENCE = { high: "good", medium: "warn", low: "bad" };

// The original application: university, shop and HR tables, no roles. The SQL can be edited and run again.
export default function ClassicPage() {
  const [question, setQuestion] = useState("");
  const [useRetrieval, setUseRetrieval] = useState(true);
  const [loading, setLoading] = useState(false);
  const [answer, setAnswer] = useState(null);
  const [sql, setSql] = useState("");
  const [problem, setProblem] = useState(null);
  const [rated, setRated] = useState(false);
  const [recent, setRecent] = useState([]);
  const [rag, setRag] = useState(null);

  const loadRecent = () =>
    getHistory()
      .then((data) => setRecent(data.history.slice(0, 6)))
      .catch(() => setRecent([]));

  useEffect(() => {
    loadRecent();
    getRagStatus().then(setRag).catch(() => setRag(null));
  }, []);

  async function run(work) {
    setLoading(true);
    setProblem(null);
    try {
      await work();
    } catch (error) {
      setProblem(error.message);
    } finally {
      setLoading(false);
    }
  }

  const ask = (text) =>
    run(async () => {
      setQuestion(text);
      const data = await askClassic(text, useRetrieval);
      setAnswer(data);
      setSql(data.generated_sql || data.suggested_safe_sql || "");
      setRated(false);
      loadRecent();
    });

  // Runs the SQL in the editor. The old explanation and confidence belonged to the model's SQL, so they are dropped.
  const runSql = (confirm) =>
    run(async () => {
      const execution = await executeSql(sql, confirm);
      setAnswer({ prompt: question, execution, blocked: execution.blocked, security_message: execution.error });
    });

  async function rate(rating) {
    await sendFeedback({ history_id: answer.history_id, prompt: answer.prompt, sql_query: answer.generated_sql, rating }).catch(
      (error) => setProblem(error.message),
    );
    setRated(true);
  }

  const execution = answer?.execution;
  const plan = execution?.plan;
  return (
    <div className="space-y-5">
      <div className="max-w-3xl">
        <h1 className="text-2xl font-semibold">University and shop demo</h1>
        <p className="mt-1 text-muted-foreground">
          The original pipeline on 11 small tables. No roles here, so clinical tables are out of reach from this page.
        </p>
      </div>
      <Card className="p-4">
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (question.trim()) ask(question);
          }}
        >
          <Textarea aria-label="Question" rows={2} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Ask about students, orders or employees" />
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={useRetrieval} onChange={(e) => setUseRetrieval(e.target.checked)} />
              Use retrieval{rag?.available ? ` (${rag.index_project ?? rag.index_total ?? 0} solved examples)` : ""}
            </label>
            <Button type="submit" variant="primary" disabled={loading || !question.trim()}>
              {loading ? <Loader2 className="animate-spin" /> : <ArrowRight />} Ask
            </Button>
          </div>
        </form>
        <div className="mt-4 flex flex-wrap gap-2">
          {EXAMPLES.map((e) => (
            <button key={e} type="button" onClick={() => ask(e)} className="rounded-md bg-muted px-3 py-1.5 text-sm text-muted-foreground hover:text-foreground">
              {e}
            </button>
          ))}
        </div>
      </Card>

      {problem && <Message tone="bad" title="That did not work">{problem}</Message>}

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <div className="min-w-0 space-y-5">
          {answer?.blocked && (
            <Message tone="bad" title={`Blocked${answer.blocked_operation ? `: ${answer.blocked_operation}` : ""}`}>
              <p>{answer.security_message || "Only read-only SELECT queries are allowed."}</p>
              {answer.suggested_safe_sql && <p className="mt-1">A safe query that only shows the affected rows is in the editor below.</p>}
            </Message>
          )}
          {answer && (
            <Card>
              <CardHeader title="SQL" note={answer.explanation}>
                {answer.confidence && (
                  <Badge tone={CONFIDENCE[answer.confidence.level]} title={answer.confidence.reasons.join("; ")}>
                    {answer.confidence.level} confidence
                  </Badge>
                )}
              </CardHeader>
              <div className="p-4">
                <Textarea aria-label="SQL" rows={5} className="font-mono text-sm" value={sql} onChange={(e) => setSql(e.target.value)} spellCheck={false} />
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <Button size="sm" onClick={() => runSql(false)} disabled={loading || !sql.trim()}>
                    <Play /> Run SQL
                  </Button>
                  {answer.generated_sql && !answer.blocked && (
                    <span className="ml-auto flex items-center gap-1 text-sm text-muted-foreground">
                      {rated ? (
                        "Thanks, saved."
                      ) : (
                        <>
                          Correct?
                          <Button variant="ghost" size="icon" onClick={() => rate(1)} aria-label="The SQL is correct">
                            <ThumbsUp />
                          </Button>
                          <Button variant="ghost" size="icon" onClick={() => rate(-1)} aria-label="The SQL is wrong">
                            <ThumbsDown />
                          </Button>
                        </>
                      )}
                    </span>
                  )}
                </div>
                {answer.repair?.repaired && (
                  <p className="mt-2 text-sm text-muted-foreground">The first SQL failed and was corrected: {answer.repair.original_error}</p>
                )}
                {answer.rag?.schema?.tables && (
                  <details className="mt-3 text-sm">
                    <summary>What retrieval sent to the model</summary>
                    <p className="mt-2">Tables: <span className="font-mono">{answer.rag.schema.tables.join(", ")}</span></p>
                    <ul className="mt-2 list-disc pl-5 text-muted-foreground">
                      {(answer.rag.examples?.items || []).map((x) => (
                        <li key={x.question}>
                          {x.question} ({Math.round(x.score * 100)}% similar)
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </div>
            </Card>
          )}
          {execution?.needs_confirmation && (
            <Message tone="warn" title="Not run yet: this query looks very large">
              <p>{execution.error}</p>
              <Button size="sm" className="mt-2" onClick={() => runSql(true)}>Run it anyway</Button>
            </Message>
          )}
          {execution?.error && !execution.blocked && !execution.needs_confirmation && (
            <Message tone="bad" title="The query did not run">{execution.error}</Message>
          )}
          {execution?.success && (
            <Card>
              <CardHeader
                title="Result"
                note={`${execution.row_count} rows${execution.truncated ? " (cut at the limit)" : ""} in ${execution.execution_time_ms} ms${
                  plan ? `, planner cost ${Math.round(plan.total_cost)}` : ""
                }`}
              >
                <ExportButtons columns={execution.columns} rows={execution.rows} sql={execution.sql_query} />
              </CardHeader>
              <ResultsTable key={execution.sql_query} columns={execution.columns} rows={execution.rows} />
              <ResultChart columns={execution.columns} rows={execution.rows} />
            </Card>
          )}
        </div>
        <Card>
          <CardHeader title="Recent questions" />
          <ul className="divide-y">
            {recent.map((item) => (
              <li key={item.id}>
                <button type="button" className="w-full px-4 py-2 text-left text-sm hover:bg-muted" onClick={() => ask(item.prompt)}>
                  {item.prompt}
                </button>
              </li>
            ))}
            {!recent.length && <li className="px-4 py-3 text-sm text-muted-foreground">Nothing asked yet.</li>}
          </ul>
        </Card>
      </div>
    </div>
  );
}
