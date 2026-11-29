"""Evidence-first REAL public API acceptance. No wallet connection or signing.

Requires internet ON THE USER'S MACHINE, not within an offline unit-test runner.
Writes a local JSON witness only; does not publish private credentials.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
from datetime import datetime, timezone
import httpx

CHAINS=('bsc','ethereum','base','arbitrum')
EXPECTED_VERSION='2.6.1-public-readonly'

def verify(api: str, address: str, release_id: str, strict_inventory: bool) -> dict:
    api=api.rstrip('/')
    if api != 'https://guardian360-vubounty-readonly.onrender.com':
        raise ValueError('Refusing unexpected production API destination')
    if len(address)!=42 or not address.startswith('0x') or any(c not in '0123456789abcdefABCDEF' for c in address[2:]):
        raise ValueError('Expected a 42-character public EVM address')
    with httpx.Client(timeout=httpx.Timeout(110,connect=15),follow_redirects=False) as client:
        h=client.get(api+'/api/health');h.raise_for_status();health=h.json()
        if (health.get('version')!=EXPECTED_VERSION or health.get('release_id')!=release_id or
                health.get('wallet_signing') is not False or health.get('revoke_endpoints') is not False or
                health.get('scan_enabled') is not True):
            raise RuntimeError('BACKEND HEALTH / RELEASE PIN / READ-ONLY GATE FAILED')
        r=client.post(api+'/api/scan',json={'address':address,'chains':list(CHAINS)})
        r.raise_for_status();data=r.json()
    chains=data.get('chains')
    if data.get('address','').lower()!=address.lower() or not isinstance(chains,list) or [x.get('chain') for x in chains]!=list(CHAINS):
        raise RuntimeError('SCANNED CHAIN/WALLET SCOPE MISMATCH')
    if data.get('summary',{}).get('all_approvals_status')!='UNKNOWN_INCOMPLETE':
        raise RuntimeError('APPROVAL COVERAGE IMPROPERLY CLAIMED COMPLETE')
    summary=[];blockers=[]
    for c in chains:
        key=c['chain'];s=c.get('coverage') or {}; sources=s.get('inventory_sources') or []
        raw=len(c.get('tokens') or [])
        if not sources or all(x.get('state') in ('unavailable','not_configured') for x in sources):
            blockers.append(f'{key}: NO WORKING TOKEN INVENTORY PROVIDER')
        contracts=[];unpriced=spam=unverified=0
        for t in c.get('tokens') or []:
            contract=str(t.get('contract') or '').lower()
            if len(contract)!=42 or contract in contracts:
                blockers.append(f'{key}: DUPLICATE/INVALID CONTRACT IDENTITY')
            contracts.append(contract)
            if not t.get('trusted_usd_eligible'):
                unpriced+=1
            if t.get('asset_category')=='suspected_spam':spam+=1
            if t.get('balance_verification')!='verified':
                unverified+=1
                if t.get('trusted_usd_eligible'):
                    blockers.append(f'{key}: UNVERIFIED BALANCE COUNTED AS TRUSTED USD')
        summary.append({'chain':key,'block':c.get('block'),'erc20_rows':raw,
                        'unpriced_or_excluded':unpriced,'potential_spam':spam,
                        'unverified_balance':unverified,'sources':sources,
                        'inventory_status':s.get('inventory_status'),
                        'approval_status':s.get('approvals_completeness')})
    if strict_inventory and blockers:
        status='NO_GO'
    else:
        status='PASS_WITH_COVERAGE_LIMITATIONS' if blockers else 'PASS_STRUCTURAL_LIVE'
    return {'status':status,'timestamp_utc':datetime.now(timezone.utc).isoformat(),
            'api':api,'release_id':release_id,'wallet_public':address,
            'checked_chains':list(CHAINS),'per_chain':summary,'blockers':blockers,
            'benchmark_status':'DEBANK_REVOKE_NOT_MEASURED',
            'disclaimer':'Source inventory and approval history are not guaranteed complete.'}

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--address',required=True)
    ap.add_argument('--release-id',required=True)
    ap.add_argument('--api',default='https://guardian360-vubounty-readonly.onrender.com')
    ap.add_argument('--output',type=Path,default=Path.home()/'.guardian360'/'v261-live-acceptance.json')
    ap.add_argument('--allow-partial-provider',action='store_true',help='Report partial provider coverage without stopping promotion; NOT recommended')
    a=ap.parse_args()
    try: result=verify(a.api,a.address,a.release_id,not a.allow_partial_provider)
    except Exception as exc:
        print('LIVE ACCEPTANCE FAILED:',type(exc).__name__,str(exc)[:200]);raise SystemExit(2)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,'w') as f:json.dump(result,f,indent=2)
    for row in result['per_chain']:
        print(f"{row['chain']}: {row['erc20_rows']} ERC20 | {row['unpriced_or_excluded']} unpriced/excluded | {row['potential_spam']} potential spam | {row['inventory_status']}")
    for issue in result['blockers']:print('BLOCKER:',issue)
    print('RESULT:',result['status'])
    print('Local witness:',a.output)
    if result['status']=='NO_GO':raise SystemExit(3)
