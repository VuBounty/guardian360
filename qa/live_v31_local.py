#!/usr/bin/env python3
"""Run a bounded live scan against local GUARDIAN360 public ASGI app.

Never stores the scanned public address, balances, token identities or raw scan response.
No wallet connection/signing/revoke, no GitHub or Render writes.
"""
from __future__ import annotations
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ['G360_LIVE_OUT'])
ADDRESS = os.environ.get('G360_LIVE_WALLET', '')
CHAINS = ('ethereum', 'bsc', 'base', 'arbitrum')
CHAIN_IDS = {'ethereum': 1, 'bsc': 56, 'base': 8453, 'arbitrum': 42161}
EXPECTED_ROUTES = {'/api/health', '/api/chains', '/api/scan', '/api/inventory/continue'}

if not re.fullmatch(r'0x[0-9a-fA-F]{40}', ADDRESS):
    raise SystemExit('STOP: Enter a valid PUBLIC EVM address (never a private key).')

os.environ['GUARDIAN_PUBLIC_ENABLE_SCAN'] = 'true'  # Process-local only; never deploy.
sys.path.insert(0, str(ROOT / 'backend'))

import httpx  # noqa: E402
import main  # noqa: E402
import public_api  # noqa: E402

main.record_aggregate_scan = lambda: None  # No local scan analytics for acceptance.


def source_digest():
    h = hashlib.sha256()
    for path in ['backend/main.py', 'backend/public_api.py', 'backend/intelligence_v31.py']:
        h.update(path.encode())
        h.update((ROOT / path).read_bytes())
    return h.hexdigest()


async def measure():
    routes = {route.path for route in public_api.app.routes}
    if routes != EXPECTED_ROUTES:
        raise ValueError('PUBLIC_ROUTES_DO_NOT_MATCH_READONLY_ALLOWLIST')
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=public_api.app),
        base_url='http://guardian360.local', timeout=110.0,
    ) as client:
        h = await client.get('/api/health')
        if h.status_code != 200:
            raise RuntimeError('LOCAL_HEALTH_HTTP_ERROR')
        health = h.json()
        if not (health.get('scan_enabled') is True
                and health.get('wallet_signing') is False
                and health.get('revoke_endpoints') is False):
            raise ValueError('PUBLIC_READONLY_GATE_FAILED')
        if 'no-store' not in h.headers.get('cache-control', ''):
            raise ValueError('PRIVATE_CACHE_HEADER_MISSING')
        response = await client.post('/api/scan', json={
            'address': ADDRESS, 'chains': list(CHAINS),
        })
        if response.status_code != 200:
            raise RuntimeError(f'LOCAL_SCAN_HTTP_{response.status_code}')
        payload = response.json()
    results = payload.get('chains')
    if (str(payload.get('address', '')).lower() != ADDRESS.lower()
            or not isinstance(results, list)
            or [c.get('chain') for c in results] != list(CHAINS)):
        raise ValueError('SCAN_CHAIN_OR_ADDRESS_MISMATCH')
    if payload.get('summary', {}).get('security_clearance') is not False:
        raise ValueError('UNSAFE_SECURITY_CLEARANCE_CLAIM')
    if not isinstance(payload.get('intelligence_v31'), dict):
        raise ValueError('MISSING_V31_EVIDENCE')
    rows, blockers = [], []
    for c in results:
        key = c['chain']
        coverage = c.get('coverage') or {}
        sources = coverage.get('inventory_sources') or []
        if c.get('chain_id') != CHAIN_IDS[key]:
            blockers.append(f'{key}:CHAIN_ID_MISMATCH')
        if c.get('native_status') != 'verified':
            blockers.append(f'{key}:RPC_NOT_VERIFIED')
        if not sources or not any(s.get('state') not in ('unavailable', 'not_configured') for s in sources):
            blockers.append(f'{key}:NO_AVAILABLE_INVENTORY_SOURCE')
        rows.append({
            'chain': key,
            'rpc_status': c.get('native_status'),
            'inventory_status': coverage.get('inventory_status', 'UNKNOWN'),
            'erc20_rows': len(c.get('tokens') or []),
            'nft_rows': len(c.get('nft_assets') or []),
            'inventory_sources': [{'name': s.get('name'), 'state': s.get('state')}
                                  for s in sources],
        })
    return {'status': 'HOLD_PROVIDER_COVERAGE' if blockers else 'STRUCTURAL_LIVE_PASS_NOT_RELEASE',
            'chains': rows, 'blockers': blockers,
            'scope': 'ONE PUBLIC ADDRESS; SOURCE COVERAGE NOT GLOBAL COMPLETENESS',
            'release': 'HOLD; NO DEPLOYMENT'}


def main_cli():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(OUT.parent, 0o700)
    t0 = time.monotonic()
    try:
        report = asyncio.run(measure())
    except Exception as exc:
        report = {'status': 'LIVE_CHECK_FAILED', 'error_type': type(exc).__name__,
                  'error_code': str(exc) if str(exc).startswith(('LOCAL_', 'PUBLIC_', 'SCAN_', 'MISSING_', 'UNSAFE_')) else 'UNAVAILABLE',
                  'release': 'HOLD; NO DEPLOYMENT'}
    report.update({'checked_utc': datetime.now(timezone.utc).isoformat(),
                   'worktree_head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                   'source_sha256': source_digest(),
                   'duration_seconds': round(time.monotonic() - t0, 1),
                   'no_wallet_or_balances_recorded': True})
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', prefix='.v31-',
                                     suffix='.tmp', dir=OUT.parent, delete=False) as fp:
        os.chmod(fp.name, 0o600)
        json.dump(report, fp, indent=2)
        fp.write('\n')
        tmp = fp.name
    os.replace(tmp, OUT)
    print('STATUS:', report['status'])
    for row in report.get('chains', []):
        print(f"{row['chain']}: RPC={row['rpc_status']}; ERC20={row['erc20_rows']}; NFT={row['nft_rows']}; INVENTORY={row['inventory_status']}")
    for issue in report.get('blockers', []):
        print('BLOCKER:', issue)
    print('REPORT:', OUT)
    print('NO PUSH | NO DEPLOY | NO WALLET SIGNING | NO SAFETY CERTIFICATION')
    return 0 if report['status'] == 'STRUCTURAL_LIVE_PASS_NOT_RELEASE' else 3


if __name__ == '__main__':
    sys.exit(main_cli())
