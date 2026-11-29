#!/usr/bin/env python3
"""Guardian 360 V3.1: local-only, read-only five-chain live smoke acceptance.

This proves only that the current LOCAL app can use configured providers for a
bounded public-address scan. It does not prove global asset/NFT completeness,
pricing accuracy, production safety, or successful production deployment.

Credential is entered on the terminal and kept only in process memory. No key,
wallet, URL, token contract, value, provider body or response payload is logged.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

CHAINS = ("ethereum", "bsc", "base", "arbitrum", "avalanche")
CHAIN_IDS = {"ethereum": 1, "bsc": 56, "base": 8453, "arbitrum": 42161, "avalanche": 43114}
PUBLIC_REFERENCE = "0xd8da6bf26964af9d7eed9e03e53415d37aa96045"
ROUTES = {"/api/health", "/api/chains", "/api/scan", "/api/inventory/continue"}


def safe_summary(chain: dict) -> dict:
    """Create an allowlisted metadata-only summary, never financial data."""
    cov = chain.get("coverage") if isinstance(chain.get("coverage"), dict) else {}
    sources = cov.get("inventory_sources")
    if not isinstance(sources, list):
        sources = []
    src = next((s for s in sources if isinstance(s, dict) and s.get("name") == "alchemy"), None)
    src = src or {}
    count = src.get("pages_fetched")
    if not isinstance(count, int) or isinstance(count, bool) or not 0 <= count <= 80:
        count = None
    state = src.get("state")
    if state not in ("exhausted", "partial", "unavailable", "not_configured"):
        state = "UNKNOWN"
    # For public reporting we deliberately omit ERC-20 contracts, token symbols,
    # quantities, values and raw provider error messages.
    row = {
        "chain": str(chain.get("chain", "UNKNOWN")),
        "chain_id_match": chain.get("chain_id") == CHAIN_IDS.get(chain.get("chain")),
        "native_rpc_verified": chain.get("native_status") == "verified",
        "alchemy_state": state,
        "alchemy_pages_fetched": count,
        "alchemy_next_page_available": bool(src.get("next_page_params")),
        "alchemy_observations": src.get("observations") if isinstance(src.get("observations"), int) else None,
        "asset_rows_displayed": len(chain.get("tokens") or []),
        "nft_rows_displayed": len(chain.get("nft_assets") or []),
        "inventory_status": str(cov.get("inventory_status") or "UNKNOWN")[:100],
        "nft_coverage_verified": False,
        "global_asset_completeness_verified": False,
    }
    # Preserve only an enumerated, credential-free provider failure code.
    # httpx exception text contains credential-bearing URLs: never surface it.
    if state == "unavailable":
        reason = src.get("reason")
        if isinstance(reason, str) and re.fullmatch(
            r"UPSTREAM_HTTP_[0-9]{3}|UPSTREAM_TIMEOUT|UPSTREAM_INVALID_RESPONSE|"
            r"UPSTREAM_RUNTIME_ERROR|[A-Za-z]{1,40}_UPSTREAM_ERROR", reason
        ):
            row["alchemy_error_code"] = reason
        else:
            row["alchemy_error_code"] = "UPSTREAM_UNCLASSIFIED"
    return row


def decide(rows: list[dict]) -> tuple[str, list[str]]:
    blockers = []
    for row in rows:
        if not row["chain_id_match"]:
            blockers.append(row["chain"] + ":CHAIN_ID_MISMATCH")
        if not row["native_rpc_verified"]:
            blockers.append(row["chain"] + ":RPC_NOT_VERIFIED")
        if row["alchemy_state"] not in ("exhausted", "partial"):
            blockers.append(row["chain"] + ":ALCHEMY_INVENTORY_UNAVAILABLE")
    status = "HOLD_PROVIDER_OR_RPC" if blockers else "FIVE_CHAIN_LOCAL_SOURCE_SMOKE_PASS_NOT_RELEASE"
    return status, blockers


def source_hash(work: Path) -> str:
    digest = hashlib.sha256()
    for part in ("backend/main.py", "backend/public_api.py", "backend/alchemy_inventory_v31.py", "docs/app.js"):
        digest.update(part.encode())
        digest.update((work / part).read_bytes())
    return digest.hexdigest()


def atomic_report(root: Path, report: dict) -> Path:
    folder = root / "reports/v3.1-live"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "STEP19_LOCAL_E2E_LATEST.json"
    fd, temp = tempfile.mkstemp(dir=folder, prefix=".step19-", suffix=".tmp")
    try:
        os.chmod(temp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, ensure_ascii=True)
            handle.write("\n")
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return path


def update_handoff(root: Path, status: str) -> None:
    handoff = root / "handoff/HANDOFF_LATEST.md"
    handoff.parent.mkdir(parents=True, exist_ok=True)
    before = "<!-- G360_V31_STEP19_BEGIN -->"
    after = "<!-- G360_V31_STEP19_END -->"
    old = handoff.read_text(encoding="utf-8") if handoff.exists() else ""
    if before in old:
        if after not in old.split(before, 1)[1]:
            raise RuntimeError("HANDOFF_MARKERS_BROKEN")
        a, rem = old.split(before, 1)
        _, b = rem.split(after, 1)
        old = a.rstrip() + b
    section = (
        f"\n\n{before}\n## V3.1 Step19 — Local five-chain API smoke\n"
        f"- Updated: {datetime.now(timezone.utc).isoformat()}\n"
        f"- Decision: {status}\n"
        f"- Scope: five-chain local read-only scan; NOT full asset/NFT acceptance\n"
        f"- Report: reports/v3.1-live/STEP19_LOCAL_E2E_LATEST.json\n"
        f"- Code: worktrees/v31-p0-reconcile (same active development branch)\n"
        f"- Credentials and wallet balances: NOT SAVED in report\n"
        f"- Next: inspect chain blockers, independently reconcile positive holdings at a pinned chain/block, review/commit code\n"
        f"- GitHub push: NO; Production release: HOLD\n{after}\n"
    )
    handoff.write_text(old.rstrip() + section, encoding="utf-8")


async def run_app(work: Path, public_address: str) -> dict:
    import httpx

    os.environ["GUARDIAN_PUBLIC_ENABLE_SCAN"] = "true"
    os.environ["G360_ALCHEMY_INVENTORY_ENABLE"] = "true"
    os.environ["G360_ALCHEMY_TOKEN_CHAINS"] = ",".join(CHAINS)
    # Alchemy RPC was verified on all five networks in the prior capability test.
    os.environ["G360_ALCHEMY_RPC_ENABLE"] = "true"
    # Bounded local smoke. Never represent this as an exhaustive asset inventory.
    os.environ["MAX_TOKEN_PAGES"] = "3"
    os.environ["MAX_TX_PAGES"] = "1"
    os.environ["APPROVAL_LOG_LOOKBACK_BLOCKS"] = "32"

    sys.path.insert(0, str(work / "backend"))
    import main  # type: ignore
    import public_api  # type: ignore

    # Disable optional local aggregate scan analytics for this test.
    main.record_aggregate_scan = lambda: None
    actual_routes = {r.path for r in public_api.app.routes}
    if actual_routes != ROUTES:
        return {"status": "HOLD_READONLY_ROUTE_MISMATCH", "blockers": ["UNEXPECTED_PUBLIC_ROUTE"], "chains": []}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=public_api.app),
                                 base_url="http://guardian360.local", timeout=118) as client:
        h = await client.get("/api/health")
        if h.status_code != 200 or "no-store" not in h.headers.get("cache-control", ""):
            return {"status": "HOLD_HEALTH_OR_PRIVACY", "blockers": ["HEALTH_OR_CACHE_HEADERS"], "chains": []}
        health = h.json()
        if (health.get("scan_enabled") is not True or health.get("wallet_signing") is not False
                or health.get("revoke_endpoints") is not False):
            return {"status": "HOLD_READONLY_GUARD", "blockers": ["PUBLIC_GUARD_FAILED"], "chains": []}
        listing = await client.get("/api/chains")
        if listing.status_code != 200:
            return {"status": "HOLD_CHAIN_LIST", "blockers": ["CHAIN_LIST_HTTP"], "chains": []}
        chain_rows = listing.json().get("chains") or []
        if {x.get("key"): x.get("chain_id") for x in chain_rows if isinstance(x, dict)} != CHAIN_IDS:
            return {"status": "HOLD_CHAIN_LIST", "blockers": ["CHAIN_LIST_MISMATCH"], "chains": []}
        scan = await client.post("/api/scan", json={"address": public_address, "chains": list(CHAINS)})
        if scan.status_code != 200:
            return {"status": "HOLD_LOCAL_SCAN_HTTP", "blockers": ["LOCAL_SCAN_HTTP_" + str(scan.status_code)], "chains": []}
        result = scan.json()
    chains = result.get("chains")
    if not isinstance(chains, list) or [c.get("chain") for c in chains] != list(CHAINS):
        return {"status": "HOLD_RESPONSE_SCHEMA", "blockers": ["SCAN_CHAIN_LIST_MISMATCH"], "chains": []}
    if result.get("summary", {}).get("security_clearance") is not False:
        return {"status": "HOLD_UNSAFE_CLEARANCE", "blockers": ["UNSAFE_SECURITY_CLAIM"], "chains": []}
    if not isinstance(result.get("intelligence_v31"), dict):
        return {"status": "HOLD_MISSING_EVIDENCE", "blockers": ["MISSING_V31_EVIDENCE"], "chains": []}
    rows = [safe_summary(c) for c in chains]
    status, blockers = decide(rows)
    return {"status": status, "blockers": blockers, "chains": rows,
            "more_than_one_alchemy_page_observed": any((r["alchemy_pages_fetched"] or 0) > 1 for r in rows),
            "global_asset_completeness_verified": False,
            "onchain_vs_explorer_independent_match": "NOT_TESTED",
            "nft_holdings_independent_match": "NOT_TESTED"}


def self_test() -> int:
    sample = {"chain": "avalanche", "chain_id": 43114, "native_status": "verified",
              "tokens": [{"contract": "DO_NOT_LOG", "raw_balance": "SECRET"}],
              "nft_assets": [], "coverage": {"inventory_status": "SOURCE_PAGES_EXHAUSTED_NOT_GLOBAL",
                                            "inventory_sources": [{"name": "alchemy", "state": "partial",
                                                                   "pages_fetched": 2,
                                                                   "next_page_params": {"pageKey": "PRIVATE_CURSOR"}}]}}
    row = safe_summary(sample)
    assert row["alchemy_state"] == "partial" and row["alchemy_pages_fetched"] == 2
    assert "PRIVATE_CURSOR" not in json.dumps(row)
    assert "DO_NOT_LOG" not in json.dumps(row) and "SECRET" not in json.dumps(row)
    status, blockers = decide([row])
    assert status == "FIVE_CHAIN_LOCAL_SOURCE_SMOKE_PASS_NOT_RELEASE" and not blockers
    row["chain_id_match"] = False
    status, blockers = decide([row])
    assert status.startswith("HOLD") and blockers == ["avalanche:CHAIN_ID_MISMATCH"]
    print("STEP19 OFFLINE SELF-TEST: PASS")
    return 0


def main_cli() -> int:
    if len(sys.argv) == 2 and sys.argv[1] == "--self-test":
        return self_test()
    if len(sys.argv) != 2:
        print("USAGE: python qa/live_e2e_v31.py --self-test | <workspace-root>")
        return 2
    root = Path(sys.argv[1]).expanduser().resolve()
    work = root / "worktrees/v31-p0-reconcile"
    if not (work / "backend/alchemy_inventory_v31.py").is_file():
        print("STOP: Current V3.1 Alchemy source not found")
        return 2
    branch = subprocess.run(["git", "-C", str(work), "branch", "--show-current"],
                            capture_output=True, text=True, check=True).stdout.strip()
    if branch != "feat/v31-p0-reconcile-ada802df":
        print("STOP: Wrong V3.1 worktree branch")
        return 2

    print("Local-only five-chain live smoke test (not full asset acceptance).")
    print("Alchemy key is required. It is never printed or written to files.")
    key = getpass.getpass("Alchemy API key (hidden): ").strip()
    if not (10 <= len(key) <= 160 and re.fullmatch(r"[A-Za-z0-9_-]+", key)):
        print("STOP: Alchemy key missing or unsupported format")
        return 2
    print("Public test address (hidden). Enter for a known public reference address.")
    addr = getpass.getpass("Public EVM address (hidden, optional): ").strip()
    if not addr:
        addr = PUBLIC_REFERENCE
        subject_type = "PUBLIC_REFERENCE_ADDRESS"
    elif re.fullmatch(r"0x[0-9a-fA-F]{40}", addr):
        subject_type = "USER_SUPPLIED_PUBLIC_ADDRESS_NOT_SAVED"
    else:
        print("STOP: Not a valid public EVM address")
        return 2
    # This process sends the chosen public address to RPC/indexer providers.
    start = time.monotonic()
    os.environ["ALCHEMY_API_KEY"] = key
    key = ""
    try:
        report = asyncio.run(run_app(work, addr))
    except Exception as exc:
        # Deliberately never print str(exc) because upstream URL may carry a key.
        report = {"status": "HOLD_LOCAL_RUNTIME_ERROR",
                  "blockers": ["RUNTIME_" + type(exc).__name__[:40]], "chains": []}
    finally:
        os.environ.pop("ALCHEMY_API_KEY", None)
        os.environ.pop("G360_ALCHEMY_INVENTORY_ENABLE", None)
        os.environ.pop("G360_ALCHEMY_TOKEN_CHAINS", None)
        os.environ.pop("G360_ALCHEMY_RPC_ENABLE", None)
        addr = ""
    report.update({"schema": "guardian360.v31.local-smoke.1",
                   "checked_utc": datetime.now(timezone.utc).isoformat(),
                   "subject_scope": subject_type,
                   "read_only": True,
                   "reported_financial_data": False,
                   "five_chain_source_smoke_only": True,
                   "production_release": "HOLD",
                   "source_sha256": source_hash(work),
                   "duration_seconds": round(time.monotonic() - start, 1)})
    out = atomic_report(root, report)
    update_handoff(root, report["status"])
    print("STATUS:", report["status"])
    for row in report.get("chains", []):
        print(f"{row['chain'].upper()}: RPC={'PASS' if row['native_rpc_verified'] else 'HOLD'} | "
              f"ALCHEMY={row['alchemy_state']} | PAGES={row['alchemy_pages_fetched']} | "
              f"ASSET_ROWS={row['asset_rows_displayed']} | INVENTORY={row['inventory_status']}")
    for issue in report.get("blockers", []):
        print("BLOCKER:", issue)
    print("REPORT:", out)
    print("KEY SAVED: NO | WALLET/BALANCES SAVED: NO | NO PUSH | NO DEPLOY")
    print("RELEASE: HOLD (independent asset/NFT verification still required)")
    return 0 if report["status"] == "FIVE_CHAIN_LOCAL_SOURCE_SMOKE_PASS_NOT_RELEASE" else 3


if __name__ == "__main__":
    raise SystemExit(main_cli())
