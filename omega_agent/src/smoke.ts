import { runAgent, ToolRegistry } from "@future-agi/omega-core";
import { buildAgent, listBundledCasesTool, reviewClaimTool } from "./agent.ts";
import { listBundledCases, reviewClaim } from "./bridge.ts";

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) {
    throw new Error(message);
  }
}

async function main(): Promise<void> {
  const cases = listBundledCases();
  assert(cases.length === 15, `expected 15 bundled cases, got ${cases.length}`);

  const registry = new ToolRegistry({ validateInput: true });
  registry.register(reviewClaimTool).register(listBundledCasesTool);

  const first = await registry.execute("review_claim", { claim_id: "EXP-0001" }, {} as never);
  assert(first.ok, `review_claim tool failed: ${first.error ?? "unknown"}`);
  const firstContent = first.content as { suggested_status?: string; packet?: { auto_approve_blocked?: boolean } };
  assert(
    firstContent.suggested_status === "human_review",
    `unexpected EXP-0001 status: ${String(firstContent.suggested_status)}`,
  );
  assert(firstContent.packet?.auto_approve_blocked === true, "auto-approve boundary missing");

  const unseen = await reviewClaim({
    claim_file: "examples/claim_unseen_missing_standard.json",
  });
  assert(unseen.suggested_status === "insufficient_basis", "unseen missing-standard path failed");

  const echoAgent = buildAgent("echo");
  const echoRun = await runAgent(echoAgent, "smoke test only");
  assert(typeof echoRun.content === "string" && echoRun.content.length > 0, "echo run returned no content");

  console.log(
    JSON.stringify(
      {
        ok: true,
        bundled_cases: cases.length,
        tool_result_status: firstContent.suggested_status,
        unseen_status: unseen.suggested_status,
        echo_trace_id: echoRun.traceId,
      },
      null,
      2,
    ),
  );
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});