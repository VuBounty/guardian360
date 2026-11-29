#!/usr/bin/env python3
"""GUARDIAN 360 V3.1 Step22: pinned-block ERC-20 balance and continuation audit.

Fixed PUBLIC Ethereum reference only. Local read-only ASGI scan; independently
recheck bounded verified positives through a *different* Ethereum RPC operator.
The report contains counts and classifications ONLY: no credentials, address,
contracts, balances, price quotes, cursors, or upstream URLs.

No source-code changes, Git operations, transactions, wallet connections or
production deployment. Does NOT establish global ERC-20 or NFT completeness.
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

BRANCH = 'feat/v31-p0-reconcile-ada802df'
PUBLIC_ETHEREUM_REFERENCE = '0xd8da6bf26964af9d7eed9e03e53415d37aa96045'
INDEPENDENT_RPC = 'https://ethereum-rpc.publicnode.com'
MAX_BALANCE_CHECKS = 8
EXPECTED_ROUTES = {'/api/health', '/api/chains', '/api/scan', '/api/inventory/continue'}
CONTRACT_RE = re.compile(r'^0x[0-9a-fA-F]{40}$')
HEX_RE = re.compile(r'^0x[0-9a-fA-F]{1,64}$')


def decision_for(*, scanned: int, verified: int, matched: int, checked: int,
                 continuation: str, privacy: bool) -> str:
    if not privacy:
        return 'HOLD_UNVERIFIED_VALUATION_EXPOSURE'
    if scanned == 0:
        return 'HOLD_NO_CANDIDATES_IN_CONTROL'
    if not verified or not checked:
        return 'HOLD_NO_INDEPENDENT_POSITIVE_BALANCE_VERIFIED'
    if checked != matched:
        return 'HOLD_PINNED_BLOCK_BALANCE_MISMATCH_OR_RPC_ERROR'
    if continuation != 'PASS_UNVERIFIED_UNPRICED_ONE_PAGE':
        return 'HOLD_CONTINUATION_NOT_CONFIRMED'
    return 'PINNED_BALANCE_SAMPLE_AND_CONTINUATION_PASS_NOT_RELEASE'


def self_test() -> int:
    a = decision_for(scanned=5, verified=2, matched=2, checked=2,
                     continuation='PASS_UNVERIFIED_UNPRICED_ONE_PAGE', privacy=True)
    b = decision_for(scanned=5, verified=2, matched=1, checked=2,
                     continuation='PASS_UNVERIFIED_UNPRICED_ONE_PAGE', privacy=True)
    c = decision_for(scanned=5, verified=0, matched=0, checked=0,
                     continuation='PASS_UNVERIFIED_UNPRICED_ONE_PAGE', privacy=True)
    d = decision_for(scanned=5, verified=2, matched=2, checked=2,
                     continuation='HOLD_NO_CURSOR', privacy=True)
    assert a == 'PINNED_BALANCE_SAMPLE_AND_CONTINUATION_PASS_NOT_RELEASE'
    assert b.startswith('HOLD_') and c.startswith('HOLD_') and d.startswith('HOLD_')
    assert PUBLIC_ETHEREUM_REFERENCE not in json.dumps({'decision': a})
    assert privacy_guard([{'balance_verification':'rpc_failed:TimeoutError',
                           'usd_value':None,'trusted_usd_eligible':False}], [])
    assert not privacy_guard([{'balance_verification':'not_checked_rpc_budget',
                               'usd_value':'10','trusted_usd_eligible':True}], [])
    assert not privacy_guard([], [{'usd_value':'1'}])
    print('STEP22 OFFLINE SELF-TEST: PASS')
    return 0


def metadata_only_report(root: Path, data: dict) -> Path:
    folder = root / 'reports/v3.1-live'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'STEP22_PINNED_BALANCE_CONTINUATION_LATEST.json'
    fd, tmp = tempfile.mkstemp(prefix='.step22-', suffix='.tmp', dir=folder)
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as output:
            json.dump(data, output, indent=2, ensure_ascii=True)
            output.write('\n')
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    # Fail closed if privacy assertions ever regress.
    dumped = path.read_text(encoding='utf-8')
    if PUBLIC_ETHEREUM_REFERENCE in dumped:
        raise RuntimeError('REF_ADDRESS_LEAK_IN_REPORT')
    if os.getenv('ALCHEMY_API_KEY') and os.getenv('ALCHEMY_API_KEY') in dumped:
        raise RuntimeError('API_KEY_LEAK_IN_REPORT')
    return path


def update_handoff(root: Path, decision: str) -> None:
    path = root / 'handoff/HANDOFF_LATEST.md'
    if not path.exists():
        return
    begin = '<!-- G360_V31_STEP22_BEGIN -->'
    end = '<!-- G360_V31_STEP22_END -->'
    old = path.read_text(encoding='utf-8')
    if begin in old:
        if end not in old.split(begin, 1)[1]:
            raise RuntimeError('HANDOFF_MARKERS_BROKEN')
        left, after = old.split(begin, 1)
        old = left.rstrip() + after.split(end, 1)[1]
    segment = (
        f'\n\n{begin}\n## V3.1 Step22 — Pinned block / continuation live acceptance\n'
        f'- Decision: {decision}\n'
        '- Scope: fixed Ethereum public reference, bounded independent RPC recheck, one continuation page\n'
        '- Report: reports/v3.1-live/STEP22_PINNED_BALANCE_CONTINUATION_LATEST.json\n'
        '- No credential, reference address, token identifier, balance, or continuation cursor saved\n'
        '- Verified balances: sample only; ERC-20 full coverage: NOT VERIFIED\n'
        '- NFT holdings: NOT INDEPENDENTLY VERIFIED; not a release gate pass\n'
        '- Same active V3.1 worktree; no GitHub push, no deploy; production HOLD\n'
        f'{end}\n'
    )
    path.write_text(old.rstrip() + segment, encoding='utf-8')


async def rpc_raw(client, url: str, method: str, params: list):
    """Returns raw result without ever emitting provider URLs or exceptions."""
    resp = await client.post(url, json={'jsonrpc': '2.0', 'id': 10,
                                        'method': method, 'params': params}, timeout=18)
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, dict) or data.get('error') is not None or 'result' not in data:
        raise ValueError('bad_rpc_json_result')
    return data['result']


def privacy_guard(tokens: list[dict], nft_rows: list[dict]) -> bool:
    """Never allow unverified asset / unverified NFT values to be trusted USD."""
    for t in tokens:
        if not isinstance(t, dict):
            return False
        state = t.get('balance_verification')
        if state != 'verified':
            if t.get('trusted_usd_eligible') is True or t.get('usd_value') is not None:
                return False
        elif not isinstance(t.get('raw_balance'), str):
            return False
    for nft in nft_rows:
        if not isinstance(nft, dict):
            return False
        if nft.get('trusted_usd_eligible') is True or nft.get('usd_value') is not None:
            return False
    return True


async def audit(work: Path) -> dict:
    # IMPORTANT: import-time settings set BEFORE importing backend modules.
    os.environ['GUARDIAN_PUBLIC_ENABLE_SCAN'] = 'true'
    os.environ['G360_ALCHEMY_INVENTORY_ENABLE'] = 'true'
    os.environ['G360_ALCHEMY_TOKEN_CHAINS'] = 'ethereum'
    os.environ['G360_ALCHEMY_RPC_ENABLE'] = 'true'
    os.environ['MAX_TOKEN_PAGES'] = '3'
    os.environ['MAX_TX_PAGES'] = '1'
    os.environ['APPROVAL_LOG_LOOKBACK_BLOCKS'] = '32'
    sys.path.insert(0, str(work / 'backend'))
    import httpx
    import main
    import public_api
    assert main.MAX_TOKEN_PAGES == 3, 'IMPORT_PAGE_BUDGET_MISMATCH'
    main.record_aggregate_scan = lambda: None

    result = {
        'decision': 'HOLD_NOT_RUN',
        'chain': 'ethereum',
        'reference_scope': 'FIXED_PUBLIC_ETHEREUM_REFERENCE',
        'rpc_operator_independence': 'ALCHEMY_SCAN_VS_PUBLICNODE_RECHECK',
        'import_time_page_budget': main.MAX_TOKEN_PAGES,
        'candidate_rows': None,
        'alchemy_observations': None,
        'alchemy_next_cursor_present': False,
        'onchain_verified_positive_rows': 0,
        'sample_contracts_checked': 0,
        'sample_contracts_matched': 0,
        'independent_rpc_status': 'NOT_TESTED',
        'continuation': 'NOT_TESTED',
        'continuation_records': None,
        'nft_rows_indexer_only': None,
        'nft_independent_acceptance': False,
        'global_erc20_completeness': False,
        'production': 'HOLD',
    }
    routes = {r.path for r in public_api.app.routes}
    if routes != EXPECTED_ROUTES:
        result['decision'] = 'HOLD_UNEXPECTED_PUBLIC_ROUTE'
        return result

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=public_api.app),
            base_url='http://guardian360.local', timeout=116,
        ) as local:
            health = await local.get('/api/health')
            if health.status_code != 200 or health.json().get('scan_enabled') is not True:
                result['decision'] = 'HOLD_LOCAL_HEALTH_DISABLED'
                return result
            if health.json().get('wallet_signing') is not False or health.json().get('revoke_endpoints') is not False:
                result['decision'] = 'HOLD_PUBLIC_READONLY_GUARD'
                return result
            scan = await local.post('/api/scan', json={
                'address': PUBLIC_ETHEREUM_REFERENCE, 'chains': ['ethereum']})
            if scan.status_code != 200:
                result['decision'] = 'HOLD_LOCAL_SCAN_HTTP_' + str(scan.status_code)
                return result
            document = scan.json()
            chain = next((x for x in document.get('chains', []) if x.get('chain') == 'ethereum'), None)
            if not isinstance(chain, dict) or chain.get('chain_id') != 1:
                result['decision'] = 'HOLD_CHAIN_RESPONSE_SCHEMA'
                return result
            block = chain.get('block')
            if not isinstance(block, int) or block <= 0 or chain.get('native_status') != 'verified':
                result['decision'] = 'HOLD_CHAIN_BLOCK_OR_NATIVE_RPC'
                return result
            tokens = chain.get('tokens') or []
            nfts = chain.get('nft_assets') or []
            if not isinstance(tokens, list) or not isinstance(nfts, list):
                result['decision'] = 'HOLD_BAD_ASSET_TYPES'
                return result
            result['candidate_rows'] = len(tokens)
            result['nft_rows_indexer_only'] = len(nfts)
            sources = chain.get('coverage', {}).get('inventory_sources') or []
            alchemy = next((s for s in sources if isinstance(s, dict) and s.get('name') == 'alchemy'), {})
            result['alchemy_observations'] = alchemy.get('observations') if isinstance(alchemy.get('observations'), int) else None
            result['alchemy_next_cursor_present'] = bool(alchemy.get('next_page_params'))
            if alchemy.get('state') not in {'partial', 'exhausted'} or not result['alchemy_observations']:
                result['decision'] = 'HOLD_ALCHEMY_POSITIVES_NOT_AVAILABLE'
                return result
            all_contracts = [str(t.get('contract') or '').lower() for t in tokens]
            if any(not CONTRACT_RE.fullmatch(c) for c in all_contracts) or len(set(all_contracts)) != len(all_contracts):
                result['decision'] = 'HOLD_DUPLICATE_OR_INVALID_CONTRACTS'
                return result
            clean = privacy_guard(tokens, nfts)
            result['unverified_assets_never_trusted_priced'] = clean
            if not clean:
                result['decision'] = 'HOLD_UNVERIFIED_VALUATION_EXPOSURE'
                return result
            eligible = [t for t in tokens if t.get('balance_verification') == 'verified'
                        and t.get('block') == block and isinstance(t.get('raw_balance'), str)
                        and t['raw_balance'].isdigit() and int(t['raw_balance']) > 0]
            result['onchain_verified_positive_rows'] = len(eligible)
            if not eligible:
                result['decision'] = 'HOLD_NO_VERIFIED_POSITIVE_TOKEN_TO_RECHECK'
                return result
            # Respect deterministic sampling; no contract identifiers printed/saved.
            eligible.sort(key=lambda x: x['contract'].lower())
            if len(eligible) > MAX_BALANCE_CHECKS:
                # Spread samples across provider-ordered contract list.
                picks = [eligible[(i * (len(eligible)-1)) // (MAX_BALANCE_CHECKS-1)]
                         for i in range(MAX_BALANCE_CHECKS)]
            else:
                picks = eligible

            async with httpx.AsyncClient(follow_redirects=False) as independent:
                try:
                    chainid, remote_head = await asyncio.gather(
                        rpc_raw(independent, INDEPENDENT_RPC, 'eth_chainId', []),
                        rpc_raw(independent, INDEPENDENT_RPC, 'eth_blockNumber', []))
                    if int(chainid, 16) != 1 or int(remote_head, 16) < block:
                        result['independent_rpc_status'] = 'CHAIN_ID_OR_HEIGHT_MISMATCH'
                        result['decision'] = 'HOLD_INDEPENDENT_RPC_CHAIN_MISMATCH'
                        return result
                except Exception as exc:
                    result['independent_rpc_status'] = 'ERROR_' + type(exc).__name__[:35]
                    result['decision'] = 'HOLD_INDEPENDENT_RPC_UNAVAILABLE'
                    return result

                # Small bounded concurrency to avoid stressing free RPC service.
                semaphore = asyncio.Semaphore(3)
                async def recheck(t):
                    async with semaphore:
                        try:
                            response = await rpc_raw(independent, INDEPENDENT_RPC, 'eth_call', [
                                {'to': t['contract'],
                                 'data': '0x70a08231' + PUBLIC_ETHEREUM_REFERENCE[2:].lower().zfill(64)},
                                hex(block)])
                            if not isinstance(response, str) or not HEX_RE.fullmatch(response):
                                return 'BAD_RESPONSE'
                            return 'MATCH' if int(response, 16) == int(t['raw_balance']) else 'MISMATCH'
                        except Exception as exc:
                            return 'ERROR_' + type(exc).__name__[:35]
                checks = await asyncio.gather(*(recheck(t) for t in picks))
            result['independent_rpc_status'] = 'RPC_CHAIN_ID_1_AND_BLOCK_AVAILABLE'
            result['sample_contracts_checked'] = len(checks)
            result['sample_contracts_matched'] = sum(x == 'MATCH' for x in checks)
            result['sample_mismatches'] = sum(x == 'MISMATCH' for x in checks)
            result['sample_rpc_errors'] = sum(x.startswith('ERROR_') or x == 'BAD_RESPONSE' for x in checks)

            # Continuation on the REAL public API, with provider cursor from scan.
            cursor = alchemy.get('next_page_params')
            if not isinstance(cursor, dict) or set(cursor) != {'pageKey'}:
                result['continuation'] = 'HOLD_NO_CURSOR_FROM_BOUNDED_SOURCE'
            else:
                res = await local.post('/api/inventory/continue', json={
                    'address': PUBLIC_ETHEREUM_REFERENCE,
                    'chain': 'ethereum', 'source': 'alchemy', 'cursor': cursor,
                })
                if res.status_code != 200:
                    result['continuation'] = 'HOLD_HTTP_' + str(res.status_code)
                else:
                    page = res.json()
                    rows = page.get('tokens')
                    valid = isinstance(rows, list) and len(rows) <= 100
                    if valid:
                        valid = all(isinstance(t, dict) and t.get('usd_value') is None
                                    and t.get('trusted_usd_eligible') is False
                                    and t.get('balance_verification') == 'not_checked_continuation'
                                    for t in rows)
                    valid = (valid and page.get('source') == 'alchemy'
                             and page.get('global_completeness') == 'NOT_ESTABLISHED'
                             and page.get('revoke_enabled') is False
                             and page.get('balance_scope') == 'INDEXER_OBSERVATION_UNVERIFIED_NO_USD')
                    result['continuation_records'] = len(rows) if isinstance(rows, list) else None
                    result['continuation'] = ('PASS_UNVERIFIED_UNPRICED_ONE_PAGE' if valid
                                               else 'HOLD_UNSAFE_CONTINUATION_OUTPUT')

            result['decision'] = decision_for(
                scanned=len(tokens), verified=len(eligible),
                matched=result['sample_contracts_matched'],
                checked=result['sample_contracts_checked'],
                continuation=result['continuation'], privacy=clean)
            return result
    except Exception as exc:
        # No raw exception text: URL might contain API key.
        result['decision'] = 'HOLD_LIVE_RUNTIME_' + type(exc).__name__[:35]
        return result


def main_cli() -> int:
    if len(sys.argv) == 2 and sys.argv[1] == '--self-test':
        return self_test()
    if len(sys.argv) != 2:
        print('USAGE: python qa/pinned_balance_continuation_v31.py --self-test | <workspace-root>')
        return 2
    root = Path(sys.argv[1]).expanduser().resolve()
    work = root / 'worktrees/v31-p0-reconcile'
    if not (work / 'backend/alchemy_inventory_v31.py').is_file():
        print('STOP: V3.1 source not present')
        return 2
    check = subprocess.run(['git', '-C', str(work), 'branch', '--show-current'],
                           capture_output=True, text=True, check=True)
    if check.stdout.strip() != BRANCH:
        print('STOP: Unexpected V3.1 branch')
        return 2
    prior = root / 'reports/v3.1-live/STEP20_POSITIVE_CONTROL_LATEST.json'
    if not prior.is_file():
        print('STOP: Step21 positive control result not present')
        return 2
    previous = json.loads(prior.read_text(encoding='utf-8'))
    if (previous.get('decision') != 'POSITIVE_ERC20_PIPELINE_PRESENT_NOT_FULL_COVERAGE'
        or not isinstance(previous.get('adapter_positive_rows_up_to_three_pages'), int)
        or previous.get('adapter_positive_rows_up_to_three_pages', 0) < 1
        or previous.get('adapter_positive_rows_up_to_three_pages')
           != previous.get('guardian_scan_alchemy_observations')):
        print('STOP: Step21 matched source-page QA must pass first')
        return 2
    self_test()
    key = getpass.getpass('Alchemy API key (hidden): ').strip()
    if not 10 <= len(key) <= 160 or not re.fullmatch('[A-Za-z0-9_-]+', key):
        print('STOP: Invalid or missing key')
        return 2
    os.environ['ALCHEMY_API_KEY'] = key
    key = ''
    started = time.monotonic()
    try:
        report = asyncio.run(audit(work))
    finally:
        os.environ.pop('ALCHEMY_API_KEY', None)
        os.environ.pop('G360_ALCHEMY_INVENTORY_ENABLE', None)
        os.environ.pop('G360_ALCHEMY_RPC_ENABLE', None)
        os.environ.pop('G360_ALCHEMY_TOKEN_CHAINS', None)
    report.update({
        'schema': 'guardian360.v31.step22.pinnedbalance.1',
        'checked_utc': datetime.now(timezone.utc).isoformat(),
        'backend_main_sha256': hashlib.sha256((work / 'backend/main.py').read_bytes()).hexdigest(),
        'duration_seconds': round(time.monotonic() - started, 2),
        'report_contains_credentials': False,
        'report_contains_financial_data': False,
        'wallet_connection': False, 'signing': False,
        'production': 'HOLD', 'github_push': False,
    })
    file = metadata_only_report(root, report)
    update_handoff(root, report['decision'])
    print('STEP22 STATUS:', report['decision'])
    print('ERC20: CANDIDATES={0} | VERIFIED_POSITIVE={1}'.format(
        report.get('candidate_rows'), report.get('onchain_verified_positive_rows')))
    print('INDEPENDENT_RPC:', report.get('independent_rpc_status'))
    print('PINNED_BALANCE: CHECKED={0} | MATCHED={1} | MISMATCH={2} | RPC_ERRORS={3}'.format(
        report.get('sample_contracts_checked'), report.get('sample_contracts_matched'),
        report.get('sample_mismatches'), report.get('sample_rpc_errors')))
    print('CONTINUATION:', report.get('continuation'), '| ROWS=', report.get('continuation_records'))
    print('NFT: INDEPENDENT_HOLDINGS_VERIFIED=NO')
    print('REPORT:', file)
    print('HANDOFF: UPDATED | KEY SAVED: NO | NO PUSH | PRODUCTION: HOLD')
    return 0 if report['decision'] == 'PINNED_BALANCE_SAMPLE_AND_CONTINUATION_PASS_NOT_RELEASE' else 3


if __name__ == '__main__':
    try:
        raise SystemExit(main_cli())
    except (KeyboardInterrupt, EOFError):
        print('STOP: Cancelled without publishing')
        raise SystemExit(130)
