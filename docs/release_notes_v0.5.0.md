# EvidenceGate v0.5.0 release notes

Release date: 2 January 2027

This is the public-safe v0.5.0 release. It brings the public repository in line with the 92-test build used for the Hong Kong AI Agent Challenge submission, without publishing any real, confidential or desensitised internship/client data.

## Highlights

- **92/92 Python tests pass, 0 skipped** on Python 3.10+ with the optional `vault` extra installed for the dataset-gate tests.
- **Optional AES-256-GCM dataset gate** in `evidence_gate/dataset_gate.py` and `console/dataset_gate.py`: KEK/DEK envelope encryption, expiring hashed access keys, single-claim field-whitelisted slices, audit without keys or claim text, reissue, revocation and DEK rotation.
- **Public synthetic fixture `public-synthetic-7`** in `datasets/public_synthetic_7/`: seven cases derived only from the bundled synthetic DemoCo fixtures, covering `human_review`, `human_signoff_candidate`, `insufficient_basis` and `out_of_scope`; 7/7 contract and routing checks pass.
- **Cost reconciliation** in `console/cost_reconcile.py` with a dated provider rate card. Estimates remain estimates; invoice reconciliation stays pending until a real provider invoice is supplied, and `cost_usd` stays `null`.
- **Full-host backup v1.1**: backup includes `users.json` and `audit_events.jsonl` with per-file SHA-256 digests; tampered auxiliary files are rejected on restore.
- **Chat-webhook monitor payloads** for Slack-compatible, Feishu/Lark, DingTalk and WeCom receivers; scheduled monitoring remains optional and is not claimed as active.
- **Public evidence and social impact page** at `docs/public_evidence_and_impact.md`; dataset-gate guide at `docs/dataset_gate.md`.

## Verification

See `docs/evidence/v0.5.0_public_test_run.md` for the recorded commands and results.

## Data and security boundary

- The public repository contains synthetic DemoCo data and the fully synthetic `public-synthetic-7` fixture only.
- No raw, real, confidential or desensitised internship/client data, vault, grants registry, access keys, KEK, recovery bundle or internal evidence files with local paths are included.
- The dataset gate is a local file vault, not an HSM/KMS. It does not approve a claim, call a model provider or replace human sign-off.
- No real-user trial, external commercial traction, independent penetration test, SSO/MFA, multi-tenant isolation, WORM storage or qualified electronic signature is claimed.

## Licence

MIT.
