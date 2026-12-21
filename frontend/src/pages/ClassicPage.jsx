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
import "./ClassicPage.css";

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
    <div className="stack">
      <div className="page-header">
        <h1 className="page-title">University and shop demo</h1>
        <p className="page-intro">
          The original pipeline on 11 small tables. No roles here, so clinical tables are out of reach from this page.
        </p>
      </div>
      <Card className="question-card">
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (question.trim()) ask(question);
          }}
        >
          <Textarea aria-label="Question" rows={2} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Ask about students, orders or employees" />
          <div className="classic-options">
            <label className="retrieval-choice">
              <input type="checkbox" checked={useRetrieval} onChange={(e) => setUseRetrieval(e.target.checked)} />
              Use retrieval{rag?.available ? ` (${rag.index_project ?? rag.index_total ?? 0} solved examples)` : ""}
            </label>
            <Button type="submit" variant="primary" disabled={loading || !question.trim()}>
              {loading ? <Loader2 className="spinner" /> : <ArrowRight />} Ask
            </Button>
          </div>
        </form>
        <div className="example-list">
          {EXAMPLES.map((e) => (
            <button key={e} type="button" onClick={() => ask(e)} className="example-button">
              {e}
            </button>
          ))}
        </div>
      </Card>

      {problem && <Message tone="bad" title="That did not work">{problem}</Message>}

      <div className="classic-layout">
        <div className="classic-answer stack">
          {answer?.blocked && (
            <Message tone="bad" title={`Blocked${answer.blocked_operation ? `: ${answer.blocked_operation}` : ""}`}>
              <p>{answer.security_message || "Only read-only SELECT queries are allowed."}</p>
              {answer.suggested_safe_sql && <p className="safe-query-note">A safe query that only shows the affected rows is in the editor below.</p>}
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
              <div className="sql-editor">
                <Textarea aria-label="SQL" rows={5} className="sql-editor-field" value={sql} onChange={(e) => setSql(e.target.value)} spellCheck={false} />
                <div className="sql-editor-actions">
                  <Button size="sm" onClick={() => runSql(false)} disabled={loading || !sql.trim()}>
                    <Play /> Run SQL
                  </Button>
                  {answer.generated_sql && !answer.blocked && (
                    <span className="rating">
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
                  <p className="repair-note small-text muted-text">The first SQL failed and was corrected: {answer.repair.original_error}</p>
                )}
                {answer.rag?.schema?.tables && (
                  <details className="retrieval-details">
                    <summary>What retrieval sent to the model</summary>
                    <p>Tables: <span className="code-text">{answer.rag.schema.tables.join(", ")}</span></p>
                    <ul>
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
              <Button size="sm" className="run-anyway-button" onClick={() => runSql(true)}>Run it anyway</Button>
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
          <ul className="divided-list">
            {recent.map((item) => (
              <li key={item.id}>
                <button type="button" className="recent-question" onClick={() => ask(item.prompt)}>
                  {item.prompt}
                </button>
              </li>
            ))}
            {!recent.length && <li className="nothing-asked small-text muted-text">Nothing asked yet.</li>}
          </ul>
        </Card>
      </div>
    </div>
  );
}
