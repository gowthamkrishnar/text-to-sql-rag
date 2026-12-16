// Takes the README pictures of the running dashboard (http://localhost:3000, demo mode) and saves them in docs/images/.
//   node scripts/take_screenshots.mjs
// Uses Google Chrome in the background with an empty temporary profile, never your own browser. Asks Gemini 3 questions.
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const CHROME = process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const OUT = new URL("../docs/images/", import.meta.url).pathname.replaceAll("%20", " ");
const PORT = 9333;
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

mkdirSync(OUT, { recursive: true });
const profile = mkdtempSync(join(tmpdir(), "shots-"));
const chrome = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
  "--no-first-run", "--hide-scrollbars", "about:blank"], { stdio: "ignore" });

let socket;
let lastId = 0;
const waiting = new Map();

// Sends one command of the Chrome DevTools protocol and waits for its answer
function send(method, params = {}) {
  const id = ++lastId;
  socket.send(JSON.stringify({ id, method, params }));
  return new Promise((done, fail) => waiting.set(id, { done, fail }));
}

async function run(code) {
  const { result, exceptionDetails } = await send("Runtime.evaluate", { expression: code, awaitPromise: true, returnByValue: true });
  if (exceptionDetails) throw new Error(exceptionDetails.exception?.description || exceptionDetails.text);
  return result.value;
}

async function waitFor(code, what, seconds = 90) {
  for (let i = 0; i < seconds * 4; i++) {
    if (await run(code)) return;
    await sleep(250);
  }
  throw new Error(`waited too long for ${what}`);
}

const click = (text) => run(`(() => {
  const button = [...document.querySelectorAll("button")].find((b) => b.textContent.includes(${JSON.stringify(text)}));
  if (!button) throw new Error("no button: " + ${JSON.stringify(text)});
  button.click();
})()`);

const answered = `document.body.innerText.includes("Audit record") && !document.body.innerText.includes("Working")`;

async function shot(name, maxHeight = 1500) {
  await sleep(700);
  const height = Math.min(maxHeight, await run("document.documentElement.scrollHeight"));
  const { data } = await send("Page.captureScreenshot", { captureBeyondViewport: true, clip: { x: 0, y: 0, width: 1280, height, scale: 1 } });
  writeFileSync(join(OUT, name), Buffer.from(data, "base64"));
  console.log("saved docs/images/" + name);
}

try {
  let page;
  for (let i = 0; i < 40 && !page; i++) {
    await sleep(250);
    page = await fetch(`http://127.0.0.1:${PORT}/json`).then((r) => r.json()).then((all) => all.find((t) => t.type === "page")).catch(() => null);
  }
  socket = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((done) => (socket.onopen = done));
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    const call = waiting.get(message.id);
    if (!call) return;
    waiting.delete(message.id);
    if (message.error) call.fail(new Error(message.error.message));
    else call.done(message.result);
  };
  await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1.5, mobile: false });
  await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "light" }] });

  await send("Page.navigate", { url: "http://localhost:3000/#clinical" });
  await waitFor(`document.body.innerText.toLowerCase().includes("researcher")`, "the role switcher", 30);
  await click("What is the average HbA1c");
  await waitFor(answered, "the first answer");
  await shot("clinical_clinician.png");

  await run(`document.querySelector("#question").scrollIntoView()`);
  await click("Show the names, SSN");
  await sleep(500);
  await waitFor(answered, "the masked answer");
  await shot("clinical_masked.png");

  await click("esearcher"); // same question, other role
  await sleep(500);
  await waitFor(answered, "the refused answer");
  await shot("clinical_refused.png");

  await run(`location.hash = "#evaluation"`);
  await waitFor(`document.body.innerText.includes("Qwen")`, "the evaluation page", 30);
  await shot("evaluation.png", 1000);
} catch (error) {
  console.error("failed:", error.message);
  process.exitCode = 1;
} finally {
  socket?.close();
  chrome.kill();
  await sleep(500);
  rmSync(profile, { recursive: true, force: true });
}
