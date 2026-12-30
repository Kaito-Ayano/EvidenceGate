# Three-minute demo plan

**Read-ready narration:** [`docs/demo_voiceover.md`](demo_voiceover.md).

**Goal:** show one real job, one deterministic gate and one visible Future AGI loop without turning the video into a product tour. The tone is dry British English with a bit of bite; the content is factual.

## Pre-flight (before recording)

- Start in the repository root (`evidence-gate`) with a clean terminal.
- Python tests have passed: `python -m unittest discover -s tests -v`.
- Omega smoke has passed: `cd omega_agent; npm run smoke; npm run typecheck`.
- A live `OMEGA_MODEL` route is set if the run is meant to show a model. Do not record a model run with the `echo` provider and imply it was a real review; `echo` is for runtime smoke only.
- `FI_API_KEY` and `FI_SECRET_KEY` are set if the Future AGI trace is meant to appear in the dashboard. Never show the keys.
- Close anything with a real name, email, token or private file. Use only the synthetic `DemoCo` cases and the unseen examples.

## 0:00–0:25 — Problem, not preamble

**On screen:** README opening paragraph or a title slide: `EvidenceGate — pre-audit gate`.

**Say:**

> A finance agent that invents an accounting standard is not a productivity tool. It is a liability with better grammar. EvidenceGate reviews a finance claim before anyone signs it: it checks scope, policy red lines, approval limits and evidence gaps, and if a required standard is missing, it refuses to pretend otherwise.

## 0:25–1:05 — Fresh claim with a missing change order

**On screen:** terminal.

```powershell
python -m evidence_gate.cli review --claim-file examples/claim_unseen_clean_server.json
```

Then show the red-line example instead if the aim is to demonstrate a refusal; or start with `claim_unseen_redline.json` to show `human_review` immediately. A brisk sequence works:

```powershell
python -m evidence_gate.cli review --claim-file examples/claim_unseen_redline.json
```

**Point at:** `suggested_status: "human_review"`, `auto_approve_blocked: true`, the red-line reason and the requirement for human sign-off.

**Say:**

> This is a fresh claim, not a fixture lookup. The gate finds a red-line policy hit and stops. It does not call an LLM, it does not ask the web, and it does not mark anything approved. A human gets a packet, not a verdict.

## 1:05–1:40 — Missing standard and out-of-scope refusal

**On screen:** terminal.

```powershell
python -m evidence_gate.cli review --claim-file examples/claim_unseen_missing_standard.json
python -m evidence_gate.cli review --claim-file examples/claim_unseen_out_of_scope.json
```

**Point at:** `insufficient_basis` with `missing_standards: ["IFRS 15"]`; then `out_of_scope` and zero citations.

**Say:**

> Missing evidence is not a creative writing prompt. If IFRS 15 is not in the controlled library, the status is `insufficient_basis` and the missing standard is named. If the request is out of scope, it gets refused before retrieval. No citations, no theatre.

## 1:40–2:25 — Omega agent, Future AGI trace and evaluation

**On screen:** Omega run, then Future AGI dashboard or evaluation report.

```powershell
cd omega_agent
npm run agent -- --claim-file ../examples/claim_unseen_clean_server.json
```

If the dashboard is available, open the trace from this run and show the agent span plus the `deterministic_packet` chain span. Then show:

```powershell
cd ..
python -m evidence_gate.cli eval --engine futureagi --out reports/eval_futureagi.json
```

**Say:**

> Omega supplies the agent loop and the tool call. Future AGI's traceAI shows the review as an agent span and the deterministic packet as a chain span. Agent Learning Kit runs `contains` guard checks across all twenty inputs: twenty of twenty cases, sixty checks. This is a guard check on the packet contract, not a claim of real-world accuracy. The optional NLI faithfulness diagnostic stays in the repository for transparency; it measures whether the plain-English brief is entailed by packet facts, not whether the accounting conclusion is correct.

## 2:25–2:55 — Durable pause and resume

**On screen:** `omega_agent` terminal.

```powershell
npm run durable -- start --claim-file ../examples/claim_unseen_clean_server.json --paused
npm run durable -- list
npm run durable -- status --run-id <id>
npm run durable -- resume --run-id <id>
```

Use a real model for `resume` if the recording claims a live run. If only the storage path is being shown, say plainly that it is a keyless storage demonstration and do not imply a model resumed a live review.

**Point at:** the run id, stored checkpoint and final status after resume.

**Say:**

> Track 01 asks for a real job that can be paused and resumed. This is not a model's short-term memory. The input and checkpoints live in the file-backed durable store, so another process can inspect the run and continue from what was actually saved.

## 2:55–3:00 — Boundary line

**On screen:** the packet footer or README boundary paragraph.

**Say:**

> EvidenceGate is a pre-audit aid, not an audit opinion, tax advice, legal advice or a fraud finding. It makes the claim show its evidence, or it says it cannot. That is the point.

## Do not do in the demo

- Do not show real personal names, real client data, API keys, browser profiles or private messages.
- Do not call a synthetic result an accuracy rate.
- Do not lead with the optional NLI faithfulness score; lead with the deterministic hard gates and the 20/20 `contains` guard result. The NLI diagnostic and its limits belong in the README for transparency.
- Do not claim the Future AGI dashboard shows a trace unless you opened it and verified it.
- Do not show a real-name commit identity; the repository uses the public pen name only.