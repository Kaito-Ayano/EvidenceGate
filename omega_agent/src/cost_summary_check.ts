import { buildCostSummary } from "./cost_summary.ts";

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) {
    throw new Error(message);
  }
}

const reported = buildCostSummary({
  model: "gateway:test-model",
  usage: {
    inputTokens: 1200,
    outputTokens: 240,
    reasoningTokens: 60,
    totalTokens: 1500,
    cacheReadInputTokens: 400,
    providerReportedCost: 0.09,
    costUsd: 0.12,
  },
  messages: [{ role: "user" }, { role: "assistant" }, { role: "tool" }, { role: "assistant" }],
  toolResults: [{ ok: true }, { ok: true }, { ok: false }],
  startedAt: "2027-01-01T10:00:00.000Z",
  endedAt: "2027-01-01T10:00:02.500Z",
});

assert(reported.schema_version === "cost_summary_v1", "schema version missing");
assert(reported.duration_ms === 2500, `unexpected duration: ${String(reported.duration_ms)}`);
assert(reported.model_call_count === 2, `unexpected model call count: ${String(reported.model_call_count)}`);
assert(reported.tool_call_count === 3, `unexpected tool call count: ${String(reported.tool_call_count)}`);
assert(reported.tool_error_count === 1, `unexpected tool error count: ${String(reported.tool_error_count)}`);
assert(reported.usage_reported === true, "usage should be reported");
assert(reported.input_tokens === 1200, "input tokens mismatch");
assert(reported.output_tokens === 240, "output tokens mismatch");
assert(reported.reasoning_tokens === 60, "reasoning tokens mismatch");
assert(reported.total_tokens === 1500, "total tokens mismatch");
assert(reported.cache_read_input_tokens === 400, "cache read tokens mismatch");
assert(reported.provider_reported_cost_usd === 0.09, "provider reported cost mismatch");
assert(reported.cost_usd === 0.12, "priced cost mismatch");

const unknown = buildCostSummary({
  model: "gateway:test-model",
  toolResults: [{ ok: true }],
  startedAt: "2027-01-01T10:00:00.000Z",
  endedAt: "2027-01-01T10:00:01.000Z",
});
assert(unknown.usage_reported === false, "missing usage must be explicit");
assert(unknown.model_call_count === null, "missing messages must yield null model calls");
assert(unknown.input_tokens === null && unknown.total_tokens === null, "missing tokens must stay null");
assert(unknown.duration_ms === 1000, "duration mismatch when usage is missing");

console.log(JSON.stringify({ ok: true, checks: ["reported_usage", "unknown_usage", "durations", "tool_counts"] }, null, 2));
