import "./RetrievedTables.css";

// Which tables the prompt contains and why. With a reranker, its order is shown next to the vector-search order.
export function RetrievedTables({ result }) {
  const reranked = result.rerank_scores || [];
  const scores = reranked.length ? reranked : result.table_scores || [];
  const vectorRank = (table) => (result.table_scores || []).findIndex((t) => t.table === table) + 1;
  const sent = result.tables_retrieved || [];
  const scored = scores.filter((s) => sent.includes(s.table));
  const added = sent.filter((t) => !scored.some((s) => s.table === t));
  if (!sent.length) return <p className="found-tables small-text muted-text">The question was stopped before retrieval.</p>;

  // No search happened, so there are no scores to show. Say so instead of inventing a reason for the tables.
  if (result.retrieval_fallback)
    return (
      <div className="found-tables found-tables-message small-text">
        <p>The table search was not available, often because the daily embedding limit is used up.</p>
        <p className="muted-text">
          All {sent.length} tables this role may use were sent instead: <span className="code-text">{sent.join(", ")}</span>
        </p>
      </div>
    );

  return (
    <div className="found-tables">
      <ol>
        {scored.map((s, i) => (
          <li key={s.table} className="found-table">
            <div className="found-table-heading">
              <span className="found-table-name">{s.table}</span>
              <span className="found-table-score">
                {reranked.length > 0 && `was #${vectorRank(s.table)}, now #${i + 1} · `}
                {s.score.toFixed(2)}
              </span>
            </div>
            {!reranked.length && (
              <div className="meter">
                <div className="meter-fill" style={{ width: `${Math.max(0, Math.min(100, s.score * 100))}%` }} />
              </div>
            )}
          </li>
        ))}
      </ol>
      {added.length > 0 && (
        <p className="small-text muted-text">
          Also sent, because a similar solved question or a foreign key needs them: <span className="code-text">{added.join(", ")}</span>
        </p>
      )}
      <p className="tiny-text muted-text">
        {reranked.length ? "Reranker score (higher is better)." : "Similarity of question and table description, 0 to 1."}
      </p>
    </div>
  );
}
