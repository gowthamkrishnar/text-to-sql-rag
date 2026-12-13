import { useState } from "react";
import { EyeOff, Lock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn, formatValue } from "@/lib/utils";

const PAGE = 15;

// One value. The backend writes "[MASKED]" for hidden identifiers and "suppressed (n < 10)" for groups that are too small.
function Cell({ value }) {
  if (value === "[MASKED]") {
    return (
      <span className="inline-flex items-center gap-1 rounded bg-foreground/85 px-2 text-xs leading-5 text-background">
        <Lock className="size-3" aria-hidden="true" /> masked
      </span>
    );
  }
  if (typeof value === "string" && value.startsWith("suppressed (n <")) {
    return (
      <span className="inline-flex items-center gap-1 rounded bg-warn-soft px-2 text-xs leading-5 text-warn">
        <EyeOff className="size-3" aria-hidden="true" /> {value}
      </span>
    );
  }
  return formatValue(value);
}

export function ResultsTable({ columns, rows }) {
  const [page, setPage] = useState(0);
  const [sort, setSort] = useState(null); // {column, down}
  if (!rows.length) return <p className="px-4 py-6 text-muted-foreground">The query ran, but no rows matched.</p>;

  const sorted = [...rows];
  if (sort) {
    sorted.sort((a, b) => {
      const [x, y] = [a[sort.column], b[sort.column]];
      const order = typeof x === "number" && typeof y === "number" ? x - y : String(x ?? "").localeCompare(String(y ?? ""));
      return sort.down ? -order : order;
    });
  }
  const pages = Math.ceil(rows.length / PAGE);
  const visible = sorted.slice(page * PAGE, (page + 1) * PAGE);

  return (
    <div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b bg-muted/60 text-left">
              {columns.map((c) => (
                <th key={c} className="px-4 py-2 font-medium whitespace-nowrap">
                  <button
                    type="button"
                    onClick={() => setSort({ column: c, down: sort?.column === c && !sort.down })}
                    title="Sort by this column"
                  >
                    {c} {sort?.column === c ? (sort.down ? "↓" : "↑") : ""}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visible.map((row, i) => (
              <tr key={i} className="border-b last:border-0">
                {columns.map((c) => (
                  <td key={c} className={cn("px-4 py-2 max-w-md", typeof row[c] === "number" && "tabular-nums")}>
                    <Cell value={row[c]} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <div className="flex items-center justify-between gap-2 border-t px-4 py-2 text-sm text-muted-foreground">
          <span>
            Page {page + 1} of {pages}
          </span>
          <span className="flex gap-2">
            <Button size="sm" disabled={page === 0} onClick={() => setPage(page - 1)}>
              Previous
            </Button>
            <Button size="sm" disabled={page + 1 === pages} onClick={() => setPage(page + 1)}>
              Next
            </Button>
          </span>
        </div>
      )}
    </div>
  );
}
