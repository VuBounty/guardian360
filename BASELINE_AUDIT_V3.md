# GUARDIAN 360 — V3.0 Baseline Audit (27 November 2026)

## Source identity & confidence

- **Live GitHub HEAD on 27/11/2026: NOT VERIFIED.** GitHub fetch failed in this execution environment (DNS/network unavailable); the web retrieval path also could not fetch repository source.
- **Live Render deployment identity: NOT VERIFIED.** No production API handshake or raw-live on-chain reconciliation has been performed here.
- **Local reconstructible source:** `GUARDIAN360_V26_LIVE_READONLY_RELEASE.zip` (6 Nov) plus both patches from `GUARDIAN360_V261_RELEASE_KIT_FIXED.zip` (6 Nov). Both patches passed `git apply --check` on that saved snapshot. This is a **historical candidate**, not proof of production HEAD. The November 6 user terminal output reported a successful V2.6 frontend push at `2bbde32`; it does not attest to today's HEAD.
- **Environment:** Python 3.13, pytest and Node 22; Chromium headless for static layout with no live service. No independent audit.

## High-priority findings from local reconstructed source

| Finding | Evidence from local code | Impact | Status / remedy |
|---|---|---|---|
| BA-01 | `backend/main.py` defaults to the four supported EVM chains, but `docs/app.js` selected BSC only by default. | Contradicts one-address, no-chain-selection directive. | V3 UI sends all four; actual source availability must still be checked live. |
| BA-02 | Discovery is limited by configured pages, indexer access, candidate validation budget; `backend/inventory_sources.py` explicitly reports incomplete source statuses. | A zero count could conceal unknown/dust assets. | Retained existing source states, added evidence projection; **historical zero-balance tokens not implemented**. |
| BA-03 | `asset_register` has chain-specific identity and retains some unpriced/unverified tokens. | Good reusable foundation, but no universal coverage proof. | Preserved and augmented with independent evidence-status dimensions. |
| BA-04 | `backend/public_api.py` exposes four read-only routes; no public revoke routes. | Public API boundary works in unit tests. | Preserved. Need independent deployment pen-test. |
| BA-05 | `docs/config.js` contained a release pin placeholder in the archived snapshot. | Cannot assume frontend/API are synchronized. | V3 candidate *intentionally* fails closed on unmatched release ID. |
| BA-06 | `backend/main.py` code inspection used `latest` rather than the captured block for `eth_getCode`. | Mixed-state results across one chain. | Changed to pinned block and added conservative code/authority hints. |
| BA-07 | Existing heuristic review reasons and balance/price evidence can be confused by casual users. | Unpriced or high allowance is not evidence of scam. | Added seven-state claims and plain-English explanation; no definitive safety conclusions. |
| BA-08 | `backend/main.py` still contains legacy internal revoke endpoints, but the public ASGI instance does not route them. | Internal code remains a potential maintenance surface even though public routes are read-only. | Public boundary regression checks pass; code separation remains a future security refactor. |
| BA-09 | `backend/requirements-public.txt` permits broad dependency version updates; per-process in-memory public rate limiter. | Supply-chain and abuse protection require review. | OPEN. Exact production dependency lock, SCA and shared rate limit required. |
| BA-10 | V2.6.1 source inventory depends on live Blockscout/Moralis configuration; Nov 6 observed three networks without active inventory indexers. | A single address cannot be assumed globally discoverable. | OPEN for live provider configuration and benchmark. |

## Staged capability truth table (all 16 modules)

| ID | Verified from this local candidate | Not completed / not established |
|---|---|---|
| G01 | Auto-scope four *existing* EVM chains through V3 frontend | Additional chains, live availability |
| G02 | Existing bounded inventory and retention, explicit pagination | Explorer-grade historical and exhaustive asset discovery |
| G03 | Bounded transaction collection inherited | Deep unlimited transaction indexing |
| G04 | Bounded current allowance probes inherited | Full historical approvals and complete Permit2/NFT discovery |
| G05 | On-chain code observation parser at scan block | Full proxy/bytecode decompilation, external audit |
| G06 | EIP-1967 implementation/admin **storage hints** | Verified legal/technical authority chain |
| G07 | No live sellability verification | Liquidity, taxes, honeypot simulation |
| G08 | No verified fund-flow graph | Full provenance tracing |
| G09 | No wallet-cluster proof | Multi-signal confidence-scored clustering |
| G10 | No full protocol position inventory | DeFi position discovery |
| G11 | No verified bridge flow reconciliation | Cross-chain bridge intelligence |
| G12 | No official issuer registration verification | Corporate/token issuer authentication |
| G13 | Existing bounded heuristics | Defensible contract behavioral pattern model |
| G14 | Seven-state evidence projection over available scan facts | Independent live source cross-verification |
| G15 | Per-chain source status and conservative coverage | Empirically measured completeness |
| G16 | Deterministic human-readable summary | Calibrated language UX evaluation on real users |

## Validated offline tests

- Python `pytest`: **149 passed** (including V2.6 and V2.6.1 legacy tests). Use of controlled stubs never proves live performance.
- Node source-level UI tests: **20/20 V2.6, 12/12 V2.6.1, 12/12 V3**.
- Chromium DOM/layout check on **1440×900** and **390×844**: 1 visible address field, 1 primary action, no required chain picker, no JS page errors, no horizontal overflow.
- The browser UI could **not** connect to the live backend in this environment and was not validated against an actual wallet/contract.
- **No code pushed, no Render deployed, public revoke unchanged.**

## Release outcome

**GO: local architecture, read-only source and regression-review candidate.**

**NO-GO: V3 production release, claims of full asset discovery, issuer authentication, wallet cluster attribution, sellability, recoverable USD, or independent security audit.**
