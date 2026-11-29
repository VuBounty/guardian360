#!/usr/bin/env python3
"""GUARDIAN 360 V3.1: safe, read-only 5-chain Alchemy capability probe.

This is a DIAGNOSTIC, not evidence of complete wallet discovery.
Use on a PUBLIC precompile address; never writes a key, wallet holdings or URLs.
No Git changes outside this QA file; no push/deploy/sign/transaction.
"""
from __future__ import annotations

import getpass
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

NETWORKS = {
    'ethereum': ('eth-mainnet', 1),
    'bsc': ('bnb-mainnet', 56),
    'base': ('base-mainnet', 8453),
    'arbitrum': ('arb-mainnet', 42161),
    'avalanche': ('avax-mainnet', 43114),
}
TEST_ADDRESS = '0x' + '0' * 39 + '1'  # public protocol precompile, NOT a user's wallet
AVAX_RPC = 'https://api.avax.network/ext/bc/C/rpc'


def rpc_call(client: httpx.Client, url: str, method: str, params: list, expected_id: int | None = None) -> dict:
    """Only status and structural evidence; never report endpoint or body, including API key."""
    try:
        response = client.post(url, json={
            'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params,
        }, headers={'Content-Type': 'application/json'}, timeout=18)
        if response.status_code != 200:
            return {'status': f'HTTP_{response.status_code}'}
        data = response.json()
        if not isinstance(data, dict):
            return {'status': 'INVALID_SCHEMA'}
        if data.get('error') is not None:
            error = data.get('error')
            code = error.get('code') if isinstance(error, dict) else None
            return {'status': 'JSONRPC_ERROR', 'error_code': code if isinstance(code, int) else None}
        result = data.get('result')
        if method == 'eth_chainId':
            if not isinstance(result, str) or not result.startswith('0x'):
                return {'status': 'INVALID_CHAIN_ID'}
            try:
                actual_id = int(result, 16)
            except ValueError:
                return {'status': 'INVALID_CHAIN_ID'}
            return {'status': 'PASS' if actual_id == expected_id else 'CHAIN_MISMATCH',
                    'chain_id': actual_id}
        if method == 'alchemy_getTokenBalances':
            if not isinstance(result, dict) or not isinstance(result.get('tokenBalances'), list):
                return {'status': 'INVALID_TOKEN_SCHEMA'}
            rows = result['tokenBalances']
            # A single page, often empty for a precompile, proves only capability/schema.
            if len(rows) > 100:
                return {'status': 'UNEXPECTED_PAGE_SIZE'}
            if any(not isinstance(x, dict) for x in rows):
                return {'status': 'INVALID_TOKEN_ROWS'}
            return {'status': 'PASS_FIRST_PAGE_ONLY',
                    'page_key_present': bool(result.get('pageKey')),
                    'observation_count': len(rows)}
        return {'status': 'UNSUPPORTED_DIAGNOSTIC_METHOD'}
    except httpx.TimeoutException:
        return {'status': 'TIMEOUT'}
    except httpx.RequestError:
        return {'status': 'NETWORK_ERROR'}
    except (ValueError, TypeError):
        return {'status': 'INVALID_RESPONSE'}


def probe(client: httpx.Client, api_key: str | None) -> dict:
    report = {
        'schema': 'guardian360.v31.provider-probe.1',
        'timestamp_utc': datetime.now(timezone.utc).isoformat(),
        'purpose': 'FIRST_PAGE_METHOD_CAPABILITY_ONLY',
        'test_subject': 'PUBLIC_PRECOMPILE_NO_USER_ADDRESS',
        'wallet_assets_verified': False,
        'asset_completeness': 'NOT_ESTABLISHED',
        'key_saved': False,
        'deployment': 'HOLD',
        'avalanche_public_rpc': rpc_call(client, AVAX_RPC, 'eth_chainId', [], 43114),
        'networks': {},
    }
    print('AVALANCHE PUBLIC RPC:', report['avalanche_public_rpc']['status'])
    if not api_key:
        for label in NETWORKS:
            report['networks'][label] = {'rpc': {'status': 'NO_ALCHEMY_KEY'},
                                         'token_api': {'status': 'NOT_TESTED'}}
            print(f'{label.upper()}: ALCHEMY_KEY_NOT_PROVIDED')
        report['decision'] = 'NEEDS_ALCHEMY_API_KEY_FOR_NETWORK_PROBE'
        return report
    for label, (network, chain_id) in NETWORKS.items():
        # Exact, pinned Alchemy hostname; no environment-driven credential sink.
        url = f'https://{network}.g.alchemy.com/v2/{api_key}'
        rpc = rpc_call(client, url, 'eth_chainId', [], chain_id)
        time.sleep(0.25)
        if rpc['status'] == 'PASS':
            tokens = rpc_call(client, url, 'alchemy_getTokenBalances',
                              [TEST_ADDRESS, 'erc20', {'maxCount': 1}])
        else:
            tokens = {'status': 'NOT_TESTED_BAD_RPC'}
        report['networks'][label] = {'rpc': rpc, 'token_api': tokens}
        print(f"{label.upper()}: RPC={rpc['status']} | TOKEN_API={tokens['status']}")
        time.sleep(0.25)
    all_good = all(
        x['rpc']['status'] == 'PASS' and x['token_api']['status'] == 'PASS_FIRST_PAGE_ONLY'
        for x in report['networks'].values()
    )
    report['decision'] = ('FIVE_CHAIN_FIRST_PAGE_METHODS_ACCESSIBLE_NOT_COMPLETE'
                          if all_good else 'PROVIDER_CAPABILITY_PARTIAL_OR_BLOCKED')
    return report


def write_report(root: Path, report: dict) -> Path:
    report_dir = root / 'reports' / 'v3.1-live'
    report_dir.mkdir(parents=True, exist_ok=True)
    out = report_dir / 'ALCHEMY_5CHAIN_LATEST.json'
    fd, temporary = tempfile.mkstemp(prefix='.alchemy-report-', dir=report_dir)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(report, fh, indent=2, ensure_ascii=True)
            fh.write('\n')
        os.chmod(temporary, 0o600)
        os.replace(temporary, out)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    handoff = root / 'handoff' / 'HANDOFF_LATEST.md'
    handoff.parent.mkdir(parents=True, exist_ok=True)
    before = '<!-- G360_ALCHEMY_PROBE_BEGIN -->'
    after = '<!-- G360_ALCHEMY_PROBE_END -->'
    old = handoff.read_text(encoding='utf-8') if handoff.exists() else ''
    if before in old:
        prefix, tail = old.split(before, 1)
        if after not in tail:
            raise RuntimeError('Handoff marker corrupted; report saved, handoff unchanged')
        suffix = tail.split(after, 1)[1]
    else:
        prefix, suffix = old.rstrip() + '\n\n', ''
    section = (
        f'{before}\n## V3.1 Alchemy 5-Chain Read-Only Probe\n'
        f'- Decision: {report["decision"]}\n'
        f'- Report: reports/v3.1-live/ALCHEMY_5CHAIN_LATEST.json\n'
        f'- Networks: Ethereum, BSC, Base, Arbitrum, Avalanche C-Chain\n'
        f'- This is provider METHOD CAPABILITY testing, NOT asset completeness.\n'
        f'- No key or user wallet recorded.\n'
        f'- V3.1 same worktree, no push, no deployment.\n'
        f'- NEXT: integrate fallback only for verified chain/method pairs; '
        f'fix coverage regressions and run ground-truth live scan.\n'
        f'{after}'
    )
    handoff.write_text(prefix + section + suffix, encoding='utf-8')
    return out


def self_test() -> None:
    calls = []
    def responder(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        payload = json.loads(req.content)
        if payload['method'] == 'eth_chainId':
            for name, (network, cid) in NETWORKS.items():
                if req.url.host == f'{network}.g.alchemy.com':
                    return httpx.Response(200, json={'jsonrpc':'2.0','id':1,'result':hex(cid)})
            return httpx.Response(200, json={'jsonrpc':'2.0','id':1,'result':'0xa86a'})
        return httpx.Response(200, json={'jsonrpc':'2.0','id':1,
                                          'result':{'tokenBalances':[], 'pageKey': None}})
    with httpx.Client(transport=httpx.MockTransport(responder)) as client:
        result = probe(client, 'TEST_PLACEHOLDER_NOT_A_REAL_KEY')
    assert result['decision'] == 'FIVE_CHAIN_FIRST_PAGE_METHODS_ACCESSIBLE_NOT_COMPLETE', result
    assert result['avalanche_public_rpc']['status'] == 'PASS'
    assert len(calls) == 11, len(calls)
    assert all(not item.get('api_key') for item in result['networks'].values())
    # Bad RPC must not masquerade as valid Token API evidence.
    def bad_rpc(req):
        return httpx.Response(200, json={'jsonrpc':'2.0','id':1,'result':'0x1'})
    with httpx.Client(transport=httpx.MockTransport(bad_rpc)) as client:
        assert rpc_call(client, AVAX_RPC, 'eth_chainId', [], 43114)['status'] == 'CHAIN_MISMATCH'
    def missing_method(req):
        return httpx.Response(200, json={'jsonrpc':'2.0','id':1,
                                          'error':{'code':-32601, 'message':'missing'}})
    with httpx.Client(transport=httpx.MockTransport(missing_method)) as client:
        x = rpc_call(client, 'https://eth-mainnet.g.alchemy.com/v2/REDACTED',
                     'alchemy_getTokenBalances', [TEST_ADDRESS, 'erc20', {'maxCount':1}])
        assert x == {'status':'JSONRPC_ERROR','error_code':-32601}
    print('SELF_TEST: PASS')


def main() -> int:
    if '--self-test' in sys.argv:
        self_test()
        return 0
    if len(sys.argv) != 2:
        print('Usage: python qa/alchemy_5chain_probe.py ~/Myproject/GUARDIAN360')
        return 2
    root = Path(sys.argv[1]).expanduser().resolve()
    if not (root / 'worktrees/v31-p0-reconcile/.git').exists():
        # Linked git worktrees store .git as a file.
        print('STOP: Expected current V3.1 worktree not found')
        return 2
    print('Five-chain read-only capability test. No personal wallet used.')
    print('Enter an Alchemy API key if available; Enter alone skips Alchemy.')
    key = getpass.getpass('Alchemy API key (hidden): ').strip()
    if key and (len(key) > 256 or any(ord(x) <= 32 or ord(x) > 126 for x in key)):
        print('STOP: Invalid key format; not making API requests')
        return 2
    with httpx.Client(follow_redirects=False) as client:
        report = probe(client, key or None)
    del key
    out = write_report(root, report)
    print('DECISION:', report['decision'])
    print('REPORT:', out)
    print('HANDOFF: UPDATED')
    print('API KEY SAVED: NO')
    print('MAIN MODIFIED: NO | GITHUB PUSH: NO | PRODUCTION: HOLD')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception:
        # Deliberately do not print exception repr: it can contain API key URLs.
        print('STOP: Unexpected error. Sensitive values withheld; review locally.')
        sys.exit(2)
