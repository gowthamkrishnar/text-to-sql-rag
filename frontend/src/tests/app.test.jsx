// @vitest-environment jsdom
// Runs the real components against answers recorded from the real backend (src/tests/recorded.json, synthetic patients).
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "@/App.jsx";
import { layoutSql } from "@/components/shared/SqlBlock";
import recorded from "./recorded.json";

const HBA1C = "What is the average HbA1c of patients with type 2 diabetes in the last 6 months?";
const CITIES = "How many patients have hypertension in each city?";
const SSN = "Show the names, SSN and birth date of patients who take metformin";
let sent; // every request body and header the page sends to /clinical/ask

beforeEach(() => {
  sent = [];
  // Charts measure their size, which the simulated browser cannot do
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
  window.location.hash = "#clinical";
  vi.stubGlobal("fetch", async (url, options = {}) => {
    const path = url.replace(/^https?:\/\/[^/]+/, "");
    let key = `${options.method || "GET"} ${path}`;
    if (path === "/clinical/ask") {
      const body = JSON.parse(options.body);
      sent.push({ ...body, user: options.headers["X-Demo-User"] });
      key += ` ${options.headers["X-Demo-User"]} ${body.question}`;
    }
    const data = recorded[key];
    return { ok: Boolean(data), status: data ? 200 : 404, json: async () => data || { detail: `not recorded: ${key}` } };
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function open() {
  render(<App />);
  await screen.findByRole("radio", { name: /Clinician/ });
}
const pick = (role) => fireEvent.click(screen.getByRole("radio", { name: role }));
const clickExample = (text) => fireEvent.click(screen.getByRole("button", { name: text }));

describe("clinical page", () => {
  it("starts as the clinician and shows answer, SQL, pipeline and tables", async () => {
    await open();
    expect(screen.getByRole("radio", { name: /Clinician/ }).getAttribute("aria-checked")).toBe("true");
    clickExample(HBA1C);
    await screen.findByText("SQL written by the model");
    expect(sent[0]).toMatchObject({ question: HBA1C, dataset: "synthea", model: "gemini", user: "dr_reilly" });
    for (const step of ["Authorize", "Retrieve", "Generate", "Validate", "Execute", "Mask"]) screen.getByText(step);
    screen.getByText("Tables found");
    // the rule added for this role is visible in the SQL that really ran
    expect(document.querySelector("details").textContent).toContain("care_team");
  });

  it("asks the same question again when the role is switched", async () => {
    await open();
    clickExample(HBA1C);
    await screen.findByText("SQL written by the model");
    pick(/Care coordinator/);
    await screen.findByText(/Blocked for the role care_coordinator/);
    expect(sent.map((s) => s.user)).toEqual(["dr_reilly", "carla"]);
    screen.getByText("stopped here"); // the validate step
  });

  it("marks masked cells and suppressed groups", async () => {
    await open();
    clickExample(SSN);
    await waitFor(() => expect(screen.getAllByText("masked").length).toBeGreaterThan(1));
    screen.getByText(/masked for this role: ssn/);
    pick(/Researcher/);
    await screen.findByText("Not in this data");
    clickExample(CITIES);
    await waitFor(() => expect(screen.getAllByText("suppressed (n < 10)").length).toBeGreaterThan(0));
  });

  it("shows the server's message when a request fails", async () => {
    await open();
    fireEvent.change(screen.getByLabelText("Question"), { target: { value: "something new" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask" }));
    await screen.findByText(/not recorded/);
  });

  it("says openly when the table search was not available", async () => {
    const key = `POST /clinical/ask dr_reilly ${HBA1C}`;
    const original = recorded[key];
    recorded[key] = { ...original, retrieval_fallback: true, table_scores: [] };
    await open();
    clickExample(HBA1C);
    await screen.findByText(/table search was not available/);
    expect(screen.queryByText(/similar solved question/)).toBeNull();
    recorded[key] = original;
  });

  it("offers local models only when they are available", async () => {
    await open();
    expect(screen.getByRole("option", { name: /Llama.*not available/ }).disabled).toBe(true);
  });
});

describe("other pages", () => {
  it("evaluation page says so when there are no results", async () => {
    recorded["GET /clinical/results"] = { status: "no_results", files: [] };
    window.location.hash = "#evaluation";
    render(<App />);
    await screen.findByText("No results yet");
  });

  it("lists tables", async () => {
    window.location.hash = "#schema";
    render(<App />);
    await screen.findByText("care_team");
    fireEvent.change(screen.getByLabelText("Search tables or columns"), { target: { value: "birthdate" } });
    expect(screen.queryByText("care_team")).toBeNull();
  });
});

describe("layoutSql", () => {
  it("breaks lines at keywords but not inside quoted text", () => {
    expect(layoutSql("SELECT a FROM t WHERE b = 'x from y'")).toBe("SELECT a\nFROM t\nWHERE b = 'x from y'");
  });
});
