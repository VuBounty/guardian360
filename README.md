# GUARDIAN 360 V3.1 — Public Read-Only Beta

**No Wallet Connection. Just an Address.** Five EVM mainnets: Ethereum, BNB Smart Chain,
Base, Arbitrum One and Avalanche C-Chain. Public scanning is read-only: never provide
private keys, seed phrases, approvals or signatures.

- **Public application URL (verify release gates before sharing):** https://vubounty.github.io/guardian360/
- **Open-source repository:** https://github.com/VuBounty/guardian360
- **Public API health:** https://guardian360-vubounty-readonly.onrender.com/api/health
- **Frozen V3.1 RC source commit:** `314b43e57d955b1c004eb34fefea2e12bb92f001`
- **Release ID:** `V31_PUBLIC_BETA_314b43e`

## What it does
Enter a PUBLIC EVM address, choose which of five supported chains to examine, and
EXPLORE. The report retains unpriced/unrecognised assets and shows evidence,
network-specific source coverage, and separately labelled risk/DEX observations.
Source continuation is explicitly unverified until on-chain rechecked.

## Important limits
- Provider discovery can be incomplete; **0 found** is not proof of no assets.
- Approvals, NFT ownership, spam/phishing and behavioral assessment are partial.
- GoPlus security signals do **not** certify safety; unassessed means unassessed.
- A DEX liquidity/price observation is indicative; not a guaranteed sale price and
  not automatically counted toward trusted USD totals.
- This software has **not received an independent security audit**.
- No wallet connection, signing, transaction or public revoke workflow.

## Release architecture
- GitHub Pages publishes `docs/` from `main` with `.github/workflows/pages.yml`.
- Render runs `backend/public_api.py` from `main`; `autoDeployTrigger` is off.
- Backend release ID must EXACTLY match `docs/config.js` and a read-only `/api/health`.
- `ALCHEMY_API_KEY` is configured **server side** in Render Dashboard; never commit it.
- Source changes require PR review and CI. A passing CI test is not an audit.
