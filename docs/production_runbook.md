# EvidenceGate production runbook

**Scope:** a single-tenant, self-hosted EvidenceGate Live Console, version 0.4.0. One organisation runs one console process on one host behind a TLS reverse proxy. The deployment uses the standard library and local JSON files; it does not require a database, message queue or cloud account.

**Boundary:** this runbook covers authentication, role-based access control, CSRF protection, the signed human-decision ledger, backup and restore, health checks and incident handling. It does not make EvidenceGate a multi-tenant SaaS, a qualified electronic-signature service or a statutory audit system. Bundled data remains synthetic DemoCo data.

## 1. What runs where

```text
browser
  |  HTTPS (TLS terminated by reverse proxy; original Host header preserved)
  v
reverse proxy  --->  127.0.0.1:8765  EvidenceGate console (single process)
                              |
                              +--> omega_agent/ ...... deterministic core plus optional Omega runtime
                              +--> EVIDENCEGATE_DATA_DIR/
                                     users.json ................ PBKDF2-SHA256 password hashes
                                     human_decisions.json ...... signed v2 human-decision ledger
                                     audit_events.jsonl ........ security and operational events
                                     audit_signing.key ......... development mode only
                                     backups/<timestamp>/ ...... ledger backups with manifest
```

The console process binds to `127.0.0.1` in production. Only the reverse proxy listens on a public interface. Terminate TLS at the proxy and forward traffic to the console over loopback.

## 2. Roles and least privilege

| Role | `read` | `review` | `run_agent` | `run_durable` | `record_decision` | Intended use |
|---|---:|---:|---:|---:|---:|---|
| `viewer` | yes | yes | no | no | no | Read packets, evidence and decision history; run the deterministic preview. |
| `operator` | yes | yes | yes | yes | no | Operate live Omega runs and durable pause/resume runs. Cannot sign a human decision. |
| `reviewer` | yes | yes | no | no | yes | Record the named human decision against a frozen packet. Cannot start live agent or durable runs. |

The separation is deliberate: the person operating the model is not the same role that records the human sign-off. Use separate accounts for those duties.

- Every role can use the deterministic preview (`POST /api/review`) and read the console.
- `record_decision` is checked on the server, not in the browser.
- The server ignores any `reviewer` value sent by the browser. The recorded name is the authenticated user's `display_name` from `users.json`; `recorded_by_user` is the authenticated `username` and `recorded_by_role` is the authenticated role.
- Disabling a user rejects their existing session on the next request.

## 3. Configuration

| Variable | Default | Purpose | Production guidance |
|---|---|---|---|
| `EVIDENCEGATE_ENV` | `development` | Enables production checks and forces `Secure` cookies. | Set to `production`. |
| `EVIDENCEGATE_SECRET_KEY` | unset | HMAC-SHA256 key used to authenticate every human-decision record and its backup manifest. Must be at least 32 bytes. | **Required.** Inject from a secret manager or protected service environment. Never commit it. |
| `EVIDENCEGATE_DATA_DIR` | `<repo>/omega_agent/.omega` | Location of users, the ledger, the audit log, backups and the development key file. | Set to a protected, backed-up directory outside the repository checkout. |
| `EVIDENCEGATE_COOKIE_SECURE` | production: forced `true`; development: `false` | Marks the session cookie `Secure` in development when testing over HTTPS. | Not needed in production: production always forces `Secure`. |
| `EVIDENCEGATE_SESSION_TTL_SECONDS` | `28800` (8 hours) | Session lifetime, clamped to 300..604800 seconds. | Keep short for shared workstations. Restarting the process also ends all sessions. |
| `EVIDENCEGATE_LOGIN_MAX_ATTEMPTS` | `5` | Failed logins per username+client key inside the window, clamped to 2..20. | Keep the default unless the proxy adds its own limit. |
| `EVIDENCEGATE_LOGIN_WINDOW_SECONDS` | `300` | Throttle window in seconds. | Keep the default. |
| `EVIDENCEGATE_DECISIONS_PATH` | unset | Optional explicit ledger path; overrides the data-directory default. | Prefer `EVIDENCEGATE_DATA_DIR` unless the ledger must live on a separate volume. |

Omega live runs may also need the repository's existing `.env` values (`OMEGA_MODEL`, gateway URL/key). The console never returns those values to the browser. Keep `.env` readable only by the service account.

## 4. First-time provisioning

Run from the repository root. Use the same environment variables for the console process and the operator CLI.

```powershell
$repo = "D:\EvidenceGate\evidence-gate"
$data = "D:\EvidenceGate\data"
$env:EVIDENCEGATE_DATA_DIR = $data
$env:EVIDENCEGATE_ENV = "production"
$env:EVIDENCEGATE_SECRET_KEY = "<generate a 32+ byte random secret and store it in your secret manager>"
Set-Location $repo

# Create separate accounts. Omit --password-stdin to be prompted without echoing.
python console\ops.py add-user --username a.reviewer --display-name "A. Reviewer" --role reviewer
python console\ops.py add-user --username o.operator --display-name "O. Operator" --role operator
python console\ops.py add-user --username v.viewer --display-name "V. Viewer" --role viewer

python console\ops.py list-users
python console\ops.py readiness
```

`--password-stdin` exists for automation only; pipe a single password line from a secret manager, never from shell history. Passwords must be at least 12 characters and are stored only as salted PBKDF2-HMAC-SHA256 hashes (600,000 iterations). `users.json` stores no plaintext password.

To generate a secret locally (for example with Python, then move it into your secret manager):

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## 5. Running the console

### 5.1 Local development (loopback only)

```powershell
# development mode; may use a local audit_signing.key beside the ledger
$env:EVIDENCEGATE_ENV = "development"
$env:EVIDENCEGATE_DATA_DIR = "D:\EvidenceGate\dev-data"
python console\ops.py add-user --username dev.reviewer --display-name "Dev Reviewer" --role reviewer
python console\server.py --port 8765
```

Open `http://127.0.0.1:8765/`. In development mode the console may create `audit_signing.key` beside the ledger if `EVIDENCEGATE_SECRET_KEY` is unset.

### 5.2 Production behind a TLS reverse proxy

Set the production environment variables, then start the console on loopback:

```powershell
$env:EVIDENCEGATE_ENV = "production"
$env:EVIDENCEGATE_DATA_DIR = "D:\EvidenceGate\data"
$env:EVIDENCEGATE_SECRET_KEY = "<injected by the service manager>"
python console\server.py --host 127.0.0.1 --port 8765
```

Non-loopback binding in development mode is refused. In production mode the server refuses to start if `EVIDENCEGATE_SECRET_KEY` is missing. `Secure` cookies mean the browser must reach the console over HTTPS through the proxy.

Minimal nginx location (terminate TLS in the usual server block; preserve the original Host so the console's Origin check matches the browser):

```nginx
location / {
    proxy_pass http://127.0.0.1:8765;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}
```

Caddy preserves the original Host by default:

```caddy
eg.example.org {
    reverse_proxy 127.0.0.1:8765
}
```

The console sends its own `Content-Security-Policy`, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy` and `X-Request-Id` headers. Do not overwrite them in the proxy. Add HSTS at the proxy if your TLS policy requires it.

Run **one** console process per data directory. Sessions are held in process memory: a restart signs everyone out, and multiple workers would not share sessions or login-throttle counters. The ledger itself uses a cross-process lock file and atomic replace, but the HTTP session layer is intentionally single-process.

## 6. Health and readiness

| Endpoint | Auth | Meaning |
|---|---|---|
| `GET /api/health` | public | Liveness only: service name, version and timestamp. Always 200 while the process is serving. |
| `GET /api/ready` | public, sanitised | Readiness pass/fail. Returns 200 when ready, 503 when a required check fails. Lists check names and booleans only: no filesystem paths, user counts or ledger hashes. |
| `python console\ops.py readiness --json` | local operator | Full diagnostic report with details and ledger metadata. |

Required readiness checks: data directory is writable; signing key exists (production requires the environment key); user store is readable; at least one enabled reviewer exists; the decision ledger verifies. Production also records explicit checks that the session cookie is `Secure` and the environment secret is set.

`console\monitor.py` implements the external monitoring loop without logging in as a reviewer. Run it from Task Scheduler, a systemd timer, or a separate monitoring host every 30–60 seconds:

```powershell
python console\monitor.py --once --fail-on-alert `
  --base-url https://eg.example.org `
  --data-dir D:\EvidenceGate\data `
  --state-file D:\EvidenceGate\monitor\state.json `
  --webhook-url https://hooks.example.org/<channel>
```

- Without `--data-dir`, it is a purely public probe: `/api/health` non-200 and two consecutive `/api/ready` failures raise alerts.
- With `--data-dir` on the console host, it also verifies the local ledger and scans `audit_events.jsonl` for `login_failed` spikes, `login_throttled`, `csrf_failed`, `origin_rejected`, `access_denied` spikes and `internal_error`.
- With `--ca-cert <pem>` it can trust a private CA for a rehearsal endpoint; production should normally use the system trust store.
- Alerts are appended to `monitor_alerts.jsonl` beside the state file and, when `--webhook-url` or `EVIDENCEGATE_ALERT_WEBHOOK` is set, POSTed as a Slack-compatible payload. Use `--fail-on-alert` so a scheduler also records a non-zero exit.
- The monitor never logs in, never reads passwords and never writes the ledger. Keep its state/alert files outside the repository checkout.

The current production-mode rehearsal verifies the baseline clean cycle, ledger/readiness/CSRF alert drill and post-restore recovery in `docs/evidence/production_proxy/monitor_*.json` and `monitor_alerts.jsonl`.

## 7. Human-decision ledger operations

### 7.1 Record format and integrity

`human_decisions.json` is a v2 ledger:

- Records form an append-only sequence starting at `sequence: 1`.
- Each record stores `previous_record_hash` (64 zeros for the first record) and `record_hash`, the SHA-256 of the canonical record payload excluding `record_hash` and `integrity`.
- `integrity` is an HMAC-SHA256 tag over `record_hash`, with `key_id = sha256(key)[:12]`. The secret key is never stored in the ledger.
- The store carries a top-level `chain_head` with the last sequence and hash.
- Reads verify the whole chain first. Any mismatch raises `LEDGER_INTEGRITY_FAILED`; `/api/decisions` then returns 503 and `/api/ready` returns 503 instead of serving unverified data. Writes also refuse to append to an invalid chain.
- Concurrent writers are serialised with a thread lock plus a lock file, and the store is replaced atomically.

This detects edits to a record, removal or reordering of records, insertion of an unsigned record, naive truncation against `chain_head`, and re-hashing without the secret key. It is **tamper-evident, not tamper-proof**: an attacker who can replace the entire ledger *and* every copy of `chain_head` with an older valid version can roll back history; an attacker who also has the HMAC key can re-sign a rewritten ledger. Anchor backups off-host or in WORM storage if rollback resistance matters. HMAC is server-side symmetric integrity, not a CA-issued or qualified electronic signature.

### 7.2 Verify

```powershell
python console\ops.py verify-ledger
python console\ops.py verify-ledger --json
```

Exit code 0 means the chain and every HMAC tag verify. Non-zero means do not serve the ledger; follow section 9.

### 7.3 Migrate legacy unsigned records

Stores written before v0.4.0 contain v1 records without chain hashes or HMAC tags. `verify-ledger` reports them as `legacy_unsigned` and fails closed. The migration is explicit and one-way; take a backup of the old file first.

```powershell
Copy-Item "$env:EVIDENCEGATE_DATA_DIR\human_decisions.json" "$env:EVIDENCEGATE_DATA_DIR\human_decisions.v1.copy.json"
python console\ops.py migrate-ledger --json
python console\ops.py verify-ledger
```

Migration preserves the old records' original timestamps and reviewer values, seals them into the signed v2 chain and marks each migrated record with `migrated_from_v1_at_utc`. It records that these were legacy records; it does not invent evidence that they were signed at the time they were created.

### 7.4 Backup

```powershell
python console\ops.py backup --out D:\EvidenceGate\backups\2027-01-01T120000Z
```

`--out` must be empty or absent; the CLI refuses to overwrite an existing backup directory. A backup contains the ledger file and a manifest with the ledger digest, record count, `head_hash`, `key_id` and a signed manifest. Back up `users.json` and your secret-manager entry separately. The secret key is **not** in the backup: without the same key, a restored ledger cannot verify.

Schedule backups before and after maintenance, after every recorded decision that matters, and at least daily if the ledger changes. Copy backups off the console host; a backup on the same disk does not survive ransomware or disk loss. The rehearsal recorded in `docs/evidence/production_proxy/production_mode_verification.json` copies a backup to a separate volume (`E:`) and verifies its SHA-256 digest; that is a separate-volume drill on the same host, **not** a true second-machine restore. The pilot acceptance checklist keeps true off-host backup/restore as an open gate before real-data use.

### 7.5 Restore

```powershell
python console\ops.py restore D:\EvidenceGate\backups\2027-01-01T120000Z --yes
python console\ops.py verify-ledger
```

Restore validates the manifest, file digest, record chain, `chain_head` and HMAC with the configured key before replacing the live ledger. It keeps the previous live file as `human_decisions.pre_restore_<UTC>.json` so an operator can inspect it. Without `--yes` the command only prints a warning and exits 2. The 2027-01-01 rollback/tamper drill tampered the live ledger, confirmed `/api/ready` returned 503 and monitor raised `ledger_integrity_failed`/`readiness_failed`, then restored the verified backup from the separate-volume copy, matched `head_hash` and returned readiness to 200; see `docs/evidence/production_proxy/production_mode_verification.json`.

## 8. Routine operations

- **Password reset:** `python console\ops.py set-password --username <name>`; the user's existing sessions are invalidated on next request because the session record no longer matches the user's stored password state. In practice, ask the user to sign in again.
- **Disable / re-enable:** `python console\ops.py disable-user --username <name>` and `enable-user`. Disabling takes effect on the next request.
- **Audit events:** `audit_events.jsonl` receives `login_succeeded`, `login_failed`, `login_throttled`, `logout`, `access_denied`, `csrf_failed`, `origin_rejected`, `decision_recorded`, `internal_error`, `server_started` and `server_stopped`. Passwords and raw session tokens are never written. The console does not rotate this file; use your log shipper or copy-truncate rotation during a maintenance window, and never rotate `human_decisions.json` by truncation.
- **Pilot feedback:** record every pilot issue with `python console\feedback.py add` using its `trace_id`, `run_id`, packet hash and failure category; triage it to a root-cause category and link an eval case before marking it `fixed` or `verified`; export eval-ready records with `python console\feedback.py export --only-eval-ready`. See `docs/pilot_acceptance.md` for the weekly review and exit criteria.
- **Key rotation:** there is no automatic re-signing tool. Rotating `EVIDENCEGATE_SECRET_KEY` breaks verification of every existing record. Plan rotation as an explicit archival step: export the old ledger and old key to restricted archival storage, then start a new ledger with the new key and document the cut-over. Backups remain restorable only with the key that signed them.
- **Upgrades:** stop the console, back up the data directory, deploy the new code, run the full test suite, then start the console and check `/api/ready` and `verify-ledger`. Do not run two versions against the same data directory.
- **Cleanup:** do not delete `human_decisions.pre_restore_*.json`, backups or `audit_events.jsonl` without a retention policy. The development `audit_signing.key` is not used in production.

## 9. Incident response

### Ledger verification fails (`LEDGER_INTEGRITY_FAILED` / `/api/ready` 503)

1. Treat the console as fail-closed; do not bypass verification, edit the ledger by hand to silence an error, or delete `chain_head`.
2. Preserve the live file and the audit log: copy `human_decisions.json` and `audit_events.jsonl` to a protected evidence directory.
3. Run `python console\ops.py verify-ledger --json` and record the exact `errors` (for example `RECORD_HASH_MISMATCH`, `SIGNATURE_INVALID`, `CHAIN_HEAD_SEQUENCE_MISMATCH`, `KEY_ID_MISMATCH`).
4. Check for an operational cause first: wrong or rotated `EVIDENCEGATE_SECRET_KEY`, a truncated/edited file, a partial copy, disk corruption, or a restore from the wrong backup.
5. Restore only from a backup that passes `restore` verification. If no verified backup exists, do not resume recording decisions into the corrupted store; escalate to the ledger owner and preserve both files for investigation.
6. Record the incident, the recovery point (restored `head_hash`) and any decisions that may need to be re-recorded by the named reviewer.

### Suspected credential compromise

Disable the account (`disable-user`), preserve `audit_events.jsonl`, review login and `access_denied` events, reset the password, and rotate the console secret only with the archival cut-over described above. If the signing key itself was exposed, treat every record signed with that key as untrusted until it has been reviewed and re-attested.

### Suspected server or host compromise

Take the host off the network, preserve the data directory and logs, rotate the HMAC key and console credentials, and rebuild from a known-good backup. Treat any decision written while an attacker had write access to the ledger or key as untrusted.

## 10. Known production boundaries

- Single-tenant, single-process deployment; no SSO/SAML, MFA, SCIM or multi-worker shared session store.
- Local JSON files, not a transactional database; the ledger is tamper-evident, not WORM or externally time-stamped.
- HMAC-SHA256 integrity with a server-side symmetric key; not an X.509 / eIDAS / CA-issued signature.
- Login throttle is in-memory per process and resets on restart; put a rate limit at the reverse proxy as well.
- The public `/api/ready` probe is deliberately sanitised; use `ops.py readiness --json` for diagnostics.
- The console accepts synthetic DemoCo fixtures and caller-supplied claim JSON. A live Omega run sends claim text to the configured model provider; do not put client personal data into the console without a data-processing review.
- The static UI uses a single-file inline script/style design, so the CSP allows `'unsafe-inline'`; `frame-ancestors 'none'` and `X-Frame-Options: DENY` block framing, and all dynamic HTML is escaped in `console/index.html`, but this is not a substitute for a full XSS audit.
- The browser verification scripts require `CONSOLE_USERNAME` and `CONSOLE_PASSWORD` for an enabled account. `verify_durable_live.mjs` requires an `operator` account and a configured live model; `verify_console.mjs` requires a `reviewer` account and writes test decisions to the data directory you point it at. Never run them against the production data directory.
- The monitor script and alert drill are implemented and tested, but a real production paging channel and installed 60-second scheduler are deployment responsibilities; the rehearsal used a local self-signed TLS certificate and separate-volume backup copy on the same host, not a true second machine.
- Provider token usage is captured in `cost_summary_v1`; the gateway does not currently return `cost_usd`, so cost stays `null` until reconciled against provider billing.

## 11. Verification checklist before go-live

- [ ] `python -m unittest discover -s tests` passes (67 tests in the current build).
- [ ] `EVIDENCEGATE_ENV=production`, `EVIDENCEGATE_SECRET_KEY` set from a secret manager, `EVIDENCEGATE_DATA_DIR` outside the repository.
- [ ] One enabled `reviewer`, one enabled `operator`, no shared accounts; passwords at least 12 characters, stored hashed.
- [ ] Console bound to loopback behind TLS proxy; proxy preserves `Host`; `Secure` cookie observed in the browser.
- [ ] `ops.py readiness --json` returns `ok: true`; `/api/health` and `/api/ready` return 200 through the proxy.
- [ ] `verify-ledger` passes; backup created, copied to a second machine or protected object storage, and test-restored with the same key.
- [ ] `audit_events.jsonl` receives events and is covered by log retention.
- [ ] Browser check on a non-production data directory passes with a reviewer account; `/api/decisions` without a session returns 401; a viewer or operator session receives 403 on `POST /api/decisions/record`; missing CSRF token receives 403.
- [ ] `console\monitor.py` is scheduled every 30–60 seconds; baseline cycle is clean; a test alert reaches the real paging channel; ledger/readiness/CSRF alert drill is recorded.
- [ ] `console\feedback.py` has a named owner; the first pilot issue can be added with `trace_id`, `run_id`, packet hash and failure category, triaged and linked to an eval case.
- [ ] `docs/pilot_acceptance.md` is signed, including the open gates for true off-host backup and provider cost reconciliation.
- [ ] Incident contacts and the restore procedure in section 9 are understood by the on-call operator.
