import { mkdirSync } from "node:fs";
import path from "node:path";
import {
  createOmega,
  DurableRunController,
  FileDurableRunStore,
  type DurableRunRecord,
} from "@future-agi/omega-core";
import { buildAgent, buildPrompt, resolveModel } from "./agent.ts";
import { REPO_ROOT } from "./bridge.ts";
import { claimDisplayId, parseReviewArgs, splitOptions } from "./cli_args.ts";
import { buildCostSummary } from "./cost_summary.ts";

const STORE_PATH = path.join(REPO_ROOT, "omega_agent", ".omega", "durable_runs.json");

function makeController(modelOverride?: string) {
  if (modelOverride) {
    process.env.OMEGA_MODEL = modelOverride;
  }
  const setup = resolveModel();
  if (setup.isEcho) {
    console.error(
      "Warning: OMEGA_MODEL is not set; the durable controller is using Omega's echo provider. Use this only for storage smoke tests, not for a live review.",
    );
  }
  const omegaAgent = buildAgent(setup.model);
  const app = createOmega({
    ...(setup.providers ? { providers: setup.providers } : {}),
    agents: [omegaAgent],
  });
  mkdirSync(path.dirname(STORE_PATH), { recursive: true });
  const store = new FileDurableRunStore(STORE_PATH);
  const controller = new DurableRunController({ runtime: app.runtime, store });
  return { controller, store, omegaAgent, setup };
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

function requireRunId(options: Record<string, string | boolean>): string {
  const runId = options["run-id"];
  if (typeof runId !== "string" || !runId) {
    throw new Error("Pass --run-id <id>.");
  }
  return runId;
}

async function main(): Promise<void> {
  const [command, ...rest] = process.argv.slice(2);
  if (!command || command === "--help" || command === "-h") {
    printHelp();
    return;
  }

  if (command === "list") {
    const store = new FileDurableRunStore(STORE_PATH);
    const records = await store.list();
    console.log(JSON.stringify(records.map(summarize), null, 2));
    return;
  }

  if (command === "status") {
    const { options } = splitOptions(rest, ["--run-id"]);
    const store = new FileDurableRunStore(STORE_PATH);
    const record = await store.get(requireRunId(options));
    if (!record) {
      throw new Error(`Run not found: ${String(options["run-id"])}`);
    }
    console.log(JSON.stringify(summarize(record), null, 2));
    return;
  }

  if (command === "start") {
    const { options, rest: reviewArgs } = splitOptions(
      rest,
      ["--model"],
      ["--paused"],
    );
    const input = parseReviewArgs(reviewArgs);
    const { controller, omegaAgent } = makeController(options.model as string | undefined);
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
    if (options.paused) {
      const record = await controller.submit(omegaAgent.spec, runInput, {
        paused: true,
        reason: "Submitted paused for a judge/reviewer checkpoint.",
      });
      console.log(JSON.stringify(summarize(record), null, 2));
      return;
    }
    const record = await controller.start(omegaAgent.spec, runInput);
    console.log(JSON.stringify(summarize(record), null, 2));
    return;
  }

  if (command === "pause") {
    const { options } = splitOptions(rest, ["--run-id", "--model"]);
    const { controller } = makeController(options.model as string | undefined);
    const record = await controller.pause(requireRunId(options), "Operator/judge pause");
    console.log(JSON.stringify(summarize(record), null, 2));
    return;
  }

  if (command === "resume") {
    const { options } = splitOptions(rest, ["--run-id", "--model"]);
    const { controller } = makeController(options.model as string | undefined);
    const record = await controller.resume(requireRunId(options));
    console.log(JSON.stringify(summarize(record), null, 2));
    return;
  }

  throw new Error(`Unknown durable command: ${command}`);
}

function printHelp(): void {
  console.log(`Usage:
  npm run durable -- start --claim-id EXP-0001 [--model provider:model]
  npm run durable -- start --claim-file ../examples/claim_unseen_clean_server.json --paused
  npm run durable -- list
  npm run durable -- status --run-id <id>
  npm run durable -- pause --run-id <id>
  npm run durable -- resume --run-id <id>

The file-backed store is omega_agent/.omega/durable_runs.json.
A paused run persists its input and checkpoints across CLI invocations; resume
continues from that record. For a live run, set OMEGA_MODEL (or pass --model).`);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});