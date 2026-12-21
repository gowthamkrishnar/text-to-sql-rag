import { Check, Minus, X } from "lucide-react";
import { formatMs } from "@/lib/utils";
import "./PipelineTrace.css";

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
  passed: { icon: Check, word: "passed" },
  stopped: { icon: X, word: "stopped here" },
  skipped: { icon: Minus, word: "not reached" },
};

export function PipelineTrace({ result }) {
  const longest = Math.max(1, ...Object.values(result.step_ms || {}));
  return (
    <ol className="pipeline">
      {STEPS.map((step, i) => {
        const status = statusOf(step, result);
        const { icon: Icon, word } = LOOK[status];
        const ms = result.step_ms?.[step.name];
        return (
          <li key={step.name} className={`pipeline-step ${status}`} title={step.what}>
            {i < STEPS.length - 1 && <span className="pipeline-line" aria-hidden="true" />}
            <span className="pipeline-dot">
              <Icon aria-hidden="true" />
            </span>
            <div className="pipeline-body">
              <div className="pipeline-heading">
                <span className="pipeline-name">{step.label}</span>
                <span className="pipeline-time">{status === "skipped" ? word : formatMs(ms)}</span>
              </div>
              {status === "stopped" && <p className="pipeline-stopped-text">{word}</p>}
              {status !== "skipped" && ms !== undefined && (
                <div className="meter">
                  <div className="meter-fill" style={{ width: `${Math.max(1, (100 * ms) / longest)}%` }} />
                </div>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
