# V3.2 RC2 — Final compatibility correction

RC1 source archive SHA-256: `e10127544e33a1f91376d46c92f267e67173ea20c211e87abaca99c46678a207`.
RC1 working tree: `4ef0cf3e63e47b7afff4309fb73d9e1be73cf352`.

Independent review: ZIP manifest 394/394, isolated native tree/index/worktree restoration exact; screenshots 20/20; original 323 Python and 58 JS checks rerun; 4 Chromium viewports; deterministic A/B for 13 scenarios verified NFT identities, balances, coverage and cursors. That A/B used typed fixtures and did not prove live provider schema compatibility.

Inherited NFT provider defect: `withMetadata=false` requests compact ownership records (`contractAddress`, `tokenId`, `balance`); the existing parser requires nested contract information and an explicit NFT standard. Such compact records are rejected. This is an independent code/contract mismatch, not proof that it was the sole cause of the earlier 50/0 live result.

Sources (reviewed 2026-12-02):
- https://raw.githubusercontent.com/alchemyplatform/alchemy-sdk-js/master/src/internal/raw-interfaces.ts (archived SDK raw ownership response types, corroborating compact shape).
- https://www.alchemy.com/docs/reference/nft-api-endpoints/nft-api-endpoints/nft-ownership-endpoints/get-nf-ts-for-owner-v-3 (typed metadata response, cached-only tokenUriTimeoutInMs=0).

Correction: request typed metadata and cache-only token URI behavior; retain page size/call bounds; cap decoded response body at 16 MiB per page; do not use images, arbitrary metadata or external token URI resources in the app. Preserve successfully parsed observations. If a plausible identity cannot be typed, expose partial source state and reason; do not guess standard or advance past the unresolved page. Re-scan after source recovery. Continuation surfaces truncation reason. Metadata payload can be larger; actual latency and compatibility must be measured. No exhaustive inventory promise. Source pages remain separate from global completeness.

Small UI fixes: resolve dangling wallet input description ID; consistent V3.2 footer and new release pin. Prior evidence retained. Prior tests updated only to reflect documented request format and new exact release identity. No new product modules, no transaction features, no changes to contract execution/authority logic. Public read-only boundary unchanged.

Before release: exact candidate QA, scoped live NFT positive control, owner visual review, accessibility and 5/10/30 review, real-device validation, explicit approval for remote integration/deploy, production full wallet/contract smoke with configured providers and verified release identity. RC2 is not a release.
