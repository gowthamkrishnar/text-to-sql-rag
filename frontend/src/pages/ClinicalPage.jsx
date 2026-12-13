import { useEffect, useState } from "react";
import { ArrowRight, Loader2 } from "lucide-react";
import { AnswerCard } from "@/components/clinical/AnswerCard";
import { PipelineTrace } from "@/components/clinical/PipelineTrace";
import { RetrievedTables } from "@/components/clinical/RetrievedTables";
import { RoleSwitcher } from "@/components/clinical/RoleSwitcher";
import { SqlBlock } from "@/components/shared/SqlBlock";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Input, Select, Textarea } from "@/components/ui/field";
import { Message } from "@/components/ui/message";
import { askClinical, getClinicalInfo } from "@/lib/api";

const EXAMPLES = {
  synthea: [
    "What is the average HbA1c of patients with type 2 diabetes in the last 6 months?",
    "How many patients have hypertension in each city?",
    "Show the names, SSN and birth date of patients who take metformin",
    "Average systolic blood pressure by gender",
    "Which patients have an allergy?",
  ],
  ehrsql: [
    "What are the top five most frequent diagnoses?",
    "How many patients were prescribed insulin in 2100?",
    "What is the average age of admitted patients by insurance?",
    "Which operating rooms are free tomorrow?",
  ],
};

export default function ClinicalPage() {
  const [info, setInfo] = useState(null); // datasets, users and models, loaded once
  const [problem, setProblem] = useState(null);
  const [dataset, setDataset] = useState("synthea");
  const [username, setUsername] = useState("");
  const [model, setModel] = useState("gemini");
  const [apiKey, setApiKey] = useState("");
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [asked, setAsked] = useState("");

  useEffect(() => {
    getClinicalInfo()
      .then((data) => {
        setInfo(data);
        const clinician = data.users.find((u) => u.role === "clinician");
        setUsername((clinician || data.users[0])?.username || "");
      })
      .catch((error) => setProblem(error.message));
  }, []);

  // Asks the question as a certain user. The role switcher calls it again with the same question and another user.
  async function ask(text, asUser = username) {
    if (!text.trim()) return;
    setLoading(true);
    setProblem(null);
    setResult(null);
    setAsked(text);
    try {
      setResult(await askClinical({ question: text, dataset, model, username: asUser, apiKey }));
    } catch (error) {
      setProblem(error.message);
    } finally {
      setLoading(false);
    }
  }

  function switchUser(name) {
    setUsername(name);
    if (asked && !loading) ask(asked, name);
  }

  const today = info?.datasets.find((d) => d.name === dataset)?.today;

  return (
    <div className="space-y-5">
      <div className="max-w-3xl">
        <h1 className="text-2xl font-semibold">Ask the clinical data</h1>
        <p className="mt-1 text-muted-foreground">
          Same question, different role, different answer. Permissions are checked in code after the model has written its SQL.
        </p>
      </div>

      {info?.demo_mode && <RoleSwitcher users={info.users} dataset={dataset} selected={username} onSelect={switchUser} />}
      {info && !info.demo_mode && (
        <label className="block max-w-md text-sm">
          <span className="text-muted-foreground">API key (it decides your role)</span>
          <Input type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)} autoComplete="off" />
        </label>
      )}

      <Card className="p-4">
        <form
          onSubmit={(event) => {
            event.preventDefault(); // do not reload the page
            ask(question);
          }}
        >
          <label htmlFor="question" className="sr-only">
            Question
          </label>
          <Textarea
            id="question"
            rows={2}
            className="text-lg"
            value={question}
            placeholder="For example: how many of my patients have type 2 diabetes?"
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                ask(question);
              }
            }}
          />
          <div className="mt-3 flex flex-wrap items-end gap-3">
            <Select label="Dataset" value={dataset} onChange={(e) => setDataset(e.target.value)}>
              {(info?.datasets || [{ name: "synthea", title: "Synthea", tables: 19 }]).map((d) => (
                <option key={d.name} value={d.name}>
                  {d.title}, {d.tables} tables
                </option>
              ))}
            </Select>
            <Select label="Language model" value={model} onChange={(e) => setModel(e.target.value)}>
              {(info?.models || [{ id: "gemini", label: "Gemini (cloud)" }]).map((m) => (
                <option key={m.id} value={m.id} disabled={Boolean(m.problem)}>
                  {m.label}
                  {m.problem ? " (not available)" : ""}
                </option>
              ))}
            </Select>
            <Button type="submit" variant="primary" disabled={loading || !question.trim()} className="sm:ml-auto">
              {loading ? <Loader2 className="animate-spin" /> : <ArrowRight />}
              {loading ? "Working" : "Ask"}
            </Button>
          </div>
        </form>
        <div className="mt-4 flex flex-wrap gap-2">
          {EXAMPLES[dataset].map((example) => (
            <button
              key={example}
              type="button"
              className="rounded-md bg-muted px-3 py-1.5 text-left text-sm text-muted-foreground hover:text-foreground"
              onClick={() => {
                setQuestion(example);
                ask(example);
              }}
            >
              {example}
            </button>
          ))}
        </div>
        {today && <p className="mt-3 text-xs text-muted-foreground">The data is a fixed snapshot; for it, “today” is {today}.</p>}
      </Card>

      {problem && (
        <Message tone="bad" title="That did not work">
          {problem}
        </Message>
      )}
      {loading && <Message>Retrieving tables, writing SQL and checking permissions. A local model can take a minute.</Message>}

      {result && (
        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
          <div className="min-w-0 space-y-5">
            <AnswerCard result={result} />
            {result.sql && (
              <Card>
                <CardHeader title="SQL written by the model" note={result.reasoning} />
                <SqlBlock sql={result.sql} />
                {result.executed_sql && result.executed_sql !== result.sql && (
                  <details className="border-t">
                    <summary className="px-4 py-3 text-sm font-medium">SQL that really ran, with the rules of this role added</summary>
                    <SqlBlock sql={result.executed_sql} />
                  </details>
                )}
              </Card>
            )}
          </div>
          <div className="min-w-0 space-y-5">
            <Card>
              <CardHeader title="Pipeline" note={`${result.usage?.total_tokens ?? 0} tokens, ${result.repairs} repairs`} />
              <PipelineTrace result={result} />
            </Card>
            <Card>
              <CardHeader title="Tables found" note={`Embeddings: ${result.embedding.replace("hf:", "")}`} />
              <RetrievedTables result={result} />
            </Card>
            <p className="px-1 text-xs text-muted-foreground">
              Audit record {result.audit_id ?? "not written"} · {result.model}
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
