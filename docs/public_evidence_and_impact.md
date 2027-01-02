# Public evidence and social impact

This page records what EvidenceGate makes publicly inspectable, how someone can reproduce it, and what it does **not** claim. It is written for reviewers, auditors, students and small finance teams who want to check the work rather than trust a summary.

## What is public and reproducible

| Public asset | What it lets a reader verify | Where |
| --- | --- | --- |
| EvidenceGate v0.5.0 source and tests | 92 Python tests, deterministic packet contract, dataset-gate boundary, cost reconciliation, console security controls | This repository (`main`, tag `v0.5.0`) |
| Public synthetic fixture `public-synthetic-7` | 7/7 deterministic routing and contract outcomes across all four exits, using fully synthetic DemoCo-derived claims | [`datasets/public_synthetic_7/`](../datasets/public_synthetic_7/) |
| Dataset-gate tests and guide | AES-256-GCM envelope encryption, expiring hashed keys, single-claim slices, audit, rotation and revocation, exercised only with synthetic data | [`docs/dataset_gate.md`](dataset_gate.md), `tests/test_dataset_gate.py` |
| Deterministic core evaluation | 20/20 contract checks and 20/20 Future AGI `contains` guard cases; NLI faithfulness is reported separately and is not an accuracy score | `reports/` and [Verification recorded in this build](../README.md#verification-recorded-in-this-build) |
| QwenPaw companion edition | The earlier v0.2.0 plugin build and its static walkthrough | <https://github.com/Kaito-Ayano/EvidenceGate-QwenPaw> and <https://kaito-ayano.github.io/evidence-gate/> |
| AI Review & Evidence Kit | Open templates and worked cases for human review and sign-off of AI output | <https://github.com/Kaito-Ayano/ai-review-evidence-kit> |

A reader can clone the repository and run:

```powershell
python -m unittest discover -s tests -v
python datasets/public_synthetic_7/run_eval.py
```

No API key, model provider account or private dataset is required for those commands. The public repository ships only synthetic data. Real internship or client material is not included and is not approved for public release.

## Social impact thesis

EvidenceGate is designed as a small, inspectable public good for AI-assisted finance and audit work:

1. **Accessible governance for small teams and learners.** The deterministic core uses the Python standard library only, and the public fixture and tests run without paid tooling. That lowers the cost of studying, reproducing and adopting an evidence-first review gate.
2. **A practical check against overconfident AI in finance and audit.** The gate refuses when a controlled standard is missing, blocks automatic approval for every claim and requires a named human sign-off. It is a demonstration that useful AI does not have to persuade its way past accountability.
3. **Privacy-by-design pattern.** The optional dataset gate shows how a sensitive evaluation set can be encrypted at rest, read one allowlisted claim slice at a time, audited without logging keys or claim text, and revoked or rotated. The public tests use synthetic data so that the pattern can be inspected without exposing real records.
4. **Open teaching and review material.** Course-mapped design notes, the public fixture, threat model and the separate AI Review & Evidence Kit give students and reviewers concrete artefacts to critique and reuse under the MIT licence.

## What is not claimed

- No real client deployment, paid customer, design partner, letter of intent, download milestone, community adoption figure or measured business traction is claimed. Those are future validation gates.
- No real-world accuracy, audit assurance, statutory audit opinion, tax advice, legal advice or qualified electronic signature is claimed.
- No active 24/7 monitoring, independent penetration test, SSO/MFA, multi-tenant isolation, HSM/KMS key custody or WORM storage is claimed.
- No real, confidential or desensitised internship/client data is published in this repository. The public fixture is synthetic.

## How this will be updated

As real external evidence arrives (shadow-pilot feedback with consent, design-partner notes, corrected metrics or independent reviews), it will be added here with a date, source and scope. Until then, this page records public, reproducible artefacts and an honest impact hypothesis, not achieved commercial traction.
