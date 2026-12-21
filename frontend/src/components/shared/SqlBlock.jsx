import { useState } from "react";
import { Check, Copy } from "lucide-react";
import { Button } from "@/components/ui/button";
import "./SqlBlock.css";

const KEYWORDS =
  /^(select|from|where|and|or|not|in|is|null|join|left|right|inner|outer|on|group|by|order|having|limit|as|with|case|when|then|else|end|distinct|union|all|exists|between|like|ilike|asc|desc|over|partition|filter|cast|interval|extract)$/i;
const FUNCTIONS = /^(count|sum|avg|min|max|coalesce|row_number|dense_rank|date_trunc|strftime|round|datetime|date)$/i;

// Cut the SQL into strings, words, numbers and everything else, and give each kind its own class (the colours are in SqlBlock.css).
export function Highlighted({ sql }) {
  const parts = sql.match(/'(?:[^']|'')*'|[A-Za-z_]\w*|\d+(?:\.\d+)?|\s+|[^\sA-Za-z_\d']+|'/g) || [];
  return parts.map((part, i) => {
    let kind;
    if (part.startsWith("'")) kind = "sql-string";
    else if (KEYWORDS.test(part)) kind = "sql-keyword";
    else if (FUNCTIONS.test(part)) kind = "sql-function";
    else if (/^\d/.test(part)) kind = "sql-number";
    return (
      <span key={i} className={kind}>
        {part}
      </span>
    );
  });
}

// Start a new line before the main SQL words, so long queries are readable. Text inside quotes is left alone.
export function layoutSql(sql) {
  return sql
    .split(/('(?:[^']|'')*')/)
    .map((part, i) =>
      i % 2 ? part : part.replace(/\s+(FROM|WHERE|GROUP BY|ORDER BY|HAVING|LIMIT|LEFT JOIN|INNER JOIN|JOIN)\b/gi, "\n$1"),
    )
    .join("");
}

export function SqlBlock({ sql }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    await navigator.clipboard.writeText(sql);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  return (
    <div className="sql-block">
      <pre className="sql-code">
        <Highlighted sql={layoutSql(sql)} />
      </pre>
      <Button variant="ghost" size="icon" className="sql-copy-button" onClick={copy} aria-label="Copy SQL">
        {copied ? <Check /> : <Copy />}
      </Button>
    </div>
  );
}
