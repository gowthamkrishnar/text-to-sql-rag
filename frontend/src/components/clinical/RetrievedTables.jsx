// Which tables the prompt contains and why. With a reranker, its order is shown next to the vector-search order.
export function RetrievedTables({ result }) {
  const reranked = result.rerank_scores || [];
  const scores = reranked.length ? reranked : result.table_scores || [];
  const vectorRank = (table) => (result.table_scores || []).findIndex((t) => t.table === table) + 1;
  const sent = result.tables_retrieved || [];
  const scored = scores.filter((s) => sent.includes(s.table));
  const added = sent.filter((t) => !scored.some((s) => s.table === t));
  if (!sent.length) return <p className="px-4 py-4 text-sm text-muted-foreground">The question was stopped before retrieval.</p>;

  // No search happened, so there are no scores to show. Say so instead of inventing a reason for the tables.
  if (result.retrieval_fallback)
    return (
      <div className="space-y-2 px-4 py-4 text-sm">
        <p>The table search was not available, often because the daily embedding limit is used up.</p>
        <p className="text-muted-foreground">
          All {sent.length} tables this role may use were sent instead: <span className="font-mono">{sent.join(", ")}</span>
        </p>
      </div>
    );

  return (
    <div className="space-y-3 px-4 py-4">
      <ol className="space-y-2">
        {scored.map((s, i) => (
          <li key={s.table} className="text-sm">
            <div className="flex items-baseline justify-between gap-2">
              <span className="truncate font-mono">{s.table}</span>
              <span className="whitespace-nowrap tabular-nums text-muted-foreground">
                {reranked.length > 0 && `was #${vectorRank(s.table)}, now #${i + 1} · `}
                {s.score.toFixed(2)}
              </span>
            </div>
            {!reranked.length && (
              <div className="mt-1 h-1 rounded bg-muted">
                <div className="h-1 rounded bg-primary" style={{ width: `${Math.max(0, Math.min(100, s.score * 100))}%` }} />
              </div>
            )}
          </li>
        ))}
      </ol>
      {added.length > 0 && (
        <p className="text-sm text-muted-foreground">
          Also sent, because a similar solved question or a foreign key needs them: <span className="font-mono">{added.join(", ")}</span>
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        {reranked.length ? "Reranker score (higher is better)." : "Similarity of question and table description, 0 to 1."}
      </p>
    </div>
  );
}
