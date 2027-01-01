/**
 * Long-lived JSON-lines bridge over Omega's durable run store for the local console.
 *
 * The console needs to poll a live run and request a pause while the model call is
 * still in flight. Spawning the CLI for every poll/control costs a second or more
 * per call, which can miss the committed-turn pause boundary. Keeping one Omega
 * runtime alive lets list/status/pause answer in milliseconds while resume runs
 * asynchronously on the same controller.
 */
import { mkdirSync } from "node:fs";
import path from "node:path";
import readline from "node:readline";
import {
  createOmega,
  DurableRunController,
  FileDurableRunStore,
  type DurableRunRecord,
} from "@future-agi/omega-core";
import { buildAgent, buildPrompt, resolveModel } from "./agent.ts";
import { REPO_ROOT } from "./bridge.ts";
import { claimDisplayId, parseReviewArgs } from "./cli_args.ts";
import { buildCostSummary } from "./cost_summary.ts";

const STORE_PATH = path.join(REPO_ROOT, "omega_agent", ".omega", "durable_runs.json");

function makeController() {
  const setup = resolveModel();
  const omegaAgent = buildAgent(setup.model);
  const app = createOmega({
    ...(setup.providers ? { providers: setup.providers } : {}),
    agents: [omegaAgent],
  });
  mkdirSync(path.dirname(STORE_PATH), { recursive: true });
  const store = new FileDurableRunStore(STORE_PATH);
  const controller = new DurableRunController({ runtime: app.runtime, store });
  return { controller, store, omegaAgent };
}

function summarize(record: DurableRunRecord) {
  const output = record.output;
  return {
    id: record.id,
    status: record.status,
    session_id: record.sessionId,
    trace_id: record.traceId,
    created_at: record.createdAt,
    updated_at: record.updatedAt,
    started_at: record.startedAt,
    ended_at: record.endedAt,
    error: record.error,
    checkpoints: record.checkpoints,
    content: output?.content,
    output_tool_calls: output?.toolResults?.map((row) => ({
      name: row.name,
      ok: row.ok,
      error: row.error,
    })),
    cost_summary: buildCostSummary({
      model: output?.modelSelection?.effective ?? process.env.OMEGA_MODEL ?? "unknown",
      usage: output?.usage,
      messages: output?.messages,
      toolResults: output?.toolResults,
      startedAt: record.startedAt,
      endedAt: record.endedAt ?? record.updatedAt,
    }),
  };
}

function send(payload: Record<string, unknown>): void {
  process.stdout.write(`${JSON.stringify(payload)}\n`);
}

interface BridgeRequest {
  id: number;
  command: string;
  args?: string[];
  run_id?: string;
}

const { controller, store, omegaAgent } = makeController();
// Poll list/status from the controller's own in-memory records after one load.
// On Windows, reading the store file while a resume checkpoint is being renamed
// can make the writer fail with EPERM; the bridge is the single owner of this
// store, so serve reads from the same map the controller writes.
type StoreInternals = { load: () => Promise<void>; records: Map<string, DurableRunRecord> };
const storeInternals = store as unknown as StoreInternals;
let loadPromise: Promise<void> | null = null;
async function ensureLoaded(): Promise<void> {
  if (!loadPromise) {
    loadPromise = storeInternals.load().catch((error) => {
      loadPromise = null;
      throw error;
    });
  }
  await loadPromise;
}

async function handle(request: BridgeRequest): Promise<void> {
  const { id, command } = request;
  try {
    if (command === "list") {
      await ensureLoaded();
      const records = Array.from(storeInternals.records.values()).sort((a, b) => a.createdAt.localeCompare(b.createdAt));
      send({ id, ok: true, result: records.map(summarize) });
      return;
    }
    if (command === "status") {
      if (!request.run_id) throw new Error("run_id is required");
      await ensureLoaded();
      const record = storeInternals.records.get(request.run_id);
      if (!record) throw new Error(`Run not found: ${request.run_id}`);
      send({ id, ok: true, result: summarize(record) });
      return;
    }
    if (command === "start") {
      const input = parseReviewArgs(request.args ?? []);
      const runInput = {
        input: buildPrompt(input),
        sessionId: `evidence-gate-${claimDisplayId(input)}`,
        metadata: {
          project: "EvidenceGate",
          claim_source_id: input.claim_id ?? null,
          claim_file: input.claim_file ?? null,
          case_type: input.case_type ?? null,
        },
      };
      const record = await controller.submit(omegaAgent.spec, runInput, {
        paused: true,
        reason: "Submitted parked for a judge/reviewer checkpoint.",
      });
      send({ id, ok: true, result: summarize(record) });
      return;
    }
    if (command === "pause") {
      if (!request.run_id) throw new Error("run_id is required");
      const record = await controller.pause(request.run_id, "Operator/judge pause");
      send({ id, ok: true, result: summarize(record) });
      return;
    }
    if (command === "resume") {
      if (!request.run_id) throw new Error("run_id is required");
      const record = await controller.resume(request.run_id);
      send({ id, ok: true, result: summarize(record) });
      return;
    }
    throw new Error(`Unknown bridge command: ${command}`);
  } catch (error) {
    send({ id, ok: false, error: error instanceof Error ? error.message : String(error) });
  }
}

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
rl.on("line", (line) => {
  const text = line.trim();
  if (!text) return;
  let request: BridgeRequest;
  try {
    request = JSON.parse(text) as BridgeRequest;
  } catch (error) {
    send({ id: -1, ok: false, error: `Invalid bridge request JSON: ${String(error)}` });
    return;
  }
  void handle(request);
});
rl.on("close", () => {
  // The console server closed the pipe: stop the bridge rather than lingering as an orphan.
  process.exit(0);
});
