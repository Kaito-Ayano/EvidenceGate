# EvidenceGate Omega agent

A small Omega wrapper around the deterministic Python core. The agent does not calculate accounting answers itself; it calls the `review_claim` tool and reports the packet's verdict.

## Commands

```powershell
npm install
npm run typecheck
npm run smoke

# Live model run: pick a route your Omega installation supports.
$env:OMEGA_MODEL = "provider:model"
npm run agent -- --claim-id EXP-0001
npm run agent -- --claim-file ../examples/claim_unseen_clean_server.json
```

`npm run smoke` runs without an API key and does not pretend to be a live model review. It checks the tool registry against the real Python core, including a bundled case and an unseen claim file.

## Durable runs

```powershell
npm run durable -- start --claim-id EXP-0001 --paused
npm run durable -- list
npm run durable -- status --run-id <id>
npm run durable -- resume --run-id <id>
```

Runs are stored in `.omega/durable_runs.json` (gitignored). `start` without `--paused` and `resume` need a live model for a real review; submitting paused, listing and checking status work without one. Pass `--model provider:model` to override `OMEGA_MODEL`.

## Environment

See `../.env.example`. Important variables:

- `OMEGA_MODEL`: a route Omega can resolve; without it, the runtime uses the `echo` provider for smoke tests only.
- `OMEGA_MODEL_BASE_URL`, `OMEGA_MODEL_API_KEY`, `OMEGA_MODEL_PROVIDER_ID`: gateway route, if used.
- `EVIDENCE_GATE_PYTHON`: optional override for the Python interpreter used by the bridge.
- `EVIDENCE_GATE_TRACE=1`: add `--trace` to the Python CLI call; needs `FI_API_KEY` and `FI_SECRET_KEY`.

The bridge picks the repository `.venv` Python when present, otherwise `python` on `PATH`. All paths resolve relative to the repository root, not the shell's current directory.