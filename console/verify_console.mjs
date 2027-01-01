#!/usr/bin/env node
/**
 * Browser-level verification for the local EvidenceGate live console.
 *
 * It drives a headless Chrome instance over the built-in DevTools protocol
 * using only Node 22 built-ins. Start Chrome separately, for example:
 *
 *   chrome --headless=new --no-sandbox --remote-debugging-port=9224 \
 *     --user-data-dir=/tmp/eg-cdp-profile --window-size=1440,1000 \
 *     http://127.0.0.1:8765/
 *
 * Then run from the repository root:
 *
 *   node console/verify_console.mjs
 */
import { mkdirSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";

const CDP_PORT = process.env.CDP_PORT || "9224";
const BASE_URL = process.env.CONSOLE_URL || "http://127.0.0.1:8765";
const TARGET_HOST = new URL(BASE_URL).host;
const VERIFY_USER = process.env.CONSOLE_USERNAME || "";
const VERIFY_PASSWORD = process.env.CONSOLE_PASSWORD || "";
if (!VERIFY_USER || !VERIFY_PASSWORD) {
  throw new Error("Set CONSOLE_USERNAME and CONSOLE_PASSWORD for an enabled reviewer account before running this browser verification.");
}
const OUT_DIR = path.resolve(process.cwd(), process.env.VERIFY_OUT_DIR || path.join("docs", "evidence", "live_console_verify"));
const EVIDENCE_JSON = path.resolve(
  process.cwd(),
  process.env.VERIFY_JSON || path.join("docs", "evidence", "live_console_verification.json"),
);
mkdirSync(OUT_DIR, { recursive: true });
mkdirSync(path.dirname(EVIDENCE_JSON), { recursive: true });

const targets = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json/list`)).json();
const target = targets.find((item) => item.type === "page" && item.url.includes(TARGET_HOST));
if (!target) {
  throw new Error(`No console page target found on the CDP endpoint for ${TARGET_HOST}. Open ${BASE_URL}/ in the debug Chrome first.`);
}

const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  ws.addEventListener("open", resolve, { once: true });
  ws.addEventListener("error", reject, { once: true });
});

let nextId = 1;
const pending = new Map();
const problems = [];

ws.addEventListener("message", (event) => {
  const message = JSON.parse(event.data);
  if (message.id && pending.has(message.id)) {
    const { resolve, reject } = pending.get(message.id);
    pending.delete(message.id);
    if (message.error) reject(new Error(`${message.error.code}: ${message.error.message}`));
    else resolve(message.result);
    return;
  }
  if (message.method === "Runtime.exceptionThrown") {
    const details = message.params.exceptionDetails;
    problems.push(`pageerror: ${details.exception?.description || details.text}`);
  }
  if (message.method === "Runtime.consoleAPICalled" && message.params.type === "error") {
    problems.push(`console.error: ${message.params.args.map((arg) => arg.value ?? arg.description ?? "").join(" ")}`);
  }
  if (message.method === "Network.responseReceived") {
    const { response } = message.params;
    if (response.status >= 400 && !response.url.endsWith("/favicon.ico")) {
      problems.push(`http ${response.status}: ${response.url}`);
    }
  }
});

function send(method, params = {}) {
  const id = nextId++;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

async function ev(expression) {
  const result = await send("Runtime.evaluate", {
    expression,
    returnByValue: true,
    awaitPromise: true,
  });
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
  }
  return result.result.value;
}

async function waitFor(label, expression, timeoutMs = 10000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    if (await ev(`Boolean(${expression})`)) return;
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  throw new Error(`Timed out waiting for ${label}: ${expression}`);
}

async function click(selector) {
  const clicked = await ev(`(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) return false;
    el.click();
    return true;
  })()`);
  if (!clicked) throw new Error(`Element not found: ${selector}`);
}

async function shot(name, focusSelector = null) {
  if (focusSelector) await ev(`document.querySelector(${JSON.stringify(focusSelector)})?.scrollIntoView({ block: 'start' })`);
  else await ev("window.scrollTo(0, 0)");
  await new Promise((resolve) => setTimeout(resolve, 150));
  const { data } = await send("Page.captureScreenshot", {
    format: "png",
    fromSurface: true,
    captureBeyondViewport: false,
  });
  writeFileSync(path.join(OUT_DIR, name), Buffer.from(data, "base64"));
}

await send("Runtime.enable");
await send("Page.enable");
await send("Network.enable");
await send("Network.clearBrowserCookies");
await send("Page.bringToFront");
await send("Page.navigate", { url: `${BASE_URL}/?theme=light` });
await waitFor(
  "login gate visible",
  "document.readyState === 'complete' && document.querySelector('#authGate') && !document.querySelector('#authGate').classList.contains('hidden') && document.querySelector('#authUsername')",
);
await shot("00_login.png");
await ev(`(() => {
  const u = document.querySelector('#authUsername');
  const p = document.querySelector('#authPassword');
  u.value = ${JSON.stringify(VERIFY_USER)};
  p.value = ${JSON.stringify(VERIFY_PASSWORD)};
  u.dispatchEvent(new Event('input', { bubbles: true }));
  p.dispatchEvent(new Event('input', { bubbles: true }));
  document.querySelector('#authSubmitBtn').click();
  return true;
})()`);
await new Promise((resolve) => setTimeout(resolve, 500));
await waitFor(
  "authenticated boot and samples",
  "document.readyState === 'complete' && document.querySelector('#authGate')?.classList.contains('hidden') && document.querySelectorAll('#caseSelect option').length === 20 && (document.querySelector('#runtimeStatusList')?.textContent || '').toLowerCase().includes('model route')",
  15000,
);

const checks = {};
checks.environment = {
  baseUrl: BASE_URL,
  transport: new URL(BASE_URL).protocol.replace(":", ""),
};
checks.auth = await ev(`(() => ({
  loginGateWasVisible: true,
  signedInChip: document.querySelector('#chipUser')?.innerText || '',
  logoutVisible: Boolean(document.querySelector('#logoutBtn')?.classList.contains('visible')),
}))()`);
const allCookies = await send("Network.getAllCookies");
const sessionCookie = (allCookies.cookies || []).find((cookie) => cookie.name === "eg_session");
checks.security = {
  unauthenticatedDecisionsStatus: (await fetch(`${BASE_URL}/api/decisions`)).status,
  healthStatus: (await fetch(`${BASE_URL}/api/health`)).status,
  sessionCookie: sessionCookie
    ? {
        present: true,
        secure: Boolean(sessionCookie.secure),
        httpOnly: Boolean(sessionCookie.httpOnly),
        sameSite: sessionCookie.sameSite || null,
        sessionScoped: Boolean(sessionCookie.session),
      }
    : { present: false, secure: false, httpOnly: false, sameSite: null, sessionScoped: false },
};
const healthResponse = await fetch(`${BASE_URL}/api/health`);
checks.security.hasNoSniff = healthResponse.headers.get("x-content-type-options") === "nosniff";
checks.security.hasFrameDeny = healthResponse.headers.get("x-frame-options") === "DENY";
checks.security.hasCsp = Boolean(healthResponse.headers.get("content-security-policy"));
checks.security.hasRequestId = Boolean(healthResponse.headers.get("x-request-id"));
const readyResponse = await fetch(`${BASE_URL}/api/ready`);
const readyBody = await readyResponse.json();
checks.security.readyStatus = readyResponse.status;
checks.security.readyOk = Boolean(readyBody.ok);
checks.security.readySanitised = Array.isArray(readyBody.checks) && readyBody.checks.every((item) => !("detail" in item)) && !("head_hash" in readyBody);
checks.overview = await ev(`(() => ({
  title: document.title,
  activePage: document.querySelector('.page.active')?.dataset.page,
  crumb: document.querySelector('#crumbText')?.textContent,
  optionCount: document.querySelectorAll('#caseSelect option').length,
  modelChip: document.querySelector('#chipModel')?.innerText,
  runtimeRows: document.querySelectorAll('#runtimeStatusList .status-line').length,
  brandSub: document.querySelector('.brand-sub')?.textContent,
}))()`);
await shot("01_overview.png");

await click('[data-page-target="console"]');
await waitFor("review console page", "document.querySelector('.page.active')?.dataset.page === 'console' && document.querySelector('#samplePreview')?.innerText.length > 20");
checks.consoleBeforeRun = await ev(`(() => ({
  activePage: document.querySelector('.page.active')?.dataset.page,
  loopTitle: document.querySelector('#loopTitle')?.innerText,
  samplePreviewChars: document.querySelector('#samplePreview')?.innerText.length,
  customToggle: Boolean(document.querySelector('#customToggle')),
  runButtons: document.querySelectorAll('#runDeterministicBtn, #runAgentBtn').length,
}))()`);

await ev(`document.querySelector('#caseSelect').value = 'unseen:claim_unseen_redline.json'; document.querySelector('#caseSelect').dispatchEvent(new Event('change', { bubbles: true }));`);
await click("#runDeterministicBtn");
await waitFor("deterministic packet result", "document.querySelector('#loopTitle')?.innerText !== 'No run yet' && !document.querySelector('#loopTitle')?.innerText.includes('No run') && document.querySelector('#packetSummary .summary-card')");
checks.consoleAfterRun = await ev(`(() => ({
  loopTitle: document.querySelector('#loopTitle')?.innerText,
  loopMode: document.querySelector('#loopModePill')?.innerText,
  loopMeta: document.querySelector('#loopMeta')?.innerText,
  packetSummary: document.querySelector('#packetSummary')?.innerText,
  loopSteps: document.querySelectorAll('#loopSteps .loop-step').length,
  runErrorHidden: document.querySelector('#runError')?.classList.contains('hidden'),
}))()`);
await shot("02_console.png");

await click('[data-page-target="packet"]');
await waitFor("packet page rendered", "document.querySelector('.page.active')?.dataset.page === 'packet' && document.querySelector('#packetView .packet-view')");
checks.packet = await ev(`(() => ({
  activePage: document.querySelector('.page.active')?.dataset.page,
  title: document.querySelector('#packetPageTitle')?.innerText,
  kvItems: document.querySelectorAll('#packetView .kv-item').length,
  text: document.querySelector('#packetView')?.innerText,
}))()`);
await shot("03_packet.png");

// Human decision record: a candidate packet offers explicit choices; a named
// reviewer's sign-off is bound to the frozen packet and never changes the gate.
await click('[data-page-target="console"]');
await waitFor("console active for sign-off case", "document.querySelector('.page.active')?.dataset.page === 'console'");
await ev(`(() => {
  const select = document.querySelector('#caseSelect');
  select.value = 'bundled:EXP-0002';
  select.dispatchEvent(new Event('change', { bubbles: true }));
  return select.value;
})()`);
await click("#runDeterministicBtn");
await waitFor("candidate packet result", "document.querySelector('#loopTitle')?.innerText.includes('EXP-0002') && document.querySelector('#packetSummary .summary-card')");
await click('[data-page-target="packet"]');
await waitFor("decision panel form or record", "document.querySelector('.page.active')?.dataset.page === 'packet' && (document.querySelector('#decisionSelect') || document.querySelector('#decisionBody .decision-record'))");
const decisionWasOpen = await ev("Boolean(document.querySelector('#decisionSelect'))");
let decisionBefore = { selectValue: null, recordDisabled: null, reviewerFieldReadOnly: null, reviewerFieldValue: null };
if (decisionWasOpen) {
  decisionBefore = await ev(`(() => {
    const reviewerField = document.querySelector('#decisionReviewer');
    return {
      selectValue: document.querySelector('#decisionSelect')?.value,
      recordDisabled: Boolean(document.querySelector('#decisionRecordBtn')?.disabled),
      reviewerFieldReadOnly: Boolean(reviewerField && reviewerField.readOnly),
      reviewerFieldValue: reviewerField ? reviewerField.value : null,
    };
  })()`);
  await shot("03a_packet_human_decision_form.png", "#decisionPanel");
  await ev(`(() => {
    const note = document.querySelector('#decisionNote');
    const select = document.querySelector('#decisionSelect');
    if (select) {
      select.value = 'human_sign_off';
      select.dispatchEvent(new Event('change', { bubbles: true }));
    }
    if (note) note.value = 'Checked the frozen packet, citations and boundary in the authenticated local console.';
    return true;
  })()`);
  await click("#decisionRecordBtn");
  await waitFor("human decision record rendered", "document.querySelector('#decisionBody .decision-record')");
}
checks.humanDecision = await ev(`(async () => {
  const record = document.querySelector('#decisionBody .decision-record');
  const ctxText = document.querySelector('#decisionBody')?.innerText || '';
  return {
    caseTitle: document.querySelector('#loopTitle')?.innerText,
    formWasOpen: ${decisionWasOpen},
    selectValueBeforeChoice: ${JSON.stringify(decisionBefore.selectValue)},
    recordButtonDisabledBeforeChoice: ${decisionBefore.recordDisabled === null ? "null" : String(decisionBefore.recordDisabled)},
    reviewerFieldReadOnly: ${decisionBefore.reviewerFieldReadOnly === null ? "null" : String(decisionBefore.reviewerFieldReadOnly)},
    reviewerFieldValue: ${JSON.stringify(decisionBefore.reviewerFieldValue)},
    recorded: Boolean(record),
    recordText: record?.innerText || '',
    hasFrozenHash: /packet_sha256 [0-9a-f]{64}/.test(ctxText.toLowerCase()),
    hasRecordHash: /record_hash [0-9a-f]{64}/.test(ctxText.toLowerCase()),
    hasNoSystemApproval: ctxText.toLowerCase().includes('system_approved: false'),
    hasNoGateChange: ctxText.toLowerCase().includes('gate_status_changed: false'),
    hasNoPosting: ctxText.toLowerCase().includes('posting executed: false'),
    apiRecords: null,
  };
})()`);
const decisionList = await ev(`fetch('/api/decisions', { credentials: 'same-origin' }).then((r) => r.json())`);
checks.humanDecision.apiRecordCount = Array.isArray(decisionList.records) ? decisionList.records.length : 0;
checks.humanDecision.apiRecord = Array.isArray(decisionList.records) ? decisionList.records[0] : null;
checks.humanDecision.ledger = decisionList.ledger || null;
const ledgerCheck = await ev(`fetch('/api/ledger/verify', { credentials: 'same-origin' }).then((r) => r.json())`);
checks.security.ledgerVerified = Boolean(ledgerCheck.verified);
await shot("03b_packet_human_decision.png", "#decisionPanel");

await click('[data-page-target="durable"]');
await waitFor("durable runs loaded", "document.querySelector('.page.active')?.dataset.page === 'durable' && document.querySelectorAll('#durableRuns .run-row').length >= 1");
checks.durableBeforeInspect = await ev(`(() => ({
  activePage: document.querySelector('.page.active')?.dataset.page,
  runRows: document.querySelectorAll('#durableRuns .run-row').length,
  firstRow: document.querySelector('#durableRuns .run-row')?.innerText,
  durableErrorHidden: document.querySelector('#durableError')?.classList.contains('hidden'),
}))()`);
await click('#durableRuns [data-durable-action="status"]');
await waitFor("durable detail rendered", "document.querySelector('#durableDetail .status-banner')");
checks.durableAfterInspect = await ev(`(() => ({
  detailTitle: document.querySelector('#durableDetailTitle')?.innerText,
  detailText: document.querySelector('#durableDetail')?.innerText,
  statusPills: Array.from(document.querySelectorAll('#durableRuns .pill')).map((el) => el.innerText),
}))()`);
await shot("04_durable.png");

await click('[data-page-target="evidence"]');
await waitFor("evidence room rendered", "document.querySelector('.page.active')?.dataset.page === 'evidence' && document.querySelector('#evidenceContent .evidence-grid')");
await ev(`document.querySelector('#evidenceContent .shot-card img')?.scrollIntoView({ block: 'center' })`);
await waitFor("evidence screenshots loaded", "Array.from(document.querySelectorAll('#evidenceContent .shot-card img')).length === 3 && Array.from(document.querySelectorAll('#evidenceContent .shot-card img')).every((img) => img.complete && img.naturalWidth > 0)");
checks.evidence = await ev(`(() => ({
  activePage: document.querySelector('.page.active')?.dataset.page,
  headings: Array.from(document.querySelectorAll('#evidenceContent h2')).map((el) => el.innerText),
  text: document.querySelector('#evidenceContent')?.innerText,
  imageCount: document.querySelectorAll('#evidenceContent .shot-card img').length,
  imagesLoaded: Array.from(document.querySelectorAll('#evidenceContent .shot-card img')).every((img) => img.complete && img.naturalWidth > 0),
}))()`);
await shot("05_evidence.png");

await click("#themeToggle");
await new Promise((resolve) => setTimeout(resolve, 150));
const themeAfterToggle = await ev("document.documentElement.dataset.theme");
await click("#themeToggle");
checks.theme = { themeAfterToggle };
checks.problems = problems;
checks.ok = problems.length === 0;

const evidenceJson = JSON.stringify(checks, null, 2)
  .replaceAll(os.hostname(), "local-workstation")
  .replaceAll(os.hostname().toUpperCase(), "LOCAL-WORKSTATION");
writeFileSync(
  EVIDENCE_JSON,
  `${evidenceJson}\n`,
  "utf8",
);
console.log(JSON.stringify({
  ok: checks.ok,
  problems,
  pages: [checks.overview.activePage, checks.consoleBeforeRun.activePage, checks.packet.activePage, checks.durableBeforeInspect.activePage, checks.evidence.activePage],
  runTitle: checks.consoleAfterRun.loopTitle,
  durableRows: checks.durableBeforeInspect.runRows,
  evidenceImages: checks.evidence.imageCount,
  screenshots: OUT_DIR,
}, null, 2));
ws.close();
