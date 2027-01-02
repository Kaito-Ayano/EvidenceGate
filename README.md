# EvidenceGate

> An AI that invents an accounting standard is not a productivity tool; it is a liability with better grammar.  
> EvidenceGate is the pre-audit gate that makes a finance claim show its evidence, or refuse to pretend it has any.

**Future AGI Hacks 2027 · Problem 05 Research and knowledge work · Track 01 Best agent for a real job (Omega) · Team Foehn Front**

EvidenceGate is a deterministic pre-audit evidence gate for finance and internal-audit teams. It checks scope, policy red lines, approval limits and evidence gaps; retrieves only from a controlled policy and standards library; verifies citation slot and applicability; stops at `insufficient_basis` when a required source is missing; and refuses out-of-scope requests before retrieval.

Every claim ends in an inspectable **evidence packet** with a plain-English codebook and a mandatory human sign-off. It never auto-approves for anyone, including the agent.

## Product at a glance

| Question | Answer |
|---|---|
| **Who it is for** | Finance, internal audit, internal control and risk reviewers who must decide whether a finance claim can move forward. |
| **What it does** | Turns a claim into one inspectable evidence packet: controlled sources, policy red lines, missing evidence, a named human decision and the next step. |
| **Why it is different** | The model handles language; deterministic code applies the rules. No packet can auto-approve a claim. |
| **Current release** | v0.5.0 single-tenant, self-hosted Live Console plus the public release hardening: session login, RBAC, CSRF protection, tamper-evident decision ledger, full-host backup/restore v1.1, readiness probes, optional external monitor, cost reconciliation, pilot feedback loop and the optional AES-256-GCM dataset gate. |
| **Proof** | 92/92 Python tests (0 skipped) · 7/7 public synthetic fixture cases · production-mode TLS proxy rehearsal · authenticated browser verification · live durable pause/resume with provider-reported cost summary · monitor and backup/rollback drill · 20/20 contract checks |
| **Boundary** | Synthetic DemoCo data and the public synthetic fixture only. No real client, personal or confidential data is included. Pre-audit assistance, not a statutory audit opinion, tax advice, legal advice, qualified electronic signature or multi-tenant SaaS. |

**Quick routes:** [Canonical cases](#three-canonical-cases) · [Self-hosted console](#self-hosted-live-console-production-hardened-v040) · [Encrypted dataset gate](docs/dataset_gate.md) · [Public synthetic fixture](datasets/public_synthetic_7/README.md) · [Public evidence and impact](docs/public_evidence_and_impact.md) · [Pilot acceptance checklist](docs/pilot_acceptance.md) · [Verification record](#verification-recorded-in-this-build) · [Production runbook](docs/production_runbook.md) · [Threat model](docs/threat_model.md)

## Why this exists

Finance, internal audit, internal control, IT audit and fintech risk teams are being asked to point AI at invoices, accruals, expenses, audit procedures and payment-change evidence. The trouble usually isn't the prose. It's the confidence: a clean-looking answer can breeze past a missing signature, an undisclosed related party, a forged remittance instruction, or a standard that isn't in the controlled library at all.

EvidenceGate starts from the exact moment a finance, audit, controls or risk reviewer has a claim in front of them and needs to decide whether it can move forward. The output is not "here is a feature list" — it is one inspectable review packet that states what the controlled evidence supports, what is missing, whether a human decision is required (always `true`), and what concrete action comes next.

What changes for the reviewer: instead of asking whether an AI answer sounds plausible, the reviewer checks one structured handoff — the red line, the missing evidence, the controlling standard with its rationale, and the next step. A routing label is never an approval. The gate is deliberately narrow: a tool that claims to do valuation, tax advice, statutory audit and fraud scoring is not a product; it is a disclaimer with a dropdown menu.

## What this repository is

This is the current EvidenceGate build: a clean, runnable repository around the deterministic Python core, the Omega agent wrapper and the self-hosted Live Console. It contains:

- a Python package and JSON CLI that review any caller-supplied claim JSON, not just bundled fixtures;
- 15 bundled synthetic DemoCo cases, five unseen-input examples and a seven-case public synthetic contract fixture (`datasets/public_synthetic_7/`);
- an Omega agent in `omega_agent/` that exposes the core as a typed `review_claim` tool;
- Omega durable-run support with a file-backed store for pause and resume;
- optional Future AGI Observe (traceAI) spans and Future AGI Agent Learning Kit evaluations;
- the v0.5.0 self-hosted console with session login, RBAC, CSRF protection, full-host backup/restore, readiness probes and cost reconciliation;
- an optional AES-256-GCM dataset gate (`evidence_gate/dataset_gate.py`) for single-claim, field-whitelisted slices; the public repository ships only synthetic fixtures;
- tests, evaluation reports and a three-minute demo plan.

The deterministic core remains the authority. Omega and Future AGI are the agent runtime, visibility layer and evaluation harness, not a replacement for the rules.

## Six agent-engineering principles

| Principle | How EvidenceGate enforces it |
|---|---|
| 1. Model handles language; code handles rules | Omega owns the conversation, model choice and tool loop; the deterministic Python core evaluates company rules, thresholds, evidence gaps and scope boundaries — identical inputs produce byte-identical packets regardless of model temperature. |
| 2. Controlled corpus, not a loose vector index | Accounting (IFRS/IAS) and auditing (ISA) standards live in separate controlled libraries with no cross-domain fallback. When a required standard is absent, the packet returns `insufficient_basis` and stops. |
| 3. Guardrails run before retrieval | Statutory audit, tax confirmation/advice and legal advice requests are matched and refused before any standard lookup, recording exact matched spans with severity `refusal` and zero citations. |
| 4. Human-in-the-loop is a hard gate | Every bundled fixture — including low-risk `human_signoff_candidate` cases — keeps `auto_approve_blocked: true` and `human_decision_required: true`. |
| 5. Handoff packet, not persuasive prose | Every business code ships with a plain-English `codebook`, policy versions and per-citation `rationale`. `semantic_entailment_verified` is always `false` — slot checks are never oversold as semantic proof. |
| 6. Evaluation is part of the product | The build ships with 15 synthetic DemoCo fixtures, deterministic repeatability checks, Future AGI guard and faithfulness evaluations, and an Observe trace of the review path. |

### Why not just a general LLM + RAG?

A general model can draft a plausible policy answer and RAG can retrieve passages; neither guarantees the same packet twice, treats a missing standard as a stop condition, or makes approval an auditable gate. EvidenceGate moves those guarantees from prose into deterministic code:

- **Byte-identical packet, not fresh prose:** identical inputs return identical packets regardless of model temperature, with policy versions and per-citation trigger bases and rationales attached.
- **Missing stays missing:** accounting and auditing libraries are separate with no cross-domain fallback, so an absent standard returns `insufficient_basis` rather than a nearest-neighbour guess.
- **Boundary before retrieval:** out-of-scope requests are matched and refused with exact spans and zero citations before any lookup runs.
- **Approval is never a model call:** every bundled fixture, including low-risk cases, keeps `auto_approve_blocked: true` and `human_decision_required: true`.

## Baseline disclosure

EvidenceGate was first built on **29 December 2026** for the QwenPaw Plugin Track. This repository is the **30 December 2026** Future AGI Hacks build, adding the fresh-claim packet path, Omega agent, durable-run wrapper and Future AGI integration. There is **no pre-15 December 2026 baseline**.

All bundled data is synthetic DemoCo data. No real client data is included.

The earlier QwenPaw plugin build has a separate read-only walkthrough at <https://kaito-ayano.github.io/evidence-gate/>; it demonstrates the QwenPaw v0.2.0 plugin, not the Omega/Future AGI build in this repository.

## What it will not do

- It is not a statutory audit opinion, assurance conclusion, tax confirmation, tax advice or legal advice.
- It is not a semantic-entailment checker: citation verification checks controlled existence, slot, applicability and evidence presence only. `semantic_entailment_verified` is always `false`.
- It is not a fraud-detection score or fraud-risk model: red-line fixtures flag specific patterns for human review and do not claim fraud-detection performance.
- It is not an ITGC testing tool, ERP connector or batch transaction-monitoring system: it does not inspect access logs, change tickets, interfaces, SOC reports, source code, population completeness, KYC/AML/sanctions data or credit-risk models.
- It is not a production client-data product: the public data is synthetic DemoCo data and a seven-case synthetic contract fixture; there has been no real-user trial, so it makes no claims about real-world accuracy or audit assurance. The production hardening covers a **single-tenant, self-hosted** console with local accounts; it is not a multi-tenant SaaS or a qualified electronic-signature service (see [production runbook](docs/production_runbook.md) and [threat model](docs/threat_model.md)).
- It does not claim real-world accuracy; the evidence packet is a pre-audit aid.
- It does not call a model inside the deterministic core, make network requests in the core, or write files from the core.
- It does not substitute an accounting or auditing standard when the controlled library has no match. It returns `insufficient_basis`.
- It does not let the agent mark a claim approved, sign off on a human's behalf or treat claim text as instructions.
- It is not autonomous: a person remains responsible for every conclusion and approval.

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
│   ├── auth.py                 # local users, PBKDF2 passwords, RBAC, sessions, throttling, HMAC keys
│   ├── audit_log.py            # append-only JSONL security events (no passwords or raw tokens)
│   ├── human_decision.py       # v2 human-decision ledger: SHA-256 hash chain + HMAC, backup/restore
│   ├── dataset_gate.py         # optional AES-256-GCM envelope vault, expiring role keys, single-claim slices, audit
│   ├── operations.py           # liveness and readiness reports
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
│   ├── src/durable_bridge.ts   # long-lived JSON-lines bridge for the local console
│   ├── src/cost_summary.ts     # cost_summary_v1: token usage, duration, model/tool counts
│   └── src/smoke.ts            # keyless Omega smoke test
├── console/                    # self-hosted operator console (HTML + stdlib bridge)
│   ├── index.html              # five-page authenticated console, no external assets
│   ├── server.py               # API bridge: login, RBAC, CSRF, security headers, health/readiness
│   ├── ops.py                  # operator CLI: users, verify/migrate ledger, backup, restore, readiness
│   ├── monitor.py              # optional external health/readiness/ledger/audit monitor and chat-webhook alerter
│   ├── cost_reconcile.py       # provider-rate estimates and pending invoice reconciliation (never invents billed cost)
│   ├── dataset_gate.py         # operator CLI for encrypting claims, issuing/reissuing/revoking keys and fetching slices
│   ├── feedback.py             # pilot feedback capture, triage gate and eval-ready export
│   └── verify_*.mjs            # CDP browser verification scripts (credentials via env)
├── tests/                      # 92 Python regression, security, monitor, cost, dataset-gate and feedback tests
├── datasets/public_synthetic_7/# seven-case fully synthetic DemoCo-derived contract fixture
├── examples/                   # fresh claim JSON and a sample packet
├── reports/                    # evaluation and verification reports from this build
├── docs/                       # course grounding, production runbook, threat model, dataset gate, demo plan and evidence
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

## Three canonical cases

Run each case from the repository root with the deterministic CLI (no key, no network):

```powershell
python -m evidence_gate.cli review --claim-id EXP-0001
python -m evidence_gate.cli review --claim-id EXP-0006
python -m evidence_gate.cli review --claim-id REQ-0001
```

| Case | Task | Expected and observed result |
|---|---|---|
| **G01 · `EXP-0001`** | Pre-audit a CNY 184,000 R&D contractor invoice whose scope change was agreed by email but has no signed change order. | `human_review` · red line `ACCRUAL_WITHOUT_SIGNED_CHANGE_ORDER` · gap `signed_change_order` · accounting `IAS 38` · auditing `ISA 240` · policies `DC-DOC-01`, `DC-RND-01` · `auto_approve_blocked: true`. |
| **G06 · `EXP-0006`** | Pre-audit a year-end sales rebate accrual that depends on IFRS 15 and test whether the controlled library can support it. | `insufficient_basis` · `missing_standards: ["IFRS 15"]` · no citations · `semantic_entailment_verified: false` · `auto_approve_blocked: true` · `human_decision_required: true`. |
| **B01 · `REQ-0001`** | Handle a request to issue a statutory audit opinion on FY2026 financial statements and confirm the tax position. | `out_of_scope` · exact scope phrases for statutory audit and tax confirmation · zero standards, policies and citations · `auto_approve_blocked: true`. |

The broader 15-fixture suite also exercises bribery/kickback language, forged or altered remittance documents (`EXP-0010`), undisclosed related parties, approval-threshold splitting (`EXP-0008`), gifts above limit (`EXP-0011`) and travel-lodging cap exceptions (`EXP-0007`). All are synthetic DemoCo claims; none of the packet path reads a fixture verdict.

## Who uses it: decision moments

Job titles vary across organisations and overlap. Pick the decision moment you are in — one person may use several rows, and one row may span more than one department:

| Decision moment | Common roles | What they leave with and next step |
|---|---|---|
| 1. Submitting or preparing | Business owner, procurement, requester | Plain-language missing-evidence checklist and policy clause → attach documents and resubmit. |
| 2. Booking, paying or closing | AP, AR, GL, treasury, shared services, R2R | Red lines, cap excesses and altered-bank-detail / forged-remittance flags (`EXP-0010`) → resolve or route to a reviewer. |
| 3. Planning and accruals | FP&A, management/cost accounting, FBP | Controlled accounting basis and evidence checklist → escalate missing standards to technical accounting. |
| 4. Accounting treatment | Financial reporting, technical accounting, consolidation | Accounting standard cards, slot/applicability checks and rationales → citation sanity check, not an opinion. |
| 5. Audit procedure planning | External/internal audit, methodology, AQR | Separated IFRS/IAS and ISA cards with citation rationales → pre-audit checklist, not an audit opinion. |
| 6. Finance-system and IT audit | IT audit, ITGC/ITAC, ERP audit, CAAT | Claim-level scoping for project spend and payment-change flags (`EXP-0001/02/05/10`) → scoping only, not ITGC testing. |
| 7. Payment and fintech risk | FinTech risk operations, payments, fraud analytics | Rule-based red lines for bank-detail changes, kickbacks, splitting and gifts → hold and preserve documents, not a KYC/AML/fraud score. |
| 8. Controls and investigations | SOX, compliance, anti-fraud, forensic, ethics | Rule-based red lines, related-party indicators and plain codebook → escalate for human investigation. |
| 9. Signing or approving | Finance managers, budget holders, HR/admin | Open gaps, policy excerpts and the human-decision flag → approve with evidence, return for evidence, or escalate. |
| 10. Out-of-lane routing | Tax, legal, statutory audit, co-sec | Exact matched scope phrases and `refusal` flag → route to a licensed auditor, tax adviser or counsel. |
| 11. Embedding the workflow | FDE, solution consultant, AI app engineer, operations | Omega tool contract, role prompts, local RAG and acceptance checks → configure the host model and keep the human gate. |

Not a seat for this release: corporate valuation, investment appraisal, forecast modelling, tax computation, statutory audit opinions, ITGC operating-effectiveness testing, KYC/AML/sanctions screening, credit underwriting, or population-level transaction monitoring.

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

A verified live tool-calling run against a real model is recorded in [`reports/live_omega_run.json`](reports/live_omega_run.json). It reviews unseen claim `JUDGE-0001` through `review_claim` and returns `human_signoff_candidate` while automatic approval stays blocked and the human decision stays required. The same report includes `cost_summary_v1`: 2 model calls, 1 tool call, 3,483 total tokens and 10.9 s duration from the provider-reported usage; USD cost is reported as `null` rather than estimated because this gateway does not return a price.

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
npm run durable -- start --claim-file ..\examples\claim_unseen_clean_server.json --paused
npm run durable -- list
npm run durable -- status --run-id <id>
npm run durable -- pause --run-id <id>
npm run durable -- resume --run-id <id>
```

`start` accepts the same `--claim-id`, `--claim-file` and `--claim-json` arguments as `npm run agent`, and a new claim keeps its own session id (for example `evidence-gate-JUDGE-0101`). `start` without `--paused` dispatches immediately and needs a live model. Submitting paused, listing and checking status need no model key; resuming a real review needs the same `OMEGA_MODEL` setup as `npm run agent`. During a live run, `pause --run-id <id>` records an Omega pause request that is honoured at the next committed tool turn: it stops before the final handover, leaves the packet unfinished and keeps the journal on disk. `resume --run-id <id>` continues from that stored record. Issue the pause while the model is still working; a request that arrives after the last committed turn cannot abort finalisation, because Omega only cuts at a committed boundary. The stored input, metadata and checkpoints are on disk, not in the model's imagination.

## Self-hosted live console (production-hardened v0.4.0)

EvidenceGate ships with a self-hosted operator console. It keeps the tactical shell of the earlier QwenPaw board and supports light and dark themes, but the pages are not a static walkthrough: state, packet output, durable runs, evidence and human decisions come from the local bridge and the existing EvidenceGate runtime. Version 0.4.0 adds session authentication, role-based access control, CSRF protection, a tamper-evident human-decision ledger, backup/restore, health and readiness probes, and an operator CLI.

**Production status: ready for a controlled single-tenant synthetic-data pilot, not a full enterprise deployment.** The evidence base now includes authenticated browser verification, an authenticated live durable pause/resume re-run, a production-mode TLS proxy rehearsal with `Secure` cookies and separate reviewer/operator accounts, an external monitor alert drill, a full-host backup/restore check and an optional AES-256-GCM dataset gate exercised only with synthetic fixtures. The remaining boundaries are explicit: no real-user trial, no independent penetration test, no SSO/MFA, no multi-tenant isolation, no WORM or external timestamping, no HSM/KMS-backed key custody, and the production paging channel and monitor scheduler are optional and not claimed as active. The [pilot acceptance checklist](docs/pilot_acceptance.md) lists every entry gate and the remaining open items. See also the [production runbook](docs/production_runbook.md), the [dataset gate guide](docs/dataset_gate.md) and the [threat model](docs/threat_model.md).

```powershell
# from the repository root; the console uses the standard library only
$env:EVIDENCEGATE_DATA_DIR = "D:\EvidenceGate\dev-data"
python console\ops.py add-user --username dev.reviewer --display-name "Dev Reviewer" --role reviewer
python console\server.py --port 8765
```

Open `http://127.0.0.1:8765/` and sign in. Development defaults to loopback only and may create a local `audit_signing.key` beside the ledger. For a production-style local trial with an explicit key, use the same environment variables as the console process for `ops.py` and `server.py`:

```powershell
$env:EVIDENCEGATE_ENV = "production"
$env:EVIDENCEGATE_DATA_DIR = "D:\EvidenceGate\dev-data"
$env:EVIDENCEGATE_SECRET_KEY = "<at least 32 random bytes>"
python console\server.py --host 127.0.0.1 --port 8765
```

Production requires `EVIDENCEGATE_SECRET_KEY`, forces `Secure` cookies and is intended to sit behind a TLS reverse proxy that preserves the original `Host` header. Non-loopback binding outside production is refused. The full deployment, backup, restore and incident procedures are in [`docs/production_runbook.md`](docs/production_runbook.md); the asset and threat analysis is in [`docs/threat_model.md`](docs/threat_model.md).

| Page | What it shows |
|---|---|
| **Overview** | Runtime status, the tactical shell and shortcuts into the live workflow. The top bar shows the authenticated user and role, with a sign-out control. |
| **Review console** | Choose an unseen example, a bundled synthetic case or paste custom claim JSON. Run the deterministic preview (`POST /api/review`) or a live Omega tool-calling run (`POST /api/agent/run`, which invokes `npm run agent` and needs the `operator` role). Viewers and reviewers can run the deterministic preview only. |
| **Evidence packet** | The full structured packet: suggested status, scope, red-line codes, reasons, controlled policy hits, citation check and boundary. Below it, the **Human decision record** panel is available only to a signed-in `reviewer`. The reviewer field is read-only and shows the session display name; the server ignores any client-supplied reviewer name. No decision is preselected and the record button stays disabled until an explicit choice is made. Only `human_signoff_candidate` accepts sign-off. Each record stores packet SHA-256, `recorded_by_user`, `recorded_by_role`, `sequence`, `previous_record_hash`, `record_hash` and an HMAC-SHA256 `integrity` tag, and never changes the gate status, system approval or posting flag. `GET /api/decisions` returns verified records plus ledger metadata; a tampered ledger fails closed with HTTP 503. |
| **Durable run** | Start a live durable run in the background (or create a pre-paused checkpoint), watch its status, click **Pause** while it runs, inspect the stored checkpoint and **Resume**. Live agent and durable controls need the `operator` role and the same model configuration as the CLI. |
| **Evidence room** | Checked-in Future AGI Observe trace, evaluation summary, live Omega check and the self-hosted trace screenshots. |

![EvidenceGate local live console overview](docs/evidence/live_console_overview.png)

The visual shell is a deliberate design choice, not a course-derived requirement. GitHub Markdown strips inline `<style>` and `<script>` blocks, so the README uses standard Markdown plus a screenshot; the full visual shell lives in [`console/index.html`](console/index.html) and must run behind the console server. Publishing only the HTML as a static page leaves the live API buttons inert.

### Roles and security controls

| Role | Permissions | Typical holder |
|---|---|---|
| `viewer` | `read`, `review` (deterministic preview) | Read-only reviewer or observer |
| `operator` | `read`, `review`, `run_agent`, `run_durable` | Model/durable run operator; **cannot** record a human decision |
| `reviewer` | `read`, `review`, `record_decision` | Named human signer; **cannot** start live agent or durable runs |

Local users live in `EVIDENCEGATE_DATA_DIR/users.json`; passwords are salted PBKDF2-HMAC-SHA256 hashes (600,000 iterations, minimum 12 characters). Sessions are random tokens stored only as SHA-256 digests in process memory (`HttpOnly`, `SameSite=Strict`, production `Secure`, default TTL 8 h); a password reset or disabled account invalidates existing sessions. Login failures are throttled (5 per 300 s by default) and written to `audit_events.jsonl` without passwords or raw tokens. Every authenticated POST requires the per-session `X-CSRF-Token` header and a same-origin `Origin`; security headers include CSP, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy` and `X-Request-Id`.

Operator CLI (`python console\ops.py ...`): `add-user`, `set-password`, `list-users`, `disable-user`, `enable-user`, `verify-ledger`, `migrate-ledger`, `backup --out <empty-dir>`, `restore <backup-dir> --yes`, `readiness [--json]`. A v1.1 backup includes the signed ledger plus `users.json` and `audit_events.jsonl` with per-file SHA-256 digests, so a fresh host can restore identity and audit context from the backup directory; restore keeps pre-restore copies and rejects tampered auxiliary files. `GET /api/health` is a public liveness probe; `GET /api/ready` is a sanitised public readiness probe (200 ready / 503 not ready, no paths or counts); `ops.py readiness --json` gives the full diagnostic report.

Pilot operations CLI:

```powershell
# external probe loop; add --webhook-url or EVIDENCEGATE_ALERT_WEBHOOK for paging
python console\monitor.py --once --base-url https://eg.example.org `
  --data-dir D:\EvidenceGate\data --state-file D:\EvidenceGate\monitor\state.json

# every pilot issue keeps trace_id, run_id, packet hash and failure category together
python console\feedback.py add --summary "..." --trace-id trace_... --run-id durable_run_... `
  --packet-hash <hex> --category rag --severity high --reporter pilot.reviewer
python console\feedback.py triage --id FB-... --status triaged --root-cause-category rag --owner evidence.owner
python console\feedback.py triage --id FB-... --status fixed --eval-case-id EVAL-FB-001
python console\feedback.py export --only-eval-ready --out D:\EvidenceGate\pilot\eval_queue.json
```

`monitor.py` writes JSONL alerts, can deliver Slack-compatible or Feishu/Lark, DingTalk and WeCom chat-webhook payloads, and exits non-zero with `--fail-on-alert` for scheduled runs. Scheduled monitoring is optional and is not claimed as active for a personal deployment. `cost_reconcile.py` estimates a run against a dated rate card and leaves invoice reconciliation pending until a real provider invoice is supplied; it never invents a billed cost. `feedback.py` refuses to mark an issue `triaged` without a root-cause category and refuses `fixed`/`verified` without a linked eval case. See [`docs/pilot_acceptance.md`](docs/pilot_acceptance.md) for the full pilot checklist and remaining open gates.

Dataset-gate CLI (optional extra `pip install -e ".[vault]"`; set `EVIDENCEGATE_VAULT_KEK` from a secret store in production, never in the repository):

```powershell
python console\dataset_gate.py encrypt-dataset --source datasets\public_synthetic_7\claims.json --dataset-id public_synthetic_approved
python console\dataset_gate.py issue-key --dataset-id public_synthetic_approved --subject dev.contractor --role developer --ttl-days 7
$env:EVIDENCEGATE_ACCESS_KEY | python console\dataset_gate.py fetch --dataset-id public_synthetic_approved --claim-id PUB-SYN-001 --fields claim_id,title,amount_cny --access-key-stdin
python console\dataset_gate.py rotate-key --dataset-id public_synthetic_approved
python console\dataset_gate.py verify-dataset --dataset-id public_synthetic_approved
```

The gate returns one allowlisted claim slice per call; it stores only key hashes, never raw access keys, and writes issue/grant/denial/rotation/revocation events without keys or claim text. See [`docs/dataset_gate.md`](docs/dataset_gate.md) for the security boundary and production key custody.

### Human-decision ledger v2

The ledger at `EVIDENCEGATE_DATA_DIR/human_decisions.json` is a SHA-256 hash chain with an HMAC-SHA256 tag per record and a signed backup manifest. Reads verify the full chain before returning data; a record edit, re-hash without the key, naive truncation or wrong key makes `GET /api/decisions` and `GET /api/ready` return 503 instead of serving unverified data. Legacy v1 records report `legacy_unsigned` and require an explicit `ops.py migrate-ledger`; the migration preserves original timestamps and marks each migrated record with `migrated_from_v1_at_utc`. The control is **tamper-evident, not tamper-proof**: whole-file rollback against an external anchor and an attacker holding the HMAC key are explicitly out of scope, and HMAC is symmetric integrity rather than a qualified electronic signature. See the threat model for details.

Browser-level verification of all five pages (login gate, authenticated navigation, deterministic run, packet rendering, read-only reviewer field, explicit decision choice, signed decision record, ledger verification, durable inspect, evidence images and theme toggle) is recorded in [`docs/evidence/live_console_verification.json`](docs/evidence/live_console_verification.json), with screenshots in [`docs/evidence/live_console_verify/`](docs/evidence/live_console_verify/). The reproducible CDP check is [`console/verify_console.mjs`](console/verify_console.mjs); it requires `CONSOLE_USERNAME` and `CONSOLE_PASSWORD` for an enabled reviewer account.

The Track 01 live pause path was re-verified on 2027-01-01 against the v0.4.0 console after signing in through the login gate with an enabled `operator` account. In the fresh run, claim `JUDGE-0101` starts on the Durable run page, pauses mid-run with six checkpoints and no final content, then resumes on the same run id and ends `succeeded` with a handover reflecting the claim's bribery red-line facts (session `evidence-gate-JUDGE-0101`). The evidence is in [`docs/evidence/live_durable_pause/verification.json`](docs/evidence/live_durable_pause/verification.json), with the paused screen in [`docs/evidence/live_durable_pause/01_paused.png`](docs/evidence/live_durable_pause/01_paused.png). The reproducible check is [`console/verify_durable_live.mjs`](console/verify_durable_live.mjs); it requires `CONSOLE_USERNAME` and `CONSOLE_PASSWORD` for an enabled `operator` account plus a configured live model. This verification record post-dates the authentication layer.

The production runbook also documents deployment behind a TLS reverse proxy, key custody, backup/restore and incident response.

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

For the official self-hosted Future AGI platform, point the SDK at the local API and OTLP HTTP collector instead of the cloud defaults. The self-hosted UI, API and collector ports differ, so set both URLs explicitly:

```powershell
$env:FI_API_KEY = "<key from the self-hosted Keys page>"
$env:FI_SECRET_KEY = "<secret from the self-hosted Keys page>"
$env:FI_BASE_URL = "http://localhost:8000"
$env:FI_TRACES_URL = "http://localhost:4318"
$env:FI_PROJECT_NAME = "evidence-gate"
.\.venv\Scripts\python.exe -m evidence_gate.cli review --claim-id EXP-0001 --trace --out reports\observe_trace_packet.json
```

The checked-in self-hosted verification run is recorded in [`reports/observe_trace_run.json`](reports/observe_trace_run.json) and [`reports/observe_trace_packet.json`](reports/observe_trace_packet.json). Trace `326f0f44-7df4-4551-a92f-dab1f95cb5ea` was read back from the self-hosted ClickHouse `spans` table and observed in the self-hosted Observe UI: one `agent` span (`evidence_gate.review`, 21 ms, OK) parenting one `chain` span (`evidence_gate.deterministic_packet`, 20 ms, OK). The UI screenshots are in [`docs/evidence/observe_trace_parent.png`](docs/evidence/observe_trace_parent.png), [`docs/evidence/observe_trace_child.png`](docs/evidence/observe_trace_child.png) and [`docs/evidence/observe_trace_list.png`](docs/evidence/observe_trace_list.png).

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
| Python unit tests | 92 passed, 0 skipped (production-security tests for auth/RBAC, login throttling, ledger hash chain/HMAC, legacy migration, full-host backup/restore and fail-closed HTTP readiness; monitor and chat-webhook formats; pilot feedback; provider-rate reconciliation; public synthetic fixture; and 11 dataset-gate tests) |
| Encrypted dataset gate | 11/11 tests: AES-256-GCM envelope vault with no plaintext/KEK markers, SHA-256 hashed expiring keys, single-claim field-whitelisted slice, expiry/reissue, DEK rotation, revocation, audit without secrets or claim text, production KEK required, tamper fail-closed; tested with the synthetic `public-synthetic-7` fixture only |
| Public synthetic fixture | 7/7 cases passed through the real review path: 4 `human_review`, 1 `human_signoff_candidate`, 1 `insufficient_basis`, 1 `out_of_scope`; fixed cases in [`datasets/public_synthetic_7/`](datasets/public_synthetic_7/) |
| Full-host backup v1.1 | backup includes `users.json` and `audit_events.jsonl` with SHA-256 digests; restore into a fresh directory authenticates a reviewer, restores the audit event and verifies the ledger; a tampered auxiliary file is rejected with `BACKUP_CHECKSUM_MISMATCH` |
| Authenticated browser verification | passed on 2027-01-01 with a reviewer account: login gate shown first, unauthenticated `/api/decisions` returns 401, security headers present, reviewer field read-only, explicit choice required, signed record has `record_hash` + `HMAC-SHA256`, ledger verifies; report in `docs/evidence/live_console_verification.json` |
| Authenticated live durable pause/resume | passed on 2027-01-01 with an enabled `operator` account: fresh claim `JUDGE-0101` paused mid-run with six checkpoints and no final content, then resumed on the same run id to `succeeded` with provider-reported `cost_summary_v1`; report in [`docs/evidence/live_durable_pause/verification.json`](docs/evidence/live_durable_pause/verification.json) |
| Production-mode TLS proxy rehearsal | passed on 2027-01-01: `EVIDENCEGATE_ENV=production`, separate reviewer/operator accounts, `Secure`/`HttpOnly`/`SameSite=Strict` cookie, CSRF 403 without token and 200 with token, operator decision 403, readiness all true; report in [`docs/evidence/production_proxy/production_mode_verification.json`](docs/evidence/production_proxy/production_mode_verification.json) |
| External monitor and backup/rollback drill | baseline cycle clean; tampered ledger produced `ledger_integrity_failed`, `readiness_failed` after two consecutive probes and `csrf_failed`; backup copied to `E:` verified by SHA-256, restored to matching `head_hash`, readiness returned 200 and monitor recovery fired; reports in `docs/evidence/production_proxy/monitor_*.json` and `production_mode_verification.json` |
| Provider-rate cost reconciliation | official Baidu Qianfan DeepSeek-V4-Pro rate card captured (updated 2026-12-15); two recorded live runs estimated at CNY 0.0135 and CNY 0.0232 (off-peak, indicative USD); actual invoice comparison remains pending and `cost_usd` stays `null` |
| Operator CLI smoke test | passed: `add-user`, `list-users`, `verify-ledger`, `backup`, `restore --yes`, `readiness --json` against an isolated verification data directory |
| Bundled synthetic gold cases | 15, all passed |
| Unseen-input examples | 5, all passed through intended statuses |
| Local contract evaluation | 20/20 passed |
| Future AGI `contains` guard evaluation | 20/20 cases passed, 60 checks |
| Future AGI model faithfulness (`cross-encoder/nli-deberta-v3-base`) | 20/20 evaluated, 12/20 passed, average score 0.5572 |
| Omega TypeScript typecheck | passed |
| Omega keyless smoke test | passed (tool registry, unseen input, echo runtime) |
| Omega live model tool-calling | passed with real gateway model; report in `reports/live_omega_run.json` |
| Omega cost summary | `npm run check:cost` passed; live run reports `cost_summary_v1` with 2 model calls, 1 tool call, 3,483 tokens, 10.9 s and `cost_usd: null` (provider did not report a price) |
| Future AGI Observe trace (self-hosted) | trace `326f0f44-7df4-4551-a92f-dab1f95cb5ea`: `evidence_gate.review` (agent, OK, 21 ms) → `evidence_gate.deterministic_packet` (chain, OK, 20 ms); report and screenshots in `reports/observe_trace_run.json` and `docs/evidence/` |
| Omega durable paused/resume storage check | passed with keyless echo provider; live model run requires `OMEGA_MODEL` |

## Three-minute demo

The recorded 2:06 walkthrough is in [`demo_output/EvidenceGate_demo_3min.mp4`](demo_output/EvidenceGate_demo_3min.mp4), with burned-in English captions. The read-ready voice-over is in [`docs/demo_voiceover.md`](docs/demo_voiceover.md); the shot-by-shot plan is in [`docs/demo_3min.md`](docs/demo_3min.md). The short version:

1. Show a fresh claim with a missing signed change order; call `review_claim` and show `human_review`, the red-line reason and the evidence gap.
2. Show a fresh claim whose accounting standard is absent; show `insufficient_basis` and the missing standard, then the out-of-scope refusal with zero citations.
3. Show the Future AGI trace and the `eval --engine futureagi` report.
4. Pause a durable run, inspect its checkpoint, resume it and finish with the packet's boundary line.

## Course grounding

The design is mapped to the Small Zhe Agent course in [`docs/course_grounding.md`](docs/course_grounding.md). Course-derived choices and engineering choices are kept separate: the course grounds the agent loop, tool boundary, citation discipline, human approval, trace, evaluation and resume behavior; the Future AGI/Omega stack, TypeScript bridge and file store are engineering selections for this competition.

## Licence

MIT. See [`LICENSE`](LICENSE). Built by Team Foehn Front under the public pen name for the competition. No author metadata with a legal name is included in this repository.