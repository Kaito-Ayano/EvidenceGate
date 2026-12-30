# Three-minute demo — voice-over script

**Target:** 2:50–2:55 at a calm pace. Read only the quoted lines. Stage directions are cues, not spoken. Keep a half-second pause between sections.

**Recording:** WAV or M4A, 48 kHz, quiet room, one voice. If recording section by section, name the files `01_problem`, `02_redline`, `03_missing_out_of_scope`, `04_omega_trace_eval`, `05_durable`, `06_boundary`. A single continuous take is also fine.

## 0:00–0:25 — Title and problem

**On screen:** title card or README hero.

**Say:**

> An AI that invents an accounting standard isn't a productivity tool. It's a liability with better grammar. EvidenceGate reviews a finance claim before anyone signs it. It checks scope, policy red lines, approval limits and missing evidence — and when the controlled basis isn't there, it refuses to pretend otherwise.

## 0:25–1:05 — Fresh claim, red line, human review

**On screen:** terminal.

```powershell
python -m evidence_gate.cli review --claim-file examples/claim_unseen_redline.json
```

**Say:**

> This is a fresh claim, not a lookup from the answer key. The gate finds a red-line policy hit and stops: human review required, automatic approval blocked. It hasn't called a model, hasn't searched the web, and hasn't approved anything. The reviewer gets an evidence packet, not a confident verdict.

## 1:05–1:40 — Missing basis and out-of-scope refusal

**On screen:** terminal.

```powershell
python -m evidence_gate.cli review --claim-file examples/claim_unseen_missing_standard.json
python -m evidence_gate.cli review --claim-file examples/claim_unseen_out_of_scope.json
```

**Say:**

> Missing evidence isn't a creative-writing prompt. Ask about IFRS 15 and the gate says insufficient basis, and names the missing standard. Ask for a statutory audit opinion and it refuses before retrieval: no citations, no theatre. That is what not hallucinating looks like in practice.

## 1:40–2:25 — Omega, Future AGI trace and evaluation

**On screen:** Omega run, then the Future AGI Observe trace and evaluation summary.

```powershell
cd omega_agent
npm run agent -- --claim-file ../examples/claim_unseen_clean_server.json
```

**Say:**

> Omega gives the agent its loop and the tool call. The model talks; the deterministic Python core decides. Future AGI's traceAI records the review as an agent span and the deterministic packet as a chain span. Agent Learning Kit then runs `contains` guard checks across all twenty inputs: twenty out of twenty cases, sixty checks. That's a check on the packet contract, not a claim about real-world accuracy. The optional NLI diagnostic stays in the report, with its limits stated.

## 2:25–2:55 — Durable pause and resume

**On screen:** durable run commands or the local console Durable page.

```powershell
cd ..
cd omega_agent
npm run durable -- start --claim-file ../examples/claim_unseen_clean_server.json --paused
npm run durable -- list
npm run durable -- status --run-id <id>
npm run durable -- resume --run-id <id>
```

**Say:**

> Track 01 asks for an agent that can be paused and still finish the job. This isn't the model's short-term memory. The claim, the run metadata and every checkpoint are on disk. Another process can inspect the paused run and resume it from what was actually saved — then the same evidence gate finishes the review, and a human still makes the decision.

## 2:55–3:00 — Boundary line

**On screen:** packet footer or README boundary paragraph.

**Say:**

> EvidenceGate is a pre-audit aid — not an audit opinion, tax advice, legal advice or a fraud finding. It makes the claim show its evidence, or it says it cannot. That's the point.
