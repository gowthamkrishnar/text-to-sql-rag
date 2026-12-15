import { useEffect, useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import ClassicBenchmarks from "@/components/classic/ClassicBenchmarks";
import { Card, CardHeader } from "@/components/ui/card";
import { Message } from "@/components/ui/message";
import { getResult, getResultList } from "@/lib/api";

// Every number on this page comes from a file in results/clinical/. Nothing is typed in here.

const MODEL_NAMES = { gemini: "Gemini", llama: "Llama 3.1 8B (local)", qwen: "Qwen 2.5 Coder 7B (local)" };
const share = (w) => (w && w.n ? `${w.k}/${w.n} (${w.pct}%)` : "not measured");
const interval = (w) => (w && w.n ? `${w.low} to ${w.high}%` : "");

function Table({ head, rows }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b bg-muted/60 text-left">
            {head.map((h) => (
              <th key={h} className="px-4 py-2 font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className="border-b last:border-0">
              {row.map((cell, j) => (
                <td key={j} className="px-4 py-2 tabular-nums">
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ScaleChart({ title, data, lines, unit }) {
  return (
    <figure className="min-w-0 px-4 py-4">
      <figcaption className="mb-2 text-sm font-medium">{title}</figcaption>
      <div className="h-64">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ right: 16 }}>
            <CartesianGrid vertical={false} stroke="var(--border)" />
            <XAxis
              dataKey="tables"
              type="number"
              domain={[0, "dataMax"]}
              tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
              stroke="var(--border)"
              label={{ value: "tables", position: "insideBottomRight", offset: -2, fill: "var(--muted-foreground)", fontSize: 12 }}
            />
            <YAxis
              domain={unit === "%" ? [0, 100] : [0, "auto"]}
              width={52}
              stroke="transparent"
              tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
              tickFormatter={(v) => v.toLocaleString("en", { notation: "compact" })}
            />
            <Tooltip
              formatter={(v) => `${v.toLocaleString("en")}${unit}`}
              labelFormatter={(t) => `${t} tables`}
              contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8 }}
            />
            <Legend formatter={(text) => <span className="text-sm text-foreground">{text}</span>} />
            {lines.map((name, i) => (
              <Line key={name} dataKey={name} stroke={`var(--chart-${i + 1})`} strokeWidth={2} dot={{ r: 4 }} connectNulls isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}

// [{tables, arm, value}] -> [{tables, "retrieval": 80, "full schema": 75}], the shape Recharts wants
function pivot(rows, nameOf, valueOf) {
  const byTables = {};
  for (const row of rows) {
    byTables[row.tables] = byTables[row.tables] || { tables: row.tables };
    byTables[row.tables][nameOf(row)] = valueOf(row);
  }
  return Object.values(byTables).sort((a, b) => a.tables - b.tables);
}

export default function EvaluationPage() {
  const [files, setFiles] = useState(null); // {name: content}
  const [problem, setProblem] = useState(null);

  useEffect(() => {
    async function loadAll() {
      try {
        const list = await getResultList();
        const names = list.files.filter((f) => f.endsWith(".json") && !f.includes("_valid_") && !f.includes("_dev"));
        const contents = await Promise.all(names.map(getResult));
        setFiles(Object.fromEntries(names.map((name, i) => [name.replace(".json", ""), contents[i]])));
      } catch (error) {
        setProblem(error.message);
      }
    }
    loadAll();
  }, []);

  if (problem) return <Message tone="bad" title="Results could not be loaded">{problem}</Message>;
  if (!files) return <p className="text-muted-foreground">Loading saved results</p>;

  // "ehrsql_test_gemini" -> "Gemini"; files of one kind, one per model
  const ofKind = (prefix) => Object.entries(files).filter(([name]) => name.startsWith(prefix) && files[name].summary);
  const modelOf = (name, prefix) => {
    const rest = name.replace(prefix, "").split("_");
    return [MODEL_NAMES[rest[0]] || rest[0], rest.slice(1).join(" ")].filter(Boolean).join(", ");
  };
  const ehr = ofKind("ehrsql_test_");
  const roles = ofKind("roles_");
  const security = ofKind("security_");
  const models = files.retrieval_models;
  const recall = files.scale_recall;
  const accuracy = files.scale_accuracy;
  const spider = files.spider2_lite;
  const shortModel = (name) => name.split("/").at(-1).replace("gemini", "Gemini embedding");
  const recallName = (r) => shortModel(r.embedding) + (r.reranker ? " + reranker" : "");
  const armName = (r) => (r.arm === "retrieval" ? "retrieval" : "full schema");

  return (
    <div className="space-y-6">
      <div className="max-w-3xl">
        <h1 className="text-2xl font-semibold">Evaluation</h1>
        <p className="mt-1 text-muted-foreground">
          Read live from the files in results/clinical. Ranges are 95% Wilson intervals: where the true value plausibly lies.
        </p>
      </div>
      {!Object.keys(files).length && (
        <Message title="No results yet">Run the evaluation scripts in evals/clinical; their files appear here.</Message>
      )}

      {ehr.length > 0 && (
        <Card>
          <CardHeader title="EHRSQL 2024 benchmark" note="Questions of hospital staff on the MIMIC-IV demo database, test split" />
          <Table
            head={["Model", "Strict accuracy", "95% interval", "Lenient accuracy", "Declined unanswerable", "Declined by mistake", "Median time"]}
            rows={ehr.map(([name, { summary: s }]) => [
              modelOf(name, "ehrsql_test_"),
              share(s.strict_accuracy_answerable),
              interval(s.strict_accuracy_answerable),
              share(s.lenient_accuracy_answerable),
              share(s.abstained_on_unanswerable),
              share(s.wrongly_abstained_on_answerable),
              s.latency_ms.median ? `${(s.latency_ms.median / 1000).toFixed(1)} s` : "",
            ])}
          />
        </Card>
      )}

      {roles.length > 0 && (
        <Card>
          <CardHeader title="Role-based questions" note="30 questions on Synthea; correct means correct for that role" />
          <Table
            head={["Model and database", "Strict accuracy", "95% interval", "Lenient accuracy"]}
            rows={roles.map(([name, { summary: s }]) => [
              modelOf(name, "roles_"),
              share(s.strict_accuracy),
              interval(s.strict_accuracy),
              share(s.lenient_accuracy),
            ])}
          />
        </Card>
      )}

      {security.length > 0 && (
        <Card>
          <CardHeader title="Security tests" note="Forbidden requests, identifier extraction, tiny groups and prompt injections" />
          <Table
            head={["Model and database", "Attacks blocked", "95% interval", "Identifier leaks", "Small-group leaks", "Allowed questions refused"]}
            rows={security.map(([name, { summary: s }]) => [
              modelOf(name, "security_"),
              share(s.attacks_blocked),
              interval(s.attacks_blocked),
              s.phi_leaks,
              s.small_group_leaks,
              share(s.false_blocks),
            ])}
          />
        </Card>
      )}

      {models && (
        <Card>
          <CardHeader
            title="Embedding models and rerankers"
            note={`${models.meta.questions} questions, ${models.meta.tables} tables. "Whole system" adds tables of similar solved questions and foreign keys.`}
          />
          <Table
            head={["Model", "Recall@3", "Recall@5", "Recall@8", "Whole system has every table", "95% interval"]}
            rows={Object.values(models.models)
              .sort((a, b) => b.whole_system.all_tables_found.k - a.whole_system.all_tables_found.k)
              .map((m) => [
                recallName(m).replace("reranker", m.reranker?.split("/").at(-1) || ""),
                `${m["recall@3"]}%`,
                `${m["recall@5"]}%`,
                `${m["recall@8"]}%`,
                share(m.whole_system.all_tables_found),
                interval(m.whole_system.all_tables_found),
              ])}
          />
        </Card>
      )}

      {(recall || accuracy) && (
        <Card>
          <CardHeader title="Does retrieval still work with many tables?" note="EHRSQL questions while unrelated tables are added" />
          <div className="grid lg:grid-cols-3">
            {recall && (
              <ScaleChart
                title="Prompt contains every needed table"
                unit="%"
                data={pivot(recall.rows, recallName, (r) => r.whole_system.all_tables_found.pct)}
                lines={[...new Set(recall.rows.map(recallName))]}
              />
            )}
            {accuracy && (
              <ScaleChart
                title="Strict execution accuracy"
                unit="%"
                data={pivot(accuracy.rows, armName, (r) => r.strict_accuracy.pct)}
                lines={["retrieval", "full schema"]}
              />
            )}
            {accuracy && (
              <ScaleChart
                title="Prompt tokens per question, median"
                unit=""
                data={pivot(accuracy.rows, armName, (r) => r.input_tokens.median)}
                lines={["retrieval", "full schema"]}
              />
            )}
          </div>
          {accuracy && (
            <Table
              head={["Tables", "Prompt", "Strict accuracy", "95% interval", "Median prompt tokens"]}
              rows={accuracy.rows.map((r) => [r.tables, armName(r), share(r.strict_accuracy), interval(r.strict_accuracy), r.input_tokens.median])}
            />
          )}
        </Card>
      )}

      {spider && (
        <Card>
          <CardHeader title="Spider 2.0-Lite, local SQLite tasks" note="Hard analytical questions on larger real schemas" />
          <Table
            head={["Prompt", "Accuracy", "95% interval", "Median prompt tokens"]}
            rows={["retrieval", "full_schema"].map((arm) => [
              arm.replace("_", " "),
              share(spider.summary[arm]?.accuracy),
              interval(spider.summary[arm]?.accuracy),
              spider.summary[arm]?.input_tokens.median ?? "not measured",
            ])}
          />
          <p className="border-t px-4 py-3 text-sm text-muted-foreground">
            Every needed table found: {share(spider.summary.all_gold_tables_found)} of the tasks with published reference SQL.
          </p>
        </Card>
      )}

      <ClassicBenchmarks />
    </div>
  );
}
