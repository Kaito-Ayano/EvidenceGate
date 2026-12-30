import { execFile } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);
export const REPO_ROOT = path.resolve(fileURLToPath(new URL("../../", import.meta.url)));

export interface ReviewInput {
  claim_id?: string;
  claim_file?: string;
  claim_json?: string;
  case_type?: "claim" | "audit_procedure" | "request";
}

export interface EvidencePacket {
  ok: true;
  claim_id: string;
  title: string;
  category: string;
  case_type: string;
  scope: string;
  suggested_status: string;
  auto_approve_blocked: boolean;
  human_decision_required: boolean;
  redline: boolean;
  redline_codes: string[];
  evidence_gaps: string[];
  policy_exception: boolean;
  excess_cny: number;
  accounting_standards: string[];
  auditing_standards: string[];
  policy_ids: string[];
  reasons: Array<{ code: string; message: string; [key: string]: unknown }>;
  missing_standards?: string[];
  boundary: string;
  [key: string]: unknown;
}

function resolvePython(): string {
  if (process.env.EVIDENCE_GATE_PYTHON) {
    return process.env.EVIDENCE_GATE_PYTHON;
  }
  const venvPython =
    process.platform === "win32"
      ? path.join(REPO_ROOT, ".venv", "Scripts", "python.exe")
      : path.join(REPO_ROOT, ".venv", "bin", "python");
  if (existsSync(venvPython)) {
    return venvPython;
  }
  return process.platform === "win32" ? "python" : "python3";
}

function envForPython(): NodeJS.ProcessEnv {
  const current = process.env.PYTHONPATH ? `${path.delimiter}${process.env.PYTHONPATH}` : "";
  return {
    ...process.env,
    PYTHONPATH: `${REPO_ROOT}${current}`,
    PYTHONIOENCODING: "utf-8",
  };
}

export async function reviewClaim(input: ReviewInput): Promise<EvidencePacket> {
  const sources = [input.claim_id, input.claim_file, input.claim_json].filter(Boolean);
  if (sources.length !== 1) {
    throw new Error("Provide exactly one of claim_id, claim_file or claim_json.");
  }
  const args = ["-m", "evidence_gate.cli", "review"];
  if (input.claim_id) {
    args.push("--claim-id", input.claim_id);
  }
  if (input.claim_file) {
    const absolutePath = path.isAbsolute(input.claim_file)
      ? input.claim_file
      : path.resolve(REPO_ROOT, input.claim_file);
    args.push("--claim-file", absolutePath);
  }
  if (input.claim_json) {
    args.push("--claim-json", input.claim_json);
  }
  if (input.case_type) {
    args.push("--case-type", input.case_type);
  }
  if (process.env.EVIDENCE_GATE_TRACE === "1") {
    args.push("--trace");
  }

  try {
    const { stdout, stderr } = await execFileAsync(resolvePython(), args, {
      cwd: REPO_ROOT,
      env: envForPython(),
      maxBuffer: 16 * 1024 * 1024,
    });
    if (stderr.trim()) {
      process.stderr.write(stderr);
    }
    return JSON.parse(stdout) as EvidencePacket;
  } catch (error) {
    const err = error as Error & { stderr?: string; stdout?: string };
    const detail = (err.stderr || err.stdout || err.message || "unknown subprocess error").trim();
    throw new Error(`EvidenceGate core failed: ${detail}`);
  }
}

export function listBundledCases(): Array<{
  id: string;
  claim_id: string;
  title: string;
  category: string;
  case_type: string;
}> {
  const dataPath = path.join(REPO_ROOT, "evidence_gate", "data", "claims.json");
  const raw = JSON.parse(readFileSync(dataPath, "utf-8")) as {
    cases: Array<{
      id: string;
      case_type?: string;
      claim: { claim_id: string; title: string; category: string };
    }>;
  };
  return raw.cases.map((item) => ({
    id: item.id,
    claim_id: item.claim.claim_id,
    title: item.claim.title,
    category: item.claim.category,
    case_type: item.case_type ?? "claim",
  }));
}

function joinValues(value: unknown): string {
  if (!Array.isArray(value) || value.length === 0) {
    return "none";
  }
  return value.map(String).join(", ");
}

export function packetBrief(packet: EvidencePacket): string {
  const reasons = (packet.reasons ?? [])
    .map((reason) => `${reason.code}: ${reason.message}`)
    .join("; ") || "none recorded";
  return [
    `Pre-audit evidence packet for ${packet.claim_id}: ${packet.title}.`,
    `Suggested status: ${packet.suggested_status}. Automatic approval is blocked; a human decision is required.`,
    `Scope: ${packet.scope}. Red-line flag: ${packet.redline}. Evidence gaps: ${joinValues(packet.evidence_gaps)}. Policy exception: ${packet.policy_exception}.`,
    `Controlled sources: accounting ${joinValues(packet.accounting_standards)}; auditing ${joinValues(packet.auditing_standards)}; policies ${joinValues(packet.policy_ids)}.`,
    `Reasons: ${reasons}.`,
    `Boundary: ${packet.boundary}`,
  ].join("\n");
}

export function toolPayload(packet: EvidencePacket): {
  ok: true;
  claim_id: string;
  suggested_status: string;
  brief: string;
  packet: EvidencePacket;
} {
  return {
    ok: true,
    claim_id: packet.claim_id,
    suggested_status: packet.suggested_status,
    brief: packetBrief(packet),
    packet,
  };
}