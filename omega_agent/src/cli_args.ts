import fs from "node:fs";
import path from "node:path";
import type { ReviewInput } from "./bridge.ts";

export function parseReviewArgs(argv: string[]): ReviewInput {
  const input: ReviewInput = {};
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

export function claimDisplayId(input: ReviewInput): string {
  if (input.claim_id) return input.claim_id;
  const fromJson = (raw: string): string | undefined => {
    try {
      const parsed = JSON.parse(raw) as Record<string, unknown>;
      const claim = parsed.claim && typeof parsed.claim === "object" ? (parsed.claim as Record<string, unknown>) : parsed;
      const id = claim.claim_id ?? parsed.claim_id;
      return typeof id === "string" && id ? id : undefined;
    } catch {
      return undefined;
    }
  };
  if (input.claim_file) {
    try {
      return fromJson(fs.readFileSync(input.claim_file, "utf8")) ?? "unseen";
    } catch {
      return "unseen";
    }
  }
  if (input.claim_json) return fromJson(input.claim_json) ?? "unseen";
  return "unseen";
}

export function splitOptions(
  argv: string[],
  valueFlags: string[],
  booleanFlags: string[] = [],
): { options: Record<string, string | boolean>; rest: string[] } {
  const options: Record<string, string | boolean> = {};
  const rest: string[] = [];
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (valueFlags.includes(arg)) {
      const next = argv[i + 1];
      if (!next) {
        throw new Error(`Missing value for ${arg}`);
      }
      options[arg.replace(/^--/, "")] = next;
      i += 1;
    } else if (booleanFlags.includes(arg)) {
      options[arg.replace(/^--/, "")] = true;
    } else {
      rest.push(arg);
    }
  }
  return { options, rest };
}