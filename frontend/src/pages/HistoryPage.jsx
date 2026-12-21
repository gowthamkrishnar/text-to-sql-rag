import { useEffect, useState } from "react";
import { SqlBlock } from "@/components/shared/SqlBlock";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Message } from "@/components/ui/message";
import { getHistory } from "@/lib/api";
import "./HistoryPage.css";

const TONES = { success: "good", error: "bad", blocked: "bad", held: "warn" };

export default function HistoryPage() {
  const [items, setItems] = useState(null);
  const [problem, setProblem] = useState(null);

  useEffect(() => {
    getHistory()
      .then((data) => setItems(data.history))
      .catch((error) => setProblem(error.message));
  }, []);

  return (
    <div className="history-page stack">
      <div>
        <h1 className="page-title">History of the university demo</h1>
        <p className="page-intro">
          Clinical questions are not listed here. They go to the audit log, which only the admin role can read (GET /audit).
        </p>
      </div>
      {problem && <Message tone="bad">{problem}</Message>}
      {items?.length === 0 && <Message title="Nothing yet">Questions asked in the university demo appear here.</Message>}
      {items?.map((item) => (
        <Card key={item.id}>
          <div className="history-heading">
            <p className="history-question">{item.prompt}</p>
            <Badge tone={TONES[item.status]}>{item.status}</Badge>
          </div>
          {item.sql_query && <SqlBlock sql={item.sql_query} />}
          <p className="history-details small-text muted-text">
            {item.row_count} rows, {item.execution_time_ms} ms, {new Date(item.timestamp).toLocaleString()}
          </p>
        </Card>
      ))}
    </div>
  );
}
