#!/usr/bin/env python3
"""GUARDIAN 360 V3.1 Step20: read-only independent positive-asset control.

Runs a fixed, publicly documented Ethereum reference address against raw
Alchemy -> Guardian adapter -> local public scan. Never prints or saves key,
address, token identifiers, quantities or response bodies. No Git operations.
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

ADDRESS = '0xd8da6bf26964af9d7eed9e03e53415d37aa96045'  # public Ethereum reference
BRANCH = 'feat/v31-p0-reconcile-ada802df'


def summary(raw_count, raw_positive, raw_zero, raw_null, raw_cursor,
            adapter_positive, adapter_pages, adapter_has_cursor,
            scan_tokens, scan_observations, scan_state):
    if raw_positive > 0 and adapter_positive == 0:
        decision = 'HOLD_ALCHEMY_ADAPTER_LOST_POSITIVES'
    elif adapter_positive > 0 and scan_tokens == 0:
        decision = 'HOLD_GUARDIAN_SCAN_LOST_POSITIVES'
    elif raw_positive > 0 and adapter_positive > 0 and scan_tokens > 0:
        decision = 'POSITIVE_ERC20_PIPELINE_PRESENT_NOT_FULL_COVERAGE'
    elif raw_positive == 0 and (raw_cursor or adapter_has_cursor):
        decision = 'HOLD_POSITIVES_MAY_BE_ON_LATER_PAGES'
    else:
        decision = 'HOLD_NO_POSITIVE_CONTROL_OBSERVED'
    return {
        'decision': decision,
        'reference': 'FIXED_PUBLIC_ETHEREUM_REFERENCE_NOT_USER_WALLET',
        'raw_first_page_rows': raw_count,
        'raw_first_page_positive_rows': raw_positive,
        'raw_first_page_zero_rows': raw_zero,
        'raw_first_page_null_or_error_rows': raw_null,
        'raw_first_page_has_cursor': raw_cursor,
        'adapter_positive_rows_up_to_three_pages': adapter_positive,
        'adapter_pages': adapter_pages,
        'adapter_has_next_cursor': adapter_has_cursor,
        'guardian_scan_token_rows': scan_tokens,
        'guardian_scan_alchemy_observations': scan_observations,
        'guardian_scan_alchemy_state': scan_state,
        'token_contracts_recorded': False,
        'token_balances_recorded': False,
        'wallet_address_recorded': False,
        'provider_coverage_complete': False,
        'nft_coverage_complete': False,
        'production': 'HOLD',
    }


def self_test():
    a=summary(2, 1, 1, 0, False, 1, 1, False, 1, 1, 'exhausted')
    b=summary(2, 1, 1, 0, False, 0, 1, False, 0, 0, 'exhausted')
    c=summary(2, 1, 1, 0, False, 1, 1, False, 0, 1, 'exhausted')
    d=summary(2, 0, 2, 0, True, 0, 1, True, 0, 0, 'partial')
    assert a['decision'].startswith('POSITIVE_')
    assert b['decision'] == 'HOLD_ALCHEMY_ADAPTER_LOST_POSITIVES'
    assert c['decision'] == 'HOLD_GUARDIAN_SCAN_LOST_POSITIVES'
    assert d['decision'] == 'HOLD_POSITIVES_MAY_BE_ON_LATER_PAGES'
    assert ADDRESS not in json.dumps(a)
    print('STEP20 SELF_TEST: PASS')


def saved_report(root: Path, obj: dict):
    target = root / 'reports/v3.1-live/STEP20_POSITIVE_CONTROL_LATEST.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.step20-', suffix='.tmp', dir=target.parent)
    try:
        os.chmod(name, 0o600)
        with os.fdopen(fd, 'w', encoding='utf8') as handle:
            json.dump(obj, handle, indent=2)
            handle.write('\n')
        os.replace(name, target)
    finally:
        if os.path.exists(name): os.unlink(name)
    return target


async def run_pipeline(root, work):
    import httpx
    sys.path.insert(0, str(work / 'backend'))
    import alchemy_inventory_v31 as ai
    os.environ['MAX_TOKEN_PAGES']='3'
    os.environ['MAX_TX_PAGES']='1'
    os.environ['APPROVAL_LOG_LOOKBACK_BLOCKS']='32'
    import public_api
    import main
    assert main.MAX_TOKEN_PAGES == 3

    os.environ['G360_ALCHEMY_INVENTORY_ENABLE']='true'
    os.environ['G360_ALCHEMY_TOKEN_CHAINS']='ethereum'
    os.environ['G360_ALCHEMY_RPC_ENABLE']='true'
    os.environ['GUARDIAN_PUBLIC_ENABLE_SCAN']='true'
    os.environ['MAX_TOKEN_PAGES']='3'
    os.environ['MAX_TX_PAGES']='1'
    os.environ['APPROVAL_LOG_LOOKBACK_BLOCKS']='32'
    main.record_aggregate_scan=lambda: None

    async with httpx.AsyncClient(timeout=26, follow_redirects=False) as c:
        try:
            r = await c.post(ai.alchemy_url('ethereum'),json={
                'jsonrpc':'2.0', 'id':1, 'method':'alchemy_getTokenBalances',
                'params':[ADDRESS,'erc20',{'maxCount':100}],
            }, headers={'Content-Type':'application/json'})
            r.raise_for_status()
            data=r.json()
            if not isinstance(data, dict) or data.get('error'):
                return {'decision':'HOLD_RAW_PROVIDER_JSONRPC_ERROR', 'production':'HOLD'}
            result=data.get('result')
            if not isinstance(result, dict) or not isinstance(result.get('tokenBalances'), list):
                return {'decision':'HOLD_RAW_PROVIDER_SCHEMA', 'production':'HOLD'}
            rows=result['tokenBalances']
            good=zero=null=0
            for t in rows:
                v=t.get('tokenBalance') if isinstance(t,dict) else None
                if isinstance(v,str) and re.fullmatch(r'0x[0-9a-fA-F]{1,64}', v):
                    if int(v,16)>0: good+=1
                    else: zero+=1
                else: null+=1
            raw_cursor=bool(result.get('pageKey'))
        except httpx.HTTPStatusError as exc:
            return {'decision':'HOLD_RAW_HTTP_'+str(exc.response.status_code), 'production':'HOLD'}
        except httpx.TimeoutException:
            return {'decision':'HOLD_RAW_TIMEOUT', 'production':'HOLD'}
        except (httpx.RequestError, ValueError):
            return {'decision':'HOLD_RAW_NETWORK_OR_SCHEMA', 'production':'HOLD'}

        try:
            a=await ai.alchemy_token_index(c,ADDRESS,'ethereum','https://etherscan.io',max_pages=3)
            adapter_positive=len(a[0]); adapter_pages=a.pages_fetched
            adapter_cursor=bool(a.next_page_params)
        except Exception as exc:
            # Never include exception text: it may contain API key in URL.
            return {'decision':'HOLD_ADAPTER_'+type(exc).__name__[:35],
                    'raw_first_page_positive_rows':good, 'production':'HOLD'}

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=public_api.app),
            base_url='http://guardian360.local', timeout=115,
        ) as client:
            check=await client.get('/api/health')
            if check.status_code!=200 or check.json().get('scan_enabled') is not True:
                return {'decision':'HOLD_LOCAL_HEALTH_SCAN_DISABLED', 'production':'HOLD'}
            scan=await client.post('/api/scan',json={'address':ADDRESS,'chains':['ethereum']})
            if scan.status_code!=200:
                return {'decision':'HOLD_LOCAL_SCAN_HTTP_'+str(scan.status_code),'production':'HOLD'}
            p=scan.json()
            network=next((c for c in p.get('chains',[]) if c.get('chain')=='ethereum'),None)
            if not isinstance(network,dict):
                return {'decision':'HOLD_SCAN_RESPONSE_SCHEMA','production':'HOLD'}
            tokens=network.get('tokens') or []
            cover=network.get('coverage') or {}
            src=next((s for s in cover.get('inventory_sources',[]) if s.get('name')=='alchemy'),{})
            scan_count=len(tokens)
            obs=src.get('observations') if isinstance(src.get('observations'),int) else None
            state=src.get('state')
    except Exception as exc:
        return {'decision':'HOLD_SCAN_RUNTIME_'+type(exc).__name__[:35], 'production':'HOLD'}

    return summary(len(rows),good,zero,null,raw_cursor,adapter_positive,
                   adapter_pages,adapter_cursor,scan_count,obs,state)


def main_cli():
    if len(sys.argv)==2 and sys.argv[1]=='--self-test':
        self_test(); return 0
    if len(sys.argv)!=2:
        print('USAGE: python qa/positive_control_v31.py <workspace-root>'); return 2
    root=Path(sys.argv[1]).expanduser().resolve()
    work=root/'worktrees/v31-p0-reconcile'
    if not (work/'backend/alchemy_inventory_v31.py').is_file():
        print('STOP: V3.1 source missing');return 2
    branch=subprocess.run(['git','-C',str(work),'branch','--show-current'],
                          capture_output=True,text=True,check=True).stdout.strip()
    if branch!=BRANCH:
        print('STOP: Wrong V3.1 branch');return 2
    past=root/'reports/v3.1-live/STEP19_LOCAL_E2E_LATEST.json'
    subject='UNKNOWN'
    if past.is_file():
        try: subject=json.loads(past.read_text(encoding='utf8')).get('subject_scope','UNKNOWN')
        except (ValueError,OSError): pass
    self_test()
    print('STEP19 SUBJECT_SCOPE:', subject)
    print('STEP20: fixed public Ethereum positive-holdings control (not user wallet)')
    key=getpass.getpass('Alchemy API key (hidden): ').strip()
    if not 10<=len(key)<=160 or not re.fullmatch(r'[A-Za-z0-9_-]+',key):
        print('STOP: Missing/unrecognized Alchemy key'); return 2
    os.environ['ALCHEMY_API_KEY']=key
    key=''
    start=time.monotonic()
    try:
        report=asyncio.run(run_pipeline(root,work))
    finally:
        os.environ.pop('ALCHEMY_API_KEY',None)
        os.environ.pop('G360_ALCHEMY_INVENTORY_ENABLE',None)
        os.environ.pop('G360_ALCHEMY_TOKEN_CHAINS',None)
        os.environ.pop('G360_ALCHEMY_RPC_ENABLE',None)
    report.update({'schema':'guardian360.v31.positive-control.1',
                   'checked_utc':datetime.now(timezone.utc).isoformat(),
                   'prior_step19_subject_scope':subject,
                   'source_revision_sha256':hashlib.sha256((work/'backend/main.py').read_bytes()).hexdigest(),
                   'duration_seconds':round(time.monotonic()-start,1),
                   'key_saved':False,'no_push':True,'no_deploy':True})
    path=saved_report(root,report)
    handoff=root/'handoff/HANDOFF_LATEST.md'
    if handoff.exists():
        begin='<!-- G360_V31_STEP20_BEGIN -->'
        end='<!-- G360_V31_STEP20_END -->'
        original=handoff.read_text(encoding='utf8')
        if begin in original and end in original.split(begin,1)[1]:
            head,tail=original.split(begin,1)
            original=head.rstrip()+tail.split(end,1)[1]
        note=(f'\n\n{begin}\n## V3.1 Step20 — Positive asset control\n'
              f'- Decision: {report["decision"]}\n'
              '- Scope: public Ethereum reference, raw provider vs adapter vs local scan\n'
              '- Report: reports/v3.1-live/STEP20_POSITIVE_CONTROL_LATEST.json\n'
              '- No API key, private address, balances or contracts saved\n'
              '- Next: reconcile positive holdings, test pagination, independently compare chain/block with explorer\n'
              '- V3.1: same worktree, uncommitted; no GitHub push; production HOLD\n'
              f'{end}\n')
        handoff.write_text(original.rstrip()+note,encoding='utf8')
        print('HANDOFF: UPDATED')
    print('RAW_FIRST_PAGE: ROWS={raw_first_page_rows} POSITIVE={raw_first_page_positive_rows} ZERO={raw_first_page_zero_rows} CURSOR={raw_first_page_has_cursor}'.format(**{
        'raw_first_page_rows': report.get('raw_first_page_rows','UNKNOWN'),
        'raw_first_page_positive_rows':report.get('raw_first_page_positive_rows','UNKNOWN'),
        'raw_first_page_zero_rows':report.get('raw_first_page_zero_rows','UNKNOWN'),
        'raw_first_page_has_cursor':report.get('raw_first_page_has_cursor','UNKNOWN'),
    }))
    print('ADAPTER: POSITIVE={0} PAGES={1} CURSOR={2}'.format(
        report.get('adapter_positive_rows_up_to_three_pages','UNKNOWN'),
        report.get('adapter_pages','UNKNOWN'), report.get('adapter_has_next_cursor','UNKNOWN')))
    print('GUARDIAN_LOCAL_SCAN: ASSET_ROWS={0} ALCHEMY_OBSERVATIONS={1} SOURCE_STATE={2}'.format(
        report.get('guardian_scan_token_rows','UNKNOWN'),
        report.get('guardian_scan_alchemy_observations','UNKNOWN'),
        report.get('guardian_scan_alchemy_state','UNKNOWN')))
    print('DECISION:', report['decision'])
    print('REPORT:',path)
    print('NO KEY/ADDRESS/BALANCES SAVED | NO PUSH | NO DEPLOY')
    return 0

if __name__=='__main__':
    raise SystemExit(main_cli())
