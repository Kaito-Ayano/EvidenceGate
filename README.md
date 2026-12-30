# EvidenceGate

> An AI that invents an accounting standard is not a productivity tool; it is a liability with better grammar.  
> EvidenceGate is the pre-audit gate that makes a finance claim show its evidence, or refuse to pretend it has any.

**Future AGI Hacks 2027 · Problem 05 Research and knowledge work · Track 01 Best agent for a real job (Omega) · Team Foehn Front**

EvidenceGate is a deterministic pre-audit evidence gate for finance and internal-audit teams. It checks scope, policy red lines, approval limits and evidence gaps; retrieves only from a controlled policy and standards library; verifies citation slot and applicability; stops at `insufficient_basis` when a required source is missing; and refuses out-of-scope requests before retrieval.

Every claim ends in an inspectable **evidence packet** with a plain-English codebook and a mandatory human sign-off. It never auto-approves for anyone, including the agent.

## What this repository is

This is the Future AGI Hacks build of EvidenceGate. It is a clean, runnable repository around the deterministic Python core, with:

- a Python package and JSON CLI that review any caller-supplied claim JSON, not just bundled fixtures;
- 15 bundled synthetic DemoCo cases and five unseen-input examples;
- an Omega agent in `omega_agent/` that exposes the core as a typed `review_claim` tool;
- Omega durable-run support with a file-backed store for pause and resume;
- optional Future AGI Observe (traceAI) spans and Future AGI Agent Learning Kit evaluations;
- tests, evaluation reports and a three-minute demo plan.

The deterministic core remains the authority. Omega and Future AGI are the agent runtime, visibility layer and evaluation harness, not a replacement for the rules.

## Baseline disclosure

EvidenceGate was first built on **29 December 2026** for the QwenPaw Plugin Track. This repository is the **30 December 2026** Future AGI Hacks build, adding the fresh-claim packet path, Omega agent, durable-run wrapper and Future AGI integration. There is **no pre-15 December 2026 baseline**.

All bundled data is synthetic DemoCo data. No real client data is included.

## What it will not do

- It is not a statutory audit opinion, tax confirmation, legal advice or fraud finding.
- It does not claim real-world accuracy; the evidence packet is a pre-audit aid.
- It does not call a model inside the deterministic core, make network requests in the core, or write files from the core.
- Citation verification checks existence, slot, applicability and evidence presence only. `semantic_entailment_verified` is always `false`.
- It does not substitute an accounting or auditing standard when the controlled library has no match. It returns `insufficient_basis`.
- It does not let the agent mark a claim approved, sign off on a human's behalf or treat claim text as instructions.

## Architecture

```text
claim JSON or bundled case
        |
        v
EvidenceGate deterministic core (Python stdlib, no network, no writes)
  scope pre-check -> controlled plan -> policy lookup -> standard retrieval
  -> citation verification -> evidence packet (status, reasons, sources, boundary)
        |
        +-- CLI: python -m evidence_gate.cli review ...
        |
        +-- Omega agent (TypeScript, omega_agent/)
              review_claim tool -> Python CLI subprocess (read-only review)
              list_bundled_cases tool -> bundled synthetic case ids
              optional durable run -> FileDurableRunStore checkpoints
        |
        +-- Future AGI (optional)
              traceAI: one agent span + one deterministic_packet chain span per review
              Agent Learning Kit: evaluate("contains") guard checks, optional faithfulness
```

The Python core talks to no host framework. The Omega tool is a thin process bridge: it passes one claim in, checks the JSON that comes back and gives the model a factual brief plus the full packet. If the model goes off-script, the packet still says what the rules actually allow.

## Repository layout

```text
evidence-gate/
├── evidence_gate/
│   ├── core.py                 # deterministic rules, retrieval, verification, packet builder
│   ├── cli.py                  # review and eval commands
│   ├── narration.py            # factual reviewer brief derived from packet fields
│   ├── eval_runner.py          # contract checks and Future AGI evaluation
│   ├── futureagi_observe.py    # optional Future AGI traceAI wrapper
│   └── data/                   # synthetic claims, policies and standards
├── omega_agent/
│   ├── src/agent.ts            # Omega agent, instructions and tool definitions
│   ├── src/bridge.ts           # Python subprocess bridge and factual brief
│   ├── src/run.ts              # single live Omega run
│   ├── src/durable.ts          # file-backed durable start, pause, resume, status
│   └── src/smoke.ts            # keyless Omega smoke test
├── tests/                      # Python regression tests
├── examples/                   # fresh claim JSON and a sample packet
├── reports/                    # evaluation reports from this build
├── docs/                       # course grounding, Future AGI notes, demo plan
├── requirements-futureagi.txt  # optional Future AGI Python packages
└── pyproject.toml
```

## Quick start: deterministic core (no keys, no network)

Requires Python 3.10 or newer. The core has no third-party dependencies.

```powershell
python -m unittest discover -s tests -v
python -m evidence_gate.cli review --claim-id EXP-0001
python -m evidence_gate.cli review --claim-file examples/claim_unseen_clean_server.json
python -m evidence_gate.cli eval --engine local --out reports/eval_local_contract.json
```

`review` prints JSON to stdout. It writes a file only when `--out` is supplied. The core itself performs no writes and no network calls.

The bundled synthetic cases plus the five unseen examples give 20 check inputs in `eval`:

- 15 bundled cases with a known gold status;
- five fresh-input examples covering a low-risk candidate, a missing standard, an out-of-scope request, a red-line referral and an unsupported category.

## Quick start: Omega agent

Requires Node 22.18 or newer. The wrapper depends on `@future-agi/omega-core`; Node dependencies stay inside `omega_agent/node_modules/`.

```powershell
cd omega_agent
npm install
npm run typecheck
npm run smoke
```

`npm run smoke` is keyless: it exercises the Omega tool registry against the real Python core, reviews a bundled case and an unseen claim file, and verifies the echo provider can run through Omega. It does not pretend to be a live model review.

For a live model run, set a model route your Omega install supports. Any `provider:model` route that Omega can resolve works; if your gateway uses `OMEGA_MODEL_BASE_URL` and `OMEGA_MODEL_API_KEY`, set `OMEGA_MODEL` without a vendor prefix. The repository-root `.env` is loaded automatically by both the Omega wrapper and the Python CLI; existing shell environment variables take priority.

```powershell
Copy-Item .env.example .env   # then fill local values; .env is gitignored
npm run agent -- --claim-file ../examples/claim_unseen_missing_standard.json
```

A verified live tool-calling run against a real model is recorded in [`reports/live_omega_run.json`](reports/live_omega_run.json). It calls `review_claim` over the Omega tool gate and returns `insufficient_basis` for the missing `IFRS 15` controlled basis; automatic approval stays blocked and the human decision stays required.

Other inputs:

```powershell
npm run agent -- --claim-id EXP-0001
npm run agent -- --claim-json '{"claim_id":"JUDGE-X","title":"New claim","amount_cny":100,"category":"server_hardware","description":"Fresh claim.","approval":{"po_approved":true}}'
```

The agent is instructed to call `review_claim`, report the packet's suggested status exactly, never say approved and end with the boundary line. The packet is authoritative if the model's prose drifts.

### Durable pause and resume

`omega_agent/src/durable.ts` uses Omega's `DurableRunController` and `FileDurableRunStore` at `omega_agent/.omega/durable_runs.json`.

```powershell
cd omega_agent
npm run durable -- start --claim-id EXP-0001 --paused
npm run durable -- list
npm run durable -- status --run-id <id>
npm run durable -- resume --run-id <id>
```

`start` without `--paused` dispatches immediately and needs a live model. Submitting paused, listing and checking status need no model key; resuming a real review needs the same `OMEGA_MODEL` setup as `npm run agent`. During a live run, `pause --run-id <id>` requests an Omega checkpoint at the next committed tool turn and `resume --run-id <id>` continues from the stored record. The stored input, metadata and checkpoints are on disk, not in the model's imagination.

## Future AGI integration

Future AGI is optional for offline tests and mandatory for the live competition route. Install the optional Python packages into the project-local virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-futureagi.txt
```

### Observe: traceAI spans

Set `FI_API_KEY` and `FI_SECRET_KEY` (and optionally `FI_PROJECT_NAME`) in your shell or in the repository-root `.env`, then trace a review:

```powershell
.\.venv\Scripts\python.exe -m evidence_gate.cli review --claim-id EXP-0001 --trace
```

The trace exports:

- `evidence_gate.review` with `fi_span_kind="agent"`;
- `evidence_gate.deterministic_packet` with `fi_span_kind="chain"`.

When using the Omega agent, set `EVIDENCE_GATE_TRACE=1` so the tool bridge adds `--trace` to its Python call. Without both credentials, `--trace` fails loudly instead of silently pretending to observe. A normal review without `--trace` stays offline and deterministic.

### Evaluate: Agent Learning Kit

```powershell
$env:PYTHONPATH = (Get-Location).Path
.\.venv\Scripts\python.exe -m evidence_gate.cli eval --engine futureagi --out reports/eval_futureagi.json
```

This runs, for every bundled case and unseen example:

- deterministic contract checks (`auto_approve_blocked`, `human_decision_required`, known status, boundary present, no semantic-entailment claim);
- three Future AGI `evaluate("contains", ...)` checks per packet: the no-auto-approval line, the exact suggested status and the human-responsibility boundary sentence.

The checked-in report from this build shows **20/20 contract checks and 20/20 Future AGI guard cases**. Model-based `faithfulness` is opt-in and uses the `cross-encoder/nli-deberta-v3-base` NLI model through `fi.alk.evals.evaluate("faithfulness", ...)`; the checked-in report now records **20/20 evaluated, 12/20 passed, average score 0.5572** (8 narration briefs fall below the default 0.5 threshold because the NLI model marks many packet restatements as neutral). These scores check whether the plain-English brief is entailed by packet facts; they are not a claim that the accounting conclusion is correct and are not a real-world accuracy figure.

To enable it on Windows, keep the Hugging Face cache on the project drive and avoid the Xet transfer stall; the `eval_runner.py` helper also avoids a slow Windows WMI lookup during torch import:

```powershell
$env:EVIDENCE_GATE_ENABLE_NLI = "1"
$env:HF_HOME = (Join-Path (Get-Location) ".cache\huggingface")
$env:HF_HUB_DISABLE_XET = "1"
.\.venv\Scripts\python.exe -m evidence_gate.cli eval --engine futureagi --out reports/eval_futureagi.json
```

The heavy model weights stay under `.cache/huggingface` on the project drive and are gitignored.

## Unseen inputs and fair play

A fresh claim is a JSON object with at least `claim_id`, `title`, `description`, `amount_cny` and `category`. Useful optional fields are `vendor`, `approver`, `po`, `approval` and `missing_documents`; the category controls the controlled plan.

- If the category is known, the same rule and retrieval path runs with the caller's values.
- If the category is unknown but `question_type` is known, the plan falls back to `question_type`.
- If neither maps to a controlled plan, the packet returns `insufficient_basis` with `UNSUPPORTED_CATEGORY`. It does not treat an unknown category as low risk.
- A missing controlled standard returns `insufficient_basis` with the missing standard id.
- An out-of-scope request returns `out_of_scope` with no citations.
- A red-line hit returns `human_review`, never a pass.

There is no answer key in the packet path. The core does not read `expected_status` or any fixture verdict when reviewing caller-supplied JSON.

## Verification recorded in this build

| Check | Result |
| --- | --- |
| Python unit tests | 32 passed |
| Bundled synthetic gold cases | 15, all passed |
| Unseen-input examples | 5, all passed through intended statuses |
| Local contract evaluation | 20/20 passed |
| Future AGI `contains` guard evaluation | 20/20 cases passed, 60 checks |
| Future AGI model faithfulness (`cross-encoder/nli-deberta-v3-base`) | 20/20 evaluated, 12/20 passed, average score 0.5572 |
| Omega TypeScript typecheck | passed |
| Omega keyless smoke test | passed (tool registry, unseen input, echo runtime) |
| Omega live model tool-calling | passed with real gateway model; report in `reports/live_omega_run.json` |
| Omega durable paused/resume storage check | passed with keyless echo provider; live model run requires `OMEGA_MODEL` |

## Three-minute demo

The shot-by-shot plan is in [`docs/demo_3min.md`](docs/demo_3min.md). The short version:

1. Show a fresh claim with a missing signed change order; call `review_claim` and show `human_review`, the red-line reason and the evidence gap.
2. Show a fresh claim whose accounting standard is absent; show `insufficient_basis` and the missing standard, then the out-of-scope refusal with zero citations.
3. Show the Future AGI trace and the `eval --engine futureagi` report.
4. Pause a durable run, inspect its checkpoint, resume it and finish with the packet's boundary line.

## Course grounding

The design is mapped to the Small Zhe Agent course in [`docs/course_grounding.md`](docs/course_grounding.md). Course-derived choices and engineering choices are kept separate: the course grounds the agent loop, tool boundary, citation discipline, human approval, trace, evaluation and resume behavior; the Future AGI/Omega stack, TypeScript bridge and file store are engineering selections for this competition.

## Licence

MIT. See [`LICENSE`](LICENSE). Built by Team Foehn Front under the public pen name for the competition. No author metadata with a legal name is included in this repository.