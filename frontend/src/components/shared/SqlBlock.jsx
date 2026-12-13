import { useState } from "react";
import { Check, Copy } from "lucide-react";
import { Button } from "@/components/ui/button";

const KEYWORDS =
  /^(select|from|where|and|or|not|in|is|null|join|left|right|inner|outer|on|group|by|order|having|limit|as|with|case|when|then|else|end|distinct|union|all|exists|between|like|ilike|asc|desc|over|partition|filter|cast|interval|extract)$/i;
const FUNCTIONS = /^(count|sum|avg|min|max|coalesce|row_number|dense_rank|date_trunc|strftime|round|datetime|date)$/i;

// Cut the SQL into strings, words, numbers and everything else, and give each kind its own colour.
export function Highlighted({ sql }) {
  const parts = sql.match(/'(?:[^']|'')*'|[A-Za-z_]\w*|\d+(?:\.\d+)?|\s+|[^\sA-Za-z_\d']+|'/g) || [];
  return parts.map((part, i) => {
    let color = "";
    if (part.startsWith("'")) color = "text-good";
    else if (KEYWORDS.test(part)) color = "text-primary font-semibold";
    else if (FUNCTIONS.test(part)) color = "text-warn";
    else if (/^\d/.test(part)) color = "text-warn";
    return (
      <span key={i} className={color}>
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
    <div className="relative">
      <pre className="overflow-x-auto px-4 py-3 pr-14 font-mono text-sm leading-6 whitespace-pre-wrap break-words">
        <Highlighted sql={layoutSql(sql)} />
      </pre>
      <Button variant="ghost" size="icon" className="absolute right-2 top-2" onClick={copy} aria-label="Copy SQL">
        {copied ? <Check /> : <Copy />}
      </Button>
    </div>
  );
}
