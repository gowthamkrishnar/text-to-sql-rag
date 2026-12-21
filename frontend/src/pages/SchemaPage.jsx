import { useEffect, useState } from "react";
import { Card, CardHeader } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/field";
import { Message } from "@/components/ui/message";
import { getClinicalSchema, getSchema } from "@/lib/api";
import "./SchemaPage.css";

export default function SchemaPage() {
  const [source, setSource] = useState("synthea");
  const [tables, setTables] = useState(null);
  const [search, setSearch] = useState("");
  const [problem, setProblem] = useState(null);

  // Runs again whenever `source` changes
  useEffect(() => {
    const load = source === "public" ? getSchema() : getClinicalSchema(source);
    load.then((data) => setTables(data.tables)).catch((error) => setProblem(error.message));
  }, [source]);

  const words = search.toLowerCase();
  const shown = Object.entries(tables || {}).filter(
    ([name, info]) => name.includes(words) || info.columns.some((c) => c.toLowerCase().includes(words)),
  );

  return (
    <div className="stack">
      <div className="page-header">
        <h1 className="page-title">Tables</h1>
        <p className="page-intro">The structure and descriptions that retrieval searches. No patient data is shown here.</p>
      </div>
      <div className="schema-filters">
        <Select
          label="Database"
          value={source}
          onChange={(e) => {
            setTables(null);
            setProblem(null);
            setSource(e.target.value);
          }}
        >
          <option value="synthea">Synthea (clinical)</option>
          <option value="ehrsql">EHRSQL / MIMIC-IV demo (clinical)</option>
          <option value="public">University and shop demo</option>
        </Select>
        <Input className="schema-search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search tables or columns" aria-label="Search tables or columns" />
        {tables && <p className="schema-count small-text muted-text">{shown.length} of {Object.keys(tables).length} tables</p>}
      </div>
      {problem && <Message tone="bad">{problem}</Message>}
      <div className="schema-tables">
        {shown.map(([name, info]) => (
          <Card key={name}>
            <CardHeader title={<span className="code-text">{name}</span>} note={info.description?.split(" Common ")[0]} />
            <ul className="column-list">
              {info.detailed_columns.map((column) => {
                const [col, ...type] = column.split(" ");
                const link = info.foreign_keys_struct?.find((fk) => fk.columns.includes(col));
                return (
                  <li key={col}>
                    <span>{col}</span>
                    <span className="muted-text">
                      {info.primary_keys?.includes(col) && "key "}
                      {link ? `→ ${link.ref_table}` : type.join(" ").toLowerCase()}
                    </span>
                  </li>
                );
              })}
            </ul>
          </Card>
        ))}
      </div>
    </div>
  );
}
