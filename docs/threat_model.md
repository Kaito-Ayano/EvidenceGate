# EvidenceGate production threat model

**Version:** 0.4.0 · **Deployment target:** single-tenant, self-hosted console behind a TLS reverse proxy.

This document states what the production-hardened console protects, how, and what it does not protect. It uses the vocabulary of a design-level threat model rather than an external audit or penetration test report. No third-party security certification is claimed.

## 1. Assets

| Asset | Why it matters | Where it lives |
|---|---|---|
| Human-decision ledger | Named human sign-off bound to a frozen packet hash; the core accountability record. | `EVIDENCEGATE_DATA_DIR/human_decisions.json` |
| Ledger HMAC key | Authenticates every record and backup manifest. | `EVIDENCEGATE_SECRET_KEY` in production; development key file beside the store |
| User store and password hashes | Identity and role assignment for reviewers, operators and viewers. | `EVIDENCEGATE_DATA_DIR/users.json` |
| Active sessions and CSRF tokens | Short-lived browser authority. | Process memory, keyed by SHA-256 digest of the session token |
| Audit trail | Security and operational events for investigation. | `EVIDENCEGATE_DATA_DIR/audit_events.jsonl` |
| Evidence packets and reports | Displayed to reviewers; authoritative packet is rebuilt deterministically from bundled data. | Repository `evidence_gate/data/`, `reports/`, `docs/evidence/` |
| Model gateway credentials | Used only by Omega live runs. | Repository `.env` or process environment; never sent to the browser |

## 2. Trust boundaries

1. **Browser to reverse proxy:** untrusted network; TLS terminates at the proxy. The console itself serves plain HTTP only on loopback.
2. **Reverse proxy to console process:** trusted local link. The proxy must preserve the original `Host` header so the console's same-origin check matches the browser's `Origin`.
3. **Console process to data directory:** same host filesystem. The service account is trusted to read and write its data directory; other local users should not have read access to the directory or the environment secret.
4. **Console to Omega runtime and model provider:** live agent/durable runs execute the local Omega wrapper; live model calls send claim text to the configured model provider. The deterministic core performs no network access and writes nothing.
5. **Backup destination:** an off-host copy is outside the console's protection once exported. Integrity is checked on restore with the manifest digest and HMAC key.

## 3. Threats and controls

| ID | Threat | Controls in this release | Residual risk / boundary |
|---|---|---|---|
| T1 | Password guessing or credential stuffing | PBKDF2-HMAC-SHA256 with 600,000 iterations and per-user salt; minimum 12-character password; in-memory login throttle (default 5 failed attempts / 300 s per client+username); dummy hash verification for unknown or disabled users to reduce username enumeration timing; `login_failed` / `login_throttled` audit events; generic error message. | No MFA, SSO or password breach-list check. Throttle state resets on process restart and is per-process. Add proxy-level rate limiting. |
| T2 | Session theft or replay | Random 256-bit session tokens; only SHA-256 digests stored in memory; `HttpOnly`, `SameSite=Strict`, `Path=/`; production always sets `Secure`; configurable TTL (default 8 h); session bound to current password hash so a password reset invalidates existing sessions; disabled users rejected on next request. | No absolute concurrent-session cap; single-process in-memory store means restart logs everyone out (availability trade-off, not a security weakness). |
| T3 | Role escalation or confused deputy | Server-side permission table (`read`, `review`, `run_agent`, `run_durable`, `record_decision`); separate `operator` and `reviewer` roles; `record_decision` requires `reviewer`; API tests cover viewer/operator refusal; 403 responses audited as `access_denied`. | A bug in a privileged route remains possible; tests and code review are the control. No per-object multi-tenant ACL because the deployment is single-tenant. |
| T4 | Cross-site request forgery | `SameSite=Strict` session cookie; per-session random `X-CSRF-Token` required on every authenticated POST (constant-time compare); `Origin` must equal `Host` for browser POSTs; login POST also checks same-origin when `Origin` is present. | Requests with no `Origin` (non-browser CLI) are allowed through the origin check but still need a valid CSRF token for authenticated POSTs. Login has no CSRF token before a session exists, so a hostile same-site subdomain or local malware remains out of scope; keep the console on a dedicated origin. |
| T5 | XSS, clickjacking, MIME sniffing | All dynamic HTML in `console/index.html` is escaped through `esc()`; no external scripts, fonts or CDN assets; CSP `default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'`; `X-Frame-Options: DENY`; `X-Content-Type-Options: nosniff`; `Referrer-Policy: no-referrer`; restrictive `Permissions-Policy`; request correlation via `X-Request-Id`. | The single-file UI keeps inline script/style, so CSP permits `'unsafe-inline'` for script and style. This weakens CSP as an XSS mitigation; a strict nonce/hash CSP would require splitting the UI asset. No independent penetration test is claimed. |
| T6 | Tampering with stored human decisions (edit, insert, delete, reorder, naive truncation, re-hash) | Ledger v2 SHA-256 hash chain with `previous_record_hash`; `record_hash` covers canonical record content; `integrity` HMAC-SHA256 over `record_hash`; `chain_head` blocks naive truncation; reads verify before returning data; `/api/decisions` and `/api/ready` fail closed with 503 on integrity failure; append is refused on an invalid chain. Unit tests cover content edit, re-hash without key, truncation, wrong key and legacy migration. | **Not tamper-proof.** An attacker who can replace the entire ledger plus every copy of `chain_head` with an older valid file can roll back history. An attacker who steals the HMAC key can re-sign a rewritten ledger. There is no external WORM anchor or trusted timestamp. HMAC is symmetric integrity, not a public-key or qualified electronic signature. |
| T7 | Forged or replayed human decision | Decision is bound to full `packet_sha256`; only `human_signoff_candidate` accepts `human_sign_off`; form has no preselected decision and button stays disabled until an explicit choice; reviewer display name and actor come from the authenticated session, ignoring any browser-supplied reviewer name; idempotent replay requires same packet, decision, reviewer and actor; conflicting decision or different reviewer receives 409; the record never changes gate status, system approval or posting. | A reviewer can still record a decision in bad faith or by mistake; the ledger records who and when, not whether the judgement was correct. |
| T8 | Privilege abuse through browser-supplied fields | The server rebuilds the packet for review endpoints; the human decision record uses the session's `display_name`, `username` and `role`; client-supplied reviewer name is tested to be ignored; CSRF and Origin checks apply. | No field-level signing by an external key or client certificate. |
| T9 | Backup tampering or corrupt restore | Backup manifest records ledger file SHA-256, record count, `head_hash`, `key_id` and a signed manifest; restore verifies manifest, file digest, chain and HMAC before replacing; restore retains a `pre_restore` copy; backup refuses to overwrite a non-empty directory. | Backups created on the same host do not survive host loss; copy them off-host and restrict access. The HMAC key is not in the backup, so key loss makes the backup unverifiable. |
| T10 | Signing key exposure or accidental rotation | Production refuses to start without `EVIDENCEGATE_SECRET_KEY` of at least 32 bytes; development fallback creates `audit_signing.key` beside the store with best-effort `0600`; keys are never written to ledger, audit events or responses; wrong-key and tampered-manifest tests cover verification failure. | No automated key rotation or re-signing tool. An operator who rotates the secret breaks verification of existing records; rotation is an explicit archival cut-over (see runbook). Environment variables are visible to process administrators. |
| T11 | Information disclosure through health/readiness/errors | Public `/api/health` returns only liveness/version; public `/api/ready` is sanitised to check names and booleans (no paths, user counts, hashes); `/api/auth/me` exposes identity only when authenticated; unauthenticated API calls receive 401; internal errors return a generic 500 and log `internal_error`; audit events exclude passwords and raw tokens; security headers set on every response. | `/api/health`, `/api/ready` and the static login page are intentionally public. Version disclosure is minimal. Error responses may still reveal permission names to authenticated users. |
| T12 | Prompt injection or model misbehaviour | The deterministic core owns status, red lines, evidence gaps and citations; model prose is not authoritative; the agent has no approval tool; human decisions require an authenticated reviewer session, not model output; claim text is treated as data by tests. | Live Omega runs send claim text to the configured model provider; prompt injection could still influence the model's narrative, though not the packet or the ledger. Review model-provider data handling before real client data. |
| T13 | Denial of service | Console binds to loopback and expects a reverse proxy; login throttle slows credential attacks; `ThreadingHTTPServer` with daemon threads keeps simple health probes responsive; readiness probe fails closed on data loss. | No built-in general request rate limit, connection cap, WAF, request-body limit beyond the server's handler or multi-worker HA. Put connection limits and body-size limits at the reverse proxy and monitor the host. |
| T14 | Supply-chain compromise of Omega / Future AGI packages | The deterministic console and Python core use the standard library; Omega dependencies stay inside `omega_agent/node_modules/`; live runs are optional and role-gated. | Node dependencies are third-party code with their own advisories. Use a lockfile, `npm ci`, dependency scanning and a pinned Node 22+ runtime for production. |
| T15 | Audit-log deletion or tampering | Audit events append to `audit_events.jsonl` with UTC timestamps, request ids, usernames and event types; no secrets are logged. | The audit log is a plain local file with no hash chain or remote append; a local administrator can delete it. Ship events to an external append-only log store if non-repudiation of operational events matters. |

## 4. Security assumptions

- The host OS, filesystem permissions, service account and reverse proxy are administered by the deploying organisation. The console cannot protect a data directory that other users can read or write.
- Production is served over HTTPS; `Secure` cookies will not work over plain HTTP (apart from localhost development).
- The reverse proxy forwards the original `Host` header and does not rewrite HTML or inject third-party scripts.
- The HMAC secret is generated with at least 256 bits of entropy and stored outside the repository.
- One console process owns one data directory at a time.
- Bundled DemoCo data is synthetic. Any real client data requires separate privacy, data-processing and retention review.

## 5. Explicitly out of scope

- Multi-tenant isolation, per-organisation data partitioning, billing, SSO/SAML/OIDC, SCIM, hardware tokens and qualified electronic signatures.
- Internet-facing exposure of the Python development server without a TLS reverse proxy.
- Fraud detection, statutory audit assurance, tax advice or legal advice.
- Formal certification (ISO 27001, SOC 2, eIDAS) and third-party penetration testing; none has been performed.
- Guaranteeing availability under a determined network-layer denial-of-service attack.
