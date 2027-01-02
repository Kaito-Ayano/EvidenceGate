import path from "node:path";
import { runAgent } from "@future-agi/omega-core";
import { buildAgent, buildPrompt, resolveModel } from "./agent.ts";
import type { ReviewInput } from "./bridge.ts";
import { buildCostSummary } from "./cost_summary.ts";

function parseArgs(argv: string[]): ReviewInput & { model?: string } {
  const input: ReviewInput & { model?: string } = {};
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    const next = argv[i + 1];
    if (arg === "--claim-id" && next) {
      input.claim_id = next;
      i += 1;
    } else if (arg === "--claim-file" && next) {
      input.claim_file = next;
      i += 1;
    } else if (arg === "--claim-json" && next) {
      input.claim_json = next;
      i += 1;
    } else if (arg === "--case-type" && next) {
      input.case_type = next as ReviewInput["case_type"];
      i += 1;
    } else if (arg === "--model" && next) {
      input.model = next;
      i += 1;
    } else if (arg === "--help" || arg === "-h") {
      printHelp();
      process.exit(0);
    } else {
      throw new Error(`Unknown or incomplete argument: ${arg}`);
    }
  }
  if (!input.claim_id && !input.claim_file && !input.claim_json) {
    input.claim_id = "EXP-0001";
  }
  if (input.claim_file && !path.isAbsolute(input.claim_file)) {
    input.claim_file = path.resolve(process.cwd(), input.claim_file);
  }
  return input;
}

function printHelp(): void {
  console.log(`Usage:
  npm run agent -- --claim-id EXP-0001
  npm run agent -- --claim-file ../examples/claim_unseen_clean_server.json
  npm run agent -- --claim-json '{"claim_id":"X-1", ...}' --case-type claim

Set OMEGA_MODEL to a provider:model route your Omega install supports, or use
the OMEGA_MODEL_BASE_URL / OMEGA_MODEL_API_KEY gateway variables. Without
OMEGA_MODEL the agent uses Omega's keyless echo provider (smoke only).`);
}

async function main(): Promise<void> {
  const parsed = parseArgs(process.argv.slice(2));
  if (parsed.model) {
    process.env.OMEGA_MODEL = parsed.model;
  }
  const setup = resolveModel();
  if (setup.isEcho) {
    console.error(
      "No OMEGA_MODEL set: using Omega's echo provider. It will not call tools. Set a real model route for an agent run.",
    );
    process.exit(2);
  }
  const startedAt = new Date();
  const result = await runAgent(buildAgent(setup.model), buildPrompt(parsed), {
    ...(setup.providers ? { providers: setup.providers } : {}),
    run: { maxToolCalls: 4 },
  });
  const endedAt = new Date();
  const reviewCalls = result.toolResults.filter((row) => row.name === "review_claim");
  const reviewOk = reviewCalls.some((row) => row.ok);
  // The gateway provider id is the transport label ("gateway"); keep the
  // configured provider:model route in the report so cost reconciliation can
  // map token usage to the right provider rate card.
  const modelLabel = process.env.OMEGA_MODEL?.trim() || setup.model;
  const output = {
    model: modelLabel,
    trace_id: result.traceId,
    content: result.content,
    tool_calls: result.toolResults.map((row) => ({
      name: row.name,
      ok: row.ok,
      error: row.error,
      content: row.content,
    })),
    tool_gate_ok: reviewOk,
    cost_summary: buildCostSummary({
      model: modelLabel,
      usage: result.usage,
      messages: result.messages,
      toolResults: result.toolResults,
      startedAt,
      endedAt,
    }),
  };
  console.log(JSON.stringify(output, null, 2));
  if (!reviewOk) {
    console.error("The agent did not complete a successful review_claim tool call.");
    process.exit(1);
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});