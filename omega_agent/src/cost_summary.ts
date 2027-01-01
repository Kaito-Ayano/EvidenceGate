export interface UsageLike {
  readonly inputTokens?: number;
  readonly outputTokens?: number;
  readonly reasoningTokens?: number;
  readonly totalTokens?: number;
  readonly cacheReadInputTokens?: number;
  readonly cacheWriteInputTokens?: number;
  readonly providerReportedCost?: number;
  readonly costUsd?: number;
}

export interface MessageLike {
  readonly role?: string;
}

export interface ToolResultLike {
  readonly ok?: boolean;
}

export interface CostSummaryInput {
  readonly model: string;
  readonly usage?: UsageLike;
  readonly messages?: readonly MessageLike[];
  readonly toolResults?: readonly ToolResultLike[];
  readonly startedAt?: Date | string | number;
  readonly endedAt?: Date | string | number;
}

export interface CostSummary {
  readonly schema_version: "cost_summary_v1";
  readonly model: string;
  readonly duration_ms: number | null;
  readonly model_call_count: number | null;
  readonly tool_call_count: number;
  readonly tool_error_count: number;
  readonly usage_reported: boolean;
  readonly input_tokens: number | null;
  readonly output_tokens: number | null;
  readonly reasoning_tokens: number | null;
  readonly total_tokens: number | null;
  readonly cache_read_input_tokens: number | null;
  readonly provider_reported_cost_usd: number | null;
  readonly cost_usd: number | null;
  readonly basis: {
    readonly duration: "run startedAt to endedAt; null when a live start time is absent";
    readonly model_call_count: "assistant messages in RunOutput.messages; null when messages are absent";
    readonly tokens: "Omega RunOutput.usage; null when the provider did not report a field";
  };
}

function toMillis(value: Date | string | number | undefined): number | null {
  if (value === undefined) return null;
  const millis = value instanceof Date ? value.getTime() : new Date(value).getTime();
  return Number.isFinite(millis) ? millis : null;
}

function numberOf(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/**
 * Build a request-level cost and effort observation without inventing usage the
 * provider did not report. This is an observation aid, not a billing ledger.
 */
export function buildCostSummary(input: CostSummaryInput): CostSummary {
  const started = toMillis(input.startedAt);
  const ended = toMillis(input.endedAt);
  const duration = started !== null && ended !== null && ended >= started ? ended - started : null;
  const messages = input.messages;
  const tools = input.toolResults ?? [];
  const usage = input.usage;
  const usageReported = Boolean(usage && Object.keys(usage).length > 0);
  return {
    schema_version: "cost_summary_v1",
    model: input.model || "unknown",
    duration_ms: duration,
    model_call_count: messages
      ? messages.filter((message) => message.role === "assistant").length
      : null,
    tool_call_count: tools.length,
    tool_error_count: tools.filter((row) => row.ok === false).length,
    usage_reported: usageReported,
    input_tokens: numberOf(usage?.inputTokens),
    output_tokens: numberOf(usage?.outputTokens),
    reasoning_tokens: numberOf(usage?.reasoningTokens),
    total_tokens: numberOf(usage?.totalTokens),
    cache_read_input_tokens: numberOf(usage?.cacheReadInputTokens),
    provider_reported_cost_usd: numberOf(usage?.providerReportedCost),
    cost_usd: numberOf(usage?.costUsd),
    basis: {
      duration: "run startedAt to endedAt; null when a live start time is absent",
      model_call_count: "assistant messages in RunOutput.messages; null when messages are absent",
      tokens: "Omega RunOutput.usage; null when the provider did not report a field",
    },
  };
}
