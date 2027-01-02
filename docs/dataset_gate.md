# Encrypted dataset gate

The optional dataset gate is a local envelope-encryption layer for evaluation claims that must not sit in plaintext on disk or be read in bulk. It is deliberately separate from the deterministic review core, which stays standard-library-only.

## What it does

- Encrypts a claims JSON file with a random data-encryption key (DEK) using AES-256-GCM.
- Wraps the DEK with a key-encryption key (KEK) read from `EVIDENCEGATE_VAULT_KEK` in production. Development mode may create a local `vault.key` under the gate's data directory; production refuses this fallback.
- Issues short-lived access keys to `developer` or `technical` roles. Only SHA-256 token hashes are stored in `dataset_grants.json`; raw access keys are returned once and never written to the registry or audit log.
- Returns one allowlisted claim slice per call. Bulk reads and unknown fields are rejected and audited without keys or claim text.
- Supports expiry, reissue, revocation and DEK rotation, and fails closed on tampered ciphertext or a wrong KEK.

## Install and run (synthetic fixture)

```powershell
pip install -e ".[vault]"
$env:EVIDENCEGATE_ENV = "development"
python console/dataset_gate.py encrypt-dataset --source datasets/public_synthetic_7/claims.json --dataset-id public_synthetic_approved
python console/dataset_gate.py issue-key --dataset-id public_synthetic_approved --subject dev.contractor --role developer --ttl-days 7
$env:EVIDENCEGATE_ACCESS_KEY | python console/dataset_gate.py fetch --dataset-id public_synthetic_approved --claim-id PUB-SYN-001 --fields claim_id,title,description,amount_cny --access-key-stdin
python console/dataset_gate.py verify-dataset --dataset-id public_synthetic_approved
```

For production, set `EVIDENCEGATE_ENV=production`, inject a URL-safe base64 32-byte `EVIDENCEGATE_VAULT_KEK` from a secret store, and keep `EVIDENCEGATE_DATA_DIR` outside the repository checkout. Never commit the KEK, raw access keys, vault files, grants registry or audit log.

## Security boundary

- This is a local file vault, not an HSM or KMS. A host administrator who can read the process environment or memory can access the KEK or a decrypted slice during a request.
- A stolen unexpired access key can read single-claim slices until it is revoked or expires.
- The gate does not approve a claim, does not call a model provider and does not replace human sign-off.
- The public repository ships only synthetic data. Any real, confidential or desensitised client dataset requires separate approval, custody and data-protection review before it is used with this gate.

Tests: `tests/test_dataset_gate.py`.
