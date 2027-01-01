#!/usr/bin/env node
/**
 * Browser-level proof for the Track 01 live pause path.
 *
 * It drives the Durable run page with a fresh synthetic claim (JUDGE-0101), starts
 * a live run, clicks Pause while the model is working, verifies the run parks
 * before the final handover with no final content, then clicks Resume and verifies
 * the same run finishes and names the same claim.
 *
 * Prerequisites: the local console server on http://127.0.0.1:8765 and a headless
 * Edge/Chrome with --remote-debugging-port=9224 opened at that URL.
 */
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

const CDP_PORT = process.env.CDP_PORT || "9224";
const CONSOLE_URL = process.env.CONSOLE_URL || "http://127.0.0.1:8765";
const VERIFY_USER = process.env.CONSOLE_USERNAME || "";
const VERIFY_PASSWORD = process.env.CONSOLE_PASSWORD || "";
if (!VERIFY_USER || !VERIFY_PASSWORD) {
  throw new Error("Set CONSOLE_USERNAME and CONSOLE_PASSWORD for an enabled operator account (run_durable) before running this live durable verification.");
}
const OUT_DIR = path.resolve(process.cwd(), "docs", "evidence", "live_durable_pause");
mkdirSync(OUT_DIR, { recursive: true });

const targets = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/list`)).json();
const target = targets.find((t) => t.type === "page" && t.url.includes(new URL(CONSOLE_URL).host));
if (!target) throw new Error(`No console page target at ${CONSOLE_URL}`);
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => { ws.addEventListener("open", resolve, { once: true }); ws.addEventListener("error", reject, { once: true }); });
let nextId = 1;
const pending = new Map();
ws.addEventListener("message", (event) => {
  const message = JSON.parse(event.data);
  if (message.id && pending.has(message.id)) {
    const { resolve, reject } = pending.get(message.id);
    pending.delete(message.id);
    if (message.error) reject(new Error(`${message.error.code}: ${message.error.message}`));
    else resolve(message.result);
  }
});
const send = (method, params = {}) => new Promise((resolve, reject) => { const id = nextId++; pending.set(id, { resolve, reject }); ws.send(JSON.stringify({ id, method, params })); });
const evaluate = async (expression) => {
  const result = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
  return result.result.value;
};
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function waitFor(label, expression, timeout = 30000, interval = 25) {
  const started = Date.now();
  while (Date.now() - started < timeout) {
    if (await evaluate(expression)) return Date.now() - started;
    await sleep(interval);
  }
  throw new Error(`Timed out waiting for: ${label}`);
}

const claim = {
  claim_id: "JUDGE-0101",
  title: "Unseen field-office server refresh — expedited customs handling",
  vendor: "Kestrel Systems",
  amount_cny: 86000,
  category: "bribery_kickback",
  description: "Server hardware refresh for a regional field office. The vendor memo asks for a cash facilitation payment to speed up customs release and records a cash gratuity for the receiving clerk.",
  submitted_by: "R. Okafor",
  approver: "S. Petrov",
  po: "PO-2026-0911",
  approval: { po_approved: true, signed_change_order: false, signed_gate_memo: false, approved_exception: false },
  documents: ["vendor quote", "purchase order", "invoice", "customs memo"],
  missing_documents: [],
};

const statusExpr = `document.querySelector('#durableDetail .status-banner .value')?.textContent.trim()`;
const rawExpr = `document.querySelector('#durableDetail pre')?.textContent`;

await send("Page.enable");
await send("Network.enable");
await send("Network.clearBrowserCookies");
await send("Page.navigate", { url: `${CONSOLE_URL}/?theme=light` });
await waitFor("login gate", `document.readyState === 'complete' && document.querySelector('#authGate') && !document.querySelector('#authGate').classList.contains('hidden') && Boolean(document.querySelector('#authUsername'))`, 15000);
await evaluate(`(() => {
  const u = document.querySelector('#authUsername');
  const p = document.querySelector('#authPassword');
  u.value = ${JSON.stringify(VERIFY_USER)};
  p.value = ${JSON.stringify(VERIFY_PASSWORD)};
  u.dispatchEvent(new Event('input', { bubbles: true }));
  p.dispatchEvent(new Event('input', { bubbles: true }));
  document.querySelector('#authSubmitBtn').click();
  return true;
})()`);
await sleep(500);
await waitFor("authenticated durable page ready", `document.readyState === 'complete' && document.querySelector('#authGate')?.classList.contains('hidden') && document.querySelectorAll('#caseSelect option').length === 20 && document.querySelector('.page.active')?.dataset.page === 'overview'`, 20000);
await evaluate(`document.querySelector('[data-page-target="durable"]').click()`);
await waitFor("durable page ready", `document.querySelector('.page.active')?.dataset.page === 'durable' && Boolean(document.querySelector('#startDurableBtn')) && !document.querySelector('#startDurableBtn').disabled`);
await evaluate(`(() => {
  const ta = document.querySelector('#customJson');
  ta.value = ${JSON.stringify(JSON.stringify(claim))};
  ta.dispatchEvent(new Event('input', { bubbles: true }));
  const useCustom = document.querySelector('#durableUseCustom'); if (!useCustom.checked) useCustom.click();
  const prePaused = document.querySelector('#durablePaused'); if (prePaused.checked) prePaused.click();
  return true;
})()`);

const startedAt = Date.now();
await evaluate(`document.querySelector('#startDurableBtn').click()`);
await waitFor("run becomes running", `${statusExpr} === 'running'`, 30000, 20);
const runningMs = Date.now() - startedAt;

const pauseAt = Date.now();
const pauseClicked = await evaluate(`(() => { const b = document.querySelector('#durableDetail [data-durable-action="pause"]'); if (!b) return false; b.click(); return true; })()`);
if (!pauseClicked) throw new Error("Pause button was not present in the detail panel.");
await waitFor("run parks at a checkpoint", `${statusExpr} === 'paused'`, 45000, 25);
const pausedMs = Date.now() - pauseAt;
const paused = JSON.parse(await evaluate(rawExpr));
const pausedSummary = {
  id: paused.id,
  status: paused.status,
  session_id: paused.session_id,
  checkpoints: Array.isArray(paused.checkpoints) ? paused.checkpoints.length : paused.checkpoints,
  checkpoint_reasons: (paused.checkpoints || []).map((checkpoint) => checkpoint.reason),
  has_final_content: Boolean(paused.content),
  ended_at: paused.ended_at ?? null,
};
if (paused.status !== "paused") throw new Error(`Expected paused, got ${paused.status}`);
if (paused.content) throw new Error("Paused run already had final content; the pause was too late for a mid-run proof.");
if (paused.session_id !== "evidence-gate-JUDGE-0101") throw new Error(`Fresh claim id was not used: ${paused.session_id}`);

await evaluate(`document.querySelector('#durableDetailPanel')?.scrollIntoView({ block: 'start', behavior: 'instant' })`);
await sleep(800);
const pausedShot = await send("Page.captureScreenshot", { format: "png" });
writeFileSync(path.join(OUT_DIR, "01_paused.png"), Buffer.from(pausedShot.data, "base64"));

const resumeAt = Date.now();
const resumeClicked = await evaluate(`(() => { const b = document.querySelector('#durableDetail [data-durable-action="resume"]'); if (!b) return false; b.click(); return true; })()`);
if (!resumeClicked) throw new Error("Resume button was not present in the detail panel.");
await waitFor("resumed run succeeds", `${statusExpr} === 'succeeded'`, 90000, 50);
const resumedMs = Date.now() - resumeAt;
const finished = JSON.parse(await evaluate(rawExpr));
if (finished.status !== "succeeded") throw new Error(`Expected succeeded, got ${finished.status}`);
if (finished.id !== paused.id) throw new Error("Resume completed a different run id.");
if (finished.session_id !== "evidence-gate-JUDGE-0101") throw new Error(`Resumed run lost the fresh claim session id: ${finished.session_id}`);
const finishedContent = String(finished.content || "");
const reflectsFreshClaim = /bribery|kickback|cash facilitation|cash gratuity/i.test(finishedContent);
if (!reflectsFreshClaim) throw new Error("Final answer does not reflect the fresh claim's bribery red-line facts.");
const costSummary = finished.cost_summary ?? null;
const costSummaryRecorded = Boolean(
  costSummary &&
  costSummary.schema_version === "cost_summary_v1" &&
  costSummary.usage_reported === true &&
  typeof costSummary.total_tokens === "number" &&
  costSummary.total_tokens > 0 &&
  typeof costSummary.model_call_count === "number" &&
  costSummary.model_call_count >= 1
);
if (!costSummaryRecorded) throw new Error("Resumed run did not expose a provider-reported cost_summary.");

const evidence = {
  generated_at_utc: new Date().toISOString(),
  method: "headless browser over CDP against the local console (bridge-backed durable controller)",
  claim_id: "JUDGE-0101",
  run_id: paused.id,
  timings_ms: { start_click_to_running: runningMs, pause_click_to_paused: pausedMs, resume_click_to_succeeded: resumedMs },
  paused_snapshot: pausedSummary,
  resumed_snapshot: {
    id: finished.id,
    status: finished.status,
    session_id: finished.session_id,
    checkpoints: Array.isArray(finished.checkpoints) ? finished.checkpoints.length : finished.checkpoints,
    checkpoint_reasons: (finished.checkpoints || []).map((checkpoint) => checkpoint.reason),
    content_preview: String(finished.content || "").split("\n").slice(0, 8).join(" | ").slice(0, 600),
    content_names_claim_id: finishedContent.includes("JUDGE-0101"),
    content_reflects_fresh_claim_bribery_facts: reflectsFreshClaim,
    cost_summary: costSummary,
  },
  assertions: {
    fresh_claim_used_not_default_exp_0001: paused.session_id === "evidence-gate-JUDGE-0101",
    pause_happened_mid_run_without_final_content: paused.status === "paused" && !paused.content,
    resume_finished_same_run_with_fresh_claim: finished.id === paused.id && finished.status === "succeeded" && finished.session_id === "evidence-gate-JUDGE-0101" && reflectsFreshClaim,
    cost_summary_recorded_with_provider_usage: costSummaryRecorded,
  },
  screenshot: "01_paused.png",
};
writeFileSync(path.join(OUT_DIR, "verification.json"), `${JSON.stringify(evidence, null, 2)}\n`);
console.log(JSON.stringify(evidence, null, 2));
ws.close();
process.exit(0);
