import { useState } from "react";
import { EyeOff, Lock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { formatValue } from "@/lib/utils";
import "./data-table.css";
import "./ResultsTable.css";

const PAGE = 15;

// One value. The backend writes "[MASKED]" for hidden identifiers and "suppressed (n < 10)" for groups that are too small.
function Cell({ value }) {
  if (value === "[MASKED]") {
    return (
      <span className="hidden-value hidden-value-masked">
        <Lock aria-hidden="true" /> masked
      </span>
    );
  }
  if (typeof value === "string" && value.startsWith("suppressed (n <")) {
    return (
      <span className="hidden-value hidden-value-suppressed">
        <EyeOff aria-hidden="true" /> {value}
      </span>
    );
  }
  return formatValue(value);
}

export function ResultsTable({ columns, rows }) {
  const [page, setPage] = useState(0);
  const [sort, setSort] = useState(null); // {column, down}
  if (!rows.length) return <p className="no-rows">The query ran, but no rows matched.</p>;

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
      <div className="table-scroll">
        <table className="data-table results-table">
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c}>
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
              <tr key={i}>
                {columns.map((c) => (
                  <td key={c} className={typeof row[c] === "number" ? "number-cell" : undefined}>
                    <Cell value={row[c]} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <div className="table-pages">
          <span>
            Page {page + 1} of {pages}
          </span>
          <span className="table-pages-buttons">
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
