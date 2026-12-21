import { EyeOff, Lock } from "lucide-react";
import { ExportButtons } from "@/components/shared/ExportButtons";
import { ResultChart } from "@/components/shared/ResultChart";
import { ResultsTable } from "@/components/shared/ResultsTable";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { Message } from "@/components/ui/message";
import "./AnswerCard.css";

export function AnswerCard({ result }) {
  if (result.decision === "refused") {
    const unanswerable = result.refusal_kind === "unanswerable";
    return (
      <Message tone={unanswerable ? "warn" : "bad"} title={unanswerable ? "Not in this data" : `Blocked for the role ${result.role}`}>
        {result.refusal_reason}
      </Message>
    );
  }
  if (result.decision === "error") {
    return (
      <Message tone="bad" title="No answer">
        {result.error}
      </Message>
    );
  }
  return (
    <Card>
      <CardHeader title="Result" note={result.answer}>
        <ExportButtons columns={result.columns} rows={result.rows} sql={result.sql} />
      </CardHeader>
      {(result.suppressed || result.masked_columns.length > 0) && (
        <div className="answer-badges">
          {result.masked_columns.length > 0 && (
            <Badge>
              <Lock /> masked for this role: {result.masked_columns.join(", ")}
            </Badge>
          )}
          {result.suppressed && (
            <Badge tone="warn">
              <EyeOff /> groups under {result.min_group_size} patients are not shown
            </Badge>
          )}
        </div>
      )}
      {/* key: start at page 1 again when a new answer arrives */}
      <ResultsTable key={result.executed_sql} columns={result.columns} rows={result.rows} />
      <ResultChart columns={result.columns} rows={result.rows} />
    </Card>
  );
}
