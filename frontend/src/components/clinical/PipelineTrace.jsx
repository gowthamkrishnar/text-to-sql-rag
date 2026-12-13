import { Check, Minus, X } from "lucide-react";
import { cn, formatMs } from "@/lib/utils";

// The LangGraph steps in order. `name` is what the backend calls the step.
const STEPS = [
  { name: "authorize", label: "Authorize", what: "Look up the role of the signed-in user" },
  { name: "retrieve_schema", label: "Retrieve", what: "Find the tables and solved examples this role may use" },
  { name: "generate_sql", label: "Generate", what: "The language model writes SQL, or says the data cannot answer" },
  { name: "validate_sql", label: "Validate", what: "Parse the SQL and check every table, column and group size rule" },
  { name: "execute_sql", label: "Execute", what: "Add row filters, run read-only, hide small groups" },
  { name: "mask_output", label: "Mask", what: "Replace protected values" },
  { name: "answer", label: "Answer", what: "Write the summary" },
];

// passed, stopped or skipped?
function statusOf(step, result) {
  const visited = result.trace || [];
  if (!visited.includes(step.name)) return "skipped";
  const stopped = result.decision !== "allowed";
  const lastStep = visited.filter((s) => s !== "audit").at(-1);
  return stopped && lastStep === step.name ? "stopped" : "passed";
}

const LOOK = {
  passed: { icon: Check, dot: "bg-good-soft text-good", word: "passed" },
  stopped: { icon: X, dot: "bg-bad-soft text-bad", word: "stopped here" },
  skipped: { icon: Minus, dot: "bg-muted text-muted-foreground", word: "not reached" },
};

export function PipelineTrace({ result }) {
  const longest = Math.max(1, ...Object.values(result.step_ms || {}));
  return (
    <ol className="px-4 py-4">
      {STEPS.map((step, i) => {
        const status = statusOf(step, result);
        const { icon: Icon, dot, word } = LOOK[status];
        const ms = result.step_ms?.[step.name];
        return (
          <li key={step.name} className="relative flex gap-3 pb-4 last:pb-0" title={step.what}>
            {i < STEPS.length - 1 && <span className="absolute top-7 bottom-1 left-3 w-px bg-border" aria-hidden="true" />}
            <span className={cn("grid size-6 shrink-0 place-items-center rounded-full", dot)}>
              <Icon className="size-3.5" aria-hidden="true" />
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex items-baseline justify-between gap-2">
                <span className={cn("font-medium", status === "skipped" && "text-muted-foreground")}>{step.label}</span>
                <span className="text-sm tabular-nums text-muted-foreground">{status === "skipped" ? word : formatMs(ms)}</span>
              </div>
              {status === "stopped" && <p className="text-sm text-bad">{word}</p>}
              {status !== "skipped" && ms !== undefined && (
                <div className="mt-1 h-1 rounded bg-muted">
                  <div className="h-1 rounded bg-primary" style={{ width: `${Math.max(1, (100 * ms) / longest)}%` }} />
                </div>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
