// Every call to the FastAPI backend lives in this file. `fetch` is built into the browser.

const SERVER = import.meta.env.VITE_API_URL || "http://localhost:8000";

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(SERVER + path, {
      ...options,
      headers: { "Content-Type": "application/json", ...options.headers },
    });
  } catch {
    throw new Error(`The backend does not answer at ${SERVER}. Start it with: docker compose up`);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail || "");
    throw new Error(detail || `The backend returned error ${response.status}.`);
  }
  return response;
}

const get = async (path) => (await request(path)).json();
const post = async (path, body, headers) =>
  (await request(path, { method: "POST", body: JSON.stringify(body || {}), headers })).json();

// ---- clinical mode -------------------------------------------------------------------------------------
export const getClinicalInfo = () => get("/clinical/info");
export const getClinicalSchema = (dataset) => get(`/clinical/schema/${dataset}`);
export const getResultList = () => get("/clinical/results");
export const getResult = (name) => get(`/clinical/results/${name}`);
export const resultUrl = (name) => `${SERVER}/clinical/results/${name}`;

// The backend decides the role. In demo mode we only tell it WHICH demo user is asking; without demo mode it wants an API key.
export function askClinical({ question, dataset, model, username, apiKey }) {
  const headers = apiKey ? { "X-API-Key": apiKey } : { "X-Demo-User": username || "" };
  return post("/clinical/ask", { question, dataset, model }, headers);
}

// ---- university / shop demo (the original application) -----------------------------------------------------
export const getHealth = () => get("/api/health");
export const getSchema = () => get("/api/schema");
export const getHistory = () => get("/api/history");
export const getBenchmarks = () => get("/api/benchmarks");
export const getBenchmarkStatus = () => get("/api/benchmarks/status");
export const runBenchmark = (rag) => post("/api/benchmarks/run", { rag });
export const getRagStatus = () => get("/api/rag/status");
export const getRagAblation = () => get("/api/rag/ablation");
export const getHistoryEval = () => get("/api/rag/history-eval");
export const runHistoryEval = () => post("/api/rag/history-eval/run", { limit: 200, workers: 4 });
export const sendFeedback = (feedback) => post("/api/feedback", feedback);
export const executeSql = (sql, confirm = false) =>
  post("/api/execute-query", { sql_query: sql, confirm_expensive: confirm });

// useRetrieval = false asks for the fixed prompt the project used before RAG, to compare the two
export function askClassic(prompt, useRetrieval) {
  const off = { use_example_rag: false, use_schema_rag: false, static_examples: true };
  return post("/api/query", { prompt, ...(useRetrieval ? {} : off) });
}

export async function exportRows(columns, rows, sql, format) {
  const response = await request("/api/export", {
    method: "POST",
    body: JSON.stringify({ columns, rows, sql_query: sql, format }),
  });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(await response.blob());
  link.download = `query_results.${format === "excel" ? "xlsx" : format}`;
  link.click();
  URL.revokeObjectURL(link.href);
}
