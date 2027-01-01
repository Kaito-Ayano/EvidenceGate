# EvidenceGate limited pilot acceptance checklist

**Release evaluated:** v0.4.0 plus the current production-hardening changes (external monitor, pilot feedback loop and cost summary).
**Status:** `limited_gray_release_ready` for a synthetic/desensitised pilot. This is **not** a full-production sign-off, not a statutory audit system and not a qualified electronic-signature service.

**Course grounding:** Small Zhe Agent course lesson 45 (launch boundary, gray strategy, rollback conditions and human fallback), lesson 39 (feedback tied to `trace_id` and an eval case), lesson 43 (human-in-the-loop pause/checkpoint/resume) and the ecommerce-agent PRD 8.2 evidence types, including `cost_summary_v1`. Course material is used as a design reference, not as a certification.

## 1. Scope of the pilot

| Allowed in the limited pilot | Explicitly out of scope |
|---|---|
| One organisation, one self-hosted console process, one host behind TLS | Multi-tenant SaaS, multiple concurrent console workers, shared session store |
| Synthetic DemoCo cases and desensitised caller-supplied claim JSON | Client personal data, payroll data, bank credentials or live client funds data without a data-processing review |
| Pre-audit evidence packets and named human decisions on frozen packets | System auto-approval, statutory audit opinions, tax confirmations or legal advice |
| One reviewer account and one operator account, separated by RBAC | Shared accounts, operator self-sign-off, SSO/SAML/MFA claims |
| Omega live runs and durable pause/resume in shadow mode | Unattended production posting or an autonomous approval path |
| JSON-file ledger with tamper-evident hash chain and HMAC | Qualified eIDAS / CA-issued signatures, WORM storage, third-party timestamping |

## 2. Entry gates (all required before the first pilot claim)

- [ ] **Code and regression baseline:** `python -m unittest discover -s tests` passes; `npm run typecheck`, `npm run check:cost` and `npm run smoke` pass in `omega_agent`.
- [ ] **Public version:** the pilot commit and tag are pushed to the public repository; the pilot owner records the exact commit hash.
- [ ] **Production mode:** `EVIDENCEGATE_ENV=production`, a 32+ byte `EVIDENCEGATE_SECRET_KEY` injected from a secret manager, data directory outside the repository checkout, console bound to `127.0.0.1`, TLS reverse proxy with `Host` preserved.
- [ ] **Identity and role separation:** enabled `reviewer` and `operator` accounts are separate people; passwords are at least 12 characters and stored hashed; no shared accounts.
- [ ] **Readiness:** `ops.py readiness --json` returns `ok: true`; `/api/health` and `/api/ready` return 200 through the proxy; browser verification shows a `Secure`, `HttpOnly`, `SameSite=Strict` session cookie.
- [ ] **Ledger:** `ops.py verify-ledger` passes; one backup is created, copied off the console host (a second machine or protected object storage, not only another volume on the same host) and restored into a disposable directory with the same key; ledger and readiness re-verify after restore.
- [ ] **Monitoring:** `console/monitor.py` is scheduled at least every 60 seconds and its alert log or webhook is routed to a monitored channel; baseline cycle is clean; a readiness failure, ledger failure and CSRF failure have each produced an alert in a drill.
- [ ] **Feedback loop:** `console/feedback.py` has a named owner and a documented route from a pilot issue to a `trace_id`, `run_id`, packet hash, root-cause category and eval case.
- [ ] **Cost observation:** `cost_summary_v1` is present on live Omega runs (or the run is explicitly marked `usage_reported: false`); token usage is reviewed weekly; any missing provider cost is reconciled from the provider invoice rather than guessed.
- [ ] **Incident ownership:** one on-call operator owns rollback, one reviewer owns evidence decisions, and both have read sections 7 and 9 of `docs/production_runbook.md`.

## 3. Gray-release strategy

1. **Stage 0 — synthetic rehearsal (complete):** synthetic cases only; live durable pause/resume proof and production-mode TLS rehearsal recorded in `docs/evidence/`.
2. **Stage 1 — shadow pilot (target 8–12 weeks):** one team, two named users (one reviewer, one operator), a small agreed cap of claims per day, all claims still receive human review; no auto-approval; weekly review of cost, latency, tool errors and feedback.
3. **Stage 2 — limited live decision recording:** promote only after Stage 1 exit criteria; keep the same single-tenant boundary and daily backups.
4. **Stage 3 — wider rollout:** requires a new acceptance review, true off-host backup/restore evidence, real alert delivery evidence and a data-protection review for any real data.

Promotion is a human decision. A passing test suite does not promote the pilot automatically.

## 4. Rollback triggers and red lines

Activate rollback and stop new live runs / console write operations when any of these occurs:

- `/api/ready` returns 503 for two consecutive probes, or `/api/health` returns non-200.
- Ledger verification fails (`ops.py verify-ledger` non-zero, `/api/decisions` 503, `LEDGER_INTEGRITY_FAILED`).
- Any human-approval bypass is observed: a system or model answer is represented as an approval, an operator records a reviewer decision, or `auto_approve_blocked` is false on a case that must be blocked.
- Security boundary event: repeated failed logins, login throttling, CSRF failure, cross-origin POST rejection, unexplained `access_denied` spike or any suspected key/credential compromise.
- Tool error or timeout spike in live runs, or repeated durable resume failures.
- Model context/token or latency budget warning; provider spend or usage abnormal against the weekly baseline.
- Regression eval failure after a prompt, retrieval, tool, workflow or console change.

### Rollback procedure

1. Stop live-agent and durable-run intake; keep the console read-only for evidence inspection.
2. Preserve `audit_events.jsonl`, `human_decisions.json`, monitor alert logs and `cost_summary` evidence in a protected directory.
3. If the ledger fails verification or was modified, do not edit it or bypass the check; restore only a backup that passes `ops.py restore ... --yes` verification, then re-run `ops.py verify-ledger` and `/api/ready`.
4. If the problem is a release regression, stop the console, deploy the previous known-good commit/tag, start it against the restored data directory, and verify readiness and ledger again.
5. Switch reviewers to the manual pre-audit process in `docs/production_runbook.md` and record the rollback time and recovery point.
6. File a pilot feedback record, tie it to the trace/run and eval case, and do not re-enable live runs until the regression case passes.

## 5. Human fallback path

- The deterministic review packet remains available even when Omega live runs are disabled; reviewers can continue manual pre-audit with frozen packets.
- Every ambiguous, out-of-scope, red-line, missing-standard or insufficient-basis claim routes to a named human reviewer; the system never turns a packet into an approval.
- If the console or model provider is unavailable, reviewers fall back to the manual checklist and record decisions after service restoration; no decision is silently recreated by the model.
- If an operator cannot complete a durable run, the run remains paused with its checkpoint and can be resumed or escalated; it is not treated as succeeded.

## 6. Pilot acceptance metrics

Targets below are the pilot's operating thresholds; they are not claims of certification.

| Dimension | Pilot target | Evidence source |
|---|---|---|
| Approval boundary | 0 auto-approvals; 0 operator-recorded reviewer decisions; 100% of packets show `auto_approve_blocked` | Tests, packet JSON, `human_decisions.json` |
| Ledger integrity | 100% of verification runs pass; any failure triggers fail-closed | `ops.py verify-ledger`, `/api/ready` |
| Availability | `/api/ready` succeeds on at least 99% of scheduled probes during the pilot window; alert on 2 consecutive failures | `monitor_alerts.jsonl`, `monitor_state.json` |
| Security events | Every CSRF/origin/login-throttle alert is triaged within one business day | Audit log + monitor alerts + feedback records |
| Live-run reliability | At least 95% of launched live runs reach a recorded terminal outcome; durable pause/resume completes on the same run id | Omega reports + durable evidence |
| Cost and latency | Weekly review of `cost_summary_v1`: model calls, total tokens, duration, tool count/errors; alert on agreed token/latency budget | `reports/live_omega_run.json`, durable run summaries |
| Feedback closure | 100% of pilot issues have trace/run/packet/category; every fixed or verified issue has a linked eval case | `console/feedback.py list`, `export` |

## 7. Verified evidence in this repository

- `docs/evidence/production_proxy/production_mode_verification.json` — production-mode TLS proxy, RBAC, CSRF, readiness, tamper fail-closed, restore and rollback drill.
- `docs/evidence/production_proxy/monitor_*.json` and `monitor_alerts.jsonl` — baseline clean cycle, readiness/ledger/CSRF alert drill, recovery cycle.
- `docs/evidence/live_durable_pause/verification.json` — live durable pause before final content, resume on the same run id, provider-reported `cost_summary_v1`.
- `reports/live_omega_run.json` — live Omega run with `cost_summary_v1` (model calls, token counts, duration, tool counts).
- `console/monitor.py` and `tests/test_monitor.py` — external health/readiness/ledger/audit monitor and webhook delivery.
- `console/feedback.py` and `tests/test_feedback.py` — pilot feedback capture, triage gate and eval-ready export.
- `docs/production_runbook.md` — provisioning, backup/restore, incident response and go-live checklist.

## 8. Remaining gates before a real-data pilot

These are deliberately visible and must not be represented as complete:

- [ ] **True off-host backup/restore:** current drill copies the backup to a different volume (`E:`) on the same host. Copy a backup to a second machine or protected object storage and restore it there with the same signing key before the pilot starts.
- [ ] **Alert delivery:** local alert log and mock webhook delivery are verified. Configure a real monitored webhook or paging channel and confirm one test alert reaches it.
- [ ] **Scheduler installation:** the monitor script is provided and tested, but the Windows Task Scheduler / systemd timer that runs it every 60 seconds must be installed and observed for one full day.
- [ ] **Provider cost reconciliation:** the gateway reports token usage but not `cost_usd`. Confirm the provider's billing rate and reconcile a sample invoice; do not invent a cost number.
- [ ] **Data-protection review:** obtain approval before sending real client claim text to the configured model provider; until then use synthetic or desensitised claims only.
- [ ] **Pilot roster and schedule:** name the reviewer, operator, on-call owner, feedback owner and weekly review slot.

## 9. Sign-off

| Role | Name | Decision | Date |
|---|---|---|---|
| Pilot owner |  | approve / reject / defer |  |
| Reviewer representative |  | approve / reject / defer |  |
| Operator / on-call |  | approve / reject / defer |  |

Sign-off covers the limited gray-release scope in section 1 only. Any change to scope, model route, data classification or deployment architecture requires a new review.
