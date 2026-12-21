import { useState } from "react";
import { Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { exportRows } from "@/lib/api";
import "./ExportButtons.css";

// Exports exactly what is on the screen: masked and suppressed values stay masked and suppressed.
export function ExportButtons({ columns, rows, sql }) {
  const [error, setError] = useState(null);

  async function save(format) {
    setError(null);
    try {
      await exportRows(columns, rows, sql, format);
    } catch (problem) {
      setError(problem.message);
    }
  }

  return (
    <div className="export-buttons">
      <Download className="export-icon" aria-hidden="true" />
      {["csv", "excel", "pdf"].map((format) => (
        <Button key={format} size="sm" variant="ghost" onClick={() => save(format)}>
          {format === "excel" ? "Excel" : format.toUpperCase()}
        </Button>
      ))}
      {error && <span className="export-error">{error}</span>}
    </div>
  );
}
