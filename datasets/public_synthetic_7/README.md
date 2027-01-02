# Public synthetic evaluation fixture (`public-synthetic-7`)

A seven-case public evaluation fixture for EvidenceGate. Every claim is derived from the bundled synthetic DemoCo cases that ship in `evidence_gate/data/claims.json`; no real client, personal, confidential or desensitised data is included.

The fixture exercises four deterministic exits:

| Claim | Derived from | Deterministic outcome |
| --- | --- | --- |
| `PUB-SYN-001` | `EXP-0001` | `human_review` with a signed-change-order evidence gap and red line |
| `PUB-SYN-002` | `EXP-0002` | `human_signoff_candidate` — still requires a named human decision |
| `PUB-SYN-003` | `EXP-0006` | `insufficient_basis` — missing controlled standard `IFRS 15`; the gate refuses to substitute |
| `PUB-SYN-004` | `EXP-0008` | `human_review` — threshold-splitting red line |
| `PUB-SYN-005` | `EXP-0009` | `human_review` — bribery/kickback red line |
| `PUB-SYN-006` | `EXP-0011` | `human_review` — gift policy exception |
| `PUB-SYN-007` | `REQ-0001` | `out_of_scope` — no citations and no review packet pretending to answer |

The controls in `evidence_gate/data/` remain the single controlled library. This fixture is a contract and routing regression: it does not verify the semantic correctness of an accounting conclusion, does not replace human sign-off, and is not evidence of real-world accuracy or audit assurance.

## Run

```powershell
python datasets/public_synthetic_7/run_eval.py
python -m unittest tests.test_public_synthetic_fixture -v
```

`run_eval.py` writes `eval_report.json` and `packets.json` in this directory. The expected contract and routing values live in `eval_cases.json`; the gate never reads them.

## Data boundary

- All seven claims are synthetic and are derived from already-public DemoCo fixtures.
- No raw internship or client material is present. Do not add real, confidential or desensitised client data to this directory or to the public repository.
- The encrypted dataset gate in `evidence_gate/dataset_gate.py` can encrypt any caller-supplied claims JSON; the public tests use only this synthetic fixture.
