import { useEffect, useState } from "react";
import { SqlBlock } from "@/components/shared/SqlBlock";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Message } from "@/components/ui/message";
import { getHistory } from "@/lib/api";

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
    <div className="max-w-4xl space-y-5">
      <div>
        <h1 className="text-2xl font-semibold">History of the university demo</h1>
        <p className="mt-1 text-muted-foreground">
          Clinical questions are not listed here. They go to the audit log, which only the admin role can read (GET /audit).
        </p>
      </div>
      {problem && <Message tone="bad">{problem}</Message>}
      {items?.length === 0 && <Message title="Nothing yet">Questions asked in the university demo appear here.</Message>}
      {items?.map((item) => (
        <Card key={item.id}>
          <div className="flex flex-wrap items-center justify-between gap-2 px-4 pt-3">
            <p className="font-medium">{item.prompt}</p>
            <Badge tone={TONES[item.status]}>{item.status}</Badge>
          </div>
          {item.sql_query && <SqlBlock sql={item.sql_query} />}
          <p className="px-4 pb-3 text-sm text-muted-foreground">
            {item.row_count} rows, {item.execution_time_ms} ms, {new Date(item.timestamp).toLocaleString()}
          </p>
        </Card>
      ))}
    </div>
  );
}
