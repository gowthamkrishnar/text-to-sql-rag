import { useEffect, useState } from "react";
import { Card, CardHeader } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/field";
import { Message } from "@/components/ui/message";
import { getClinicalSchema, getSchema } from "@/lib/api";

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
    <div className="space-y-5">
      <div className="max-w-3xl">
        <h1 className="text-2xl font-semibold">Tables</h1>
        <p className="mt-1 text-muted-foreground">The structure and descriptions that retrieval searches. No patient data is shown here.</p>
      </div>
      <div className="flex flex-wrap items-end gap-3">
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
        <Input className="max-w-sm" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search tables or columns" aria-label="Search tables or columns" />
        {tables && <p className="py-2 text-sm text-muted-foreground">{shown.length} of {Object.keys(tables).length} tables</p>}
      </div>
      {problem && <Message tone="bad">{problem}</Message>}
      <div className="grid items-start gap-4 md:grid-cols-2">
        {shown.map(([name, info]) => (
          <Card key={name}>
            <CardHeader title={<span className="font-mono">{name}</span>} note={info.description?.split(" Common ")[0]} />
            <ul className="max-h-64 overflow-y-auto px-4 py-2 font-mono text-sm">
              {info.detailed_columns.map((column) => {
                const [col, ...type] = column.split(" ");
                const link = info.foreign_keys_struct?.find((fk) => fk.columns.includes(col));
                return (
                  <li key={col} className="flex flex-wrap justify-between gap-x-3 py-0.5">
                    <span>{col}</span>
                    <span className="text-muted-foreground">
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
