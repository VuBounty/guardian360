# GUARDIAN 360 V3.0 — Development Baseline / Universal Intelligence Foundation

**NOT PRODUCTION, NOT VERIFIED AGAINST GITHUB HEAD, NOT AN INDEPENDENT AUDIT.**

Source provenance: V2.6 LIVE_READONLY_RELEASE snapshot (6 Nov 2026) + V2.6.1
backend/frontend patches in GUARDIAN360_V261_RELEASE_KIT_FIXED (6 Nov 2026),
then new V3 files. Current production HEAD on 27 Nov 2026 is **unknown**
because live GitHub/Render access was not available in this environment.
This source tree must **not** be overwritten onto the remote repository.

## Actual code changes

- `backend/subject_v3.py`: read-only on-chain account-code classification, EIP-7702
  code designation parsing and **potential** EIP-1967 storage hints at the
  verified per-chain block. SHA-256 bytecode fingerprint is *not* EVM codehash;
  a populated storage slot does *not* establish admin control.
- `backend/evidence_v3.py`: deterministic evidence projection with 7 statuses,
  chain/source/block/method/provenance, non-destructive asset retention,
  indexer conflicts, unpriced unknowns and conservative plain-English summary.
  This adds to, rather than replaces, existing scan outputs.
- `backend/main.py`: attaches `intelligence_v3` to the actual read-only scan
  result; no new signing/revoke endpoints.
- `docs/index.html`, `docs/app.js`, `docs/universal_v3.css`: one-address
  homepage, one EXPLORE button, all four networks selected automatically,
  explanation-first results, underlying Asset Register/permissions/evidence tabs
  retained. English default. No fabricated demo portfolio.
- `docs/config.js`: explicit **unmatched release ID** to fail closed before
  production reconciliation. Never change it to a guessed live release ID.
- Regression tests in `qa/test_v3_*.py` and `qa/test_v3_ui.cjs`.

## G01–G16 honest status

- G01: automatic scanning on four **configured** EVM chains (not automatic
  universal chain support, not guaranteed successful RPC).
- G02: reused token/NFT inventory with retain-unpriced/spam/cursor support;
  global completeness **not established**. Historical zero-balance token
  enumeration is **not implemented**.
- G03/G04: bounded transaction and approval scans inherited; **not complete**.
- G05/G06: partial code observation and potential EIP1967 hints; no issuer or
  effective authorization proof.
- G07–G13: sellability, on-chain flows, ownership clusters, DeFi, bridges,
  issuer authentication and behavioral inference **not implemented/verified**.
- G14: first-stage evidence schema projection; independent source checks of live
  facts not yet validated.
- G15: source pagination/coverage limitations inherited and exposed.
- G16: deterministic human-language summary (no black-box certainty claims).

## Run offline checks

```bash
python3 -m pip install -r backend/requirements.txt
python3 -m pytest -q
node qa/test_v26_ui.cjs
node qa/test_v261_ui.cjs
node qa/test_v3_ui.cjs
python3 qa/check_english_release.py
```

## Absolute release gates

1. Check exact remote GitHub main SHA and production Render health/release_id.
2. Reconcile this V3 candidate with the **actual** HEAD; abort on mismatches.
3. Confirm source configurations, RPC chain IDs, indexer pagination and
   positive token discovery on each of 4 networks using real controlled wallets.
4. Obtain real live independent EVM explorer/DeBank/Revoke.cash evidence for
   overlapping scopes; record differences instead of inventing victory claims.
5. Review SSRF, redirects, secrets, rate limits, dependencies, code supply chain,
   and RPC state consistency. Independent audit required before assurance claims.
6. Run visual QA on a real iPhone, verify no wallet prompts, and user 5–10–30 tests.
7. Stage; verify rollback; approve exact diff; publish with public revoke absent.

**No Wallet Connection. Just an Address.**
