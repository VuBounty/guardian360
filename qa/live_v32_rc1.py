"""Bounded local ASGI live smoke and separate Base endpoint comparison; no writes to chain or production."""
import asyncio,json,os,time
from pathlib import Path
import httpx
os.environ.update(GUARDIAN_PUBLIC_ENABLE_SCAN='true',MAX_TOKEN_PAGES='1',MAX_TX_PAGES='1',APPROVAL_LOG_LOOKBACK_BLOCKS='32')
import main, public_api
from subject_v3 import classify_code
PIN=(Path(__file__).resolve().parents[1]/'backend/release_id.txt').read_text().strip()
WALLET='0xd8da6bf26964af9d7eed9e03e53415d37aa96045' # Existing fixed public V3.1 QA reference.
CONTRACT=main.PERMIT2.lower()
CHAINS=list(main.CHAINS)
main.record_aggregate_scan=lambda:None

def checked_response(payload,address,chains,contract=False):
    if (str(payload.get('address','')).lower()!=address.lower() or payload.get('summary',{}).get('security_clearance') is not False or not isinstance(payload.get('asset_register'),dict) or not isinstance(payload.get('intelligence_v31'),dict) or payload.get('intelligence_v3',{}).get('schema')!='guardian360.evidence.v3.0.dev1'):
        raise ValueError('RESPONSE_CONTRACT_MISMATCH')
    cs=payload.get('chains')
    if not isinstance(cs,list) or [x.get('chain') for x in cs]!=chains:raise ValueError('CHAIN_LIST_MISMATCH')
    rows=[]
    for c in cs:
        key=c['chain']; subject=c.get('subject_intelligence') or {}; graph=c.get('contract_xray') or {}; cov=c.get('coverage') or {}
        ok=(c.get('chain_id')==main.CHAINS[key]['id'] and c.get('native_status')=='verified' and subject.get('state') in ('NO_CODE_AT_BLOCK','CONTRACT_CODE_PRESENT','EIP7702_DELEGATION') and all(isinstance(c.get(n),list) for n in ('tokens','nft_assets','approvals')) and bool(cov.get('inventory_status')))
        if contract:ok=ok and subject.get('state')=='CONTRACT_CODE_PRESENT' and graph.get('schema')=='guardian360.contract_xray.v1' and graph.get('authority_status')=='UNKNOWN' and graph.get('snapshot',{}).get('consistency')=='HASH_MATCH_BEFORE_AFTER_SINGLE_SOURCE' and (graph.get('root_code_comparison') or {}).get('match') is True
        rows.append({'chain':key,'status':'PASS' if ok else 'HOLD','native_status':c.get('native_status'),'subject_state':subject.get('state'),'inventory_status':cov.get('inventory_status'),'inventory_sources':[{'name':s.get('name'),'state':s.get('state')} for s in cov.get('inventory_sources',[]) if isinstance(s,dict)],'contract_resolution':graph.get('resolution_state'),'effective_authority':graph.get('authority_status')})
    return rows,cs

async def compare_base(c):
    graph=c.get('contract_xray') or {}; snap=graph.get('snapshot') or {}; block=snap.get('block_number'); expected=snap.get('block_hash'); observation=(graph.get('root_code_comparison') or {}).get('hash_pinned_observation') or {}
    row={'chain':'base','source_alias':'BASE_OFFICIAL_PUBLIC_RPC','status':'HOLD','block_number':block,'block_hash':expected,'scope':'Root bytecode only; no authority, finality or whole-report corroboration.'}
    try:
        if type(block) is not int or not isinstance(expected,str) or not observation.get('bytecode_sha256'):return row
        async with httpx.AsyncClient(trust_env=False,follow_redirects=False,timeout=10) as client:
            async def read(method,params):return await main.rpc(client,'https://mainnet.base.org',method,params)
            chain=await read('eth_chainId',[]); first=await read('eth_getBlockByNumber',[hex(block),False]); code=await read('eth_getCode',[CONTRACT,hex(block)]); last=await read('eth_getBlockByNumber',[hex(block),False])
        obs=classify_code(code,block); row.update(method='NUMBER_WITH_BEFORE_AFTER_HEADER_COMPARISON_QA_ONLY',code_sha256=obs.get('bytecode_sha256'))
        if (int(chain,16)==8453 and first.get('number')==last.get('number')==hex(block) and str(first.get('hash','')).lower()==str(last.get('hash','')).lower()==expected.lower() and obs.get('state')=='CONTRACT_CODE_PRESENT' and obs.get('bytecode_sha256')==observation['bytecode_sha256']):row['status']='SCOPED_CROSS_ENDPOINT_MATCH'
        else:row['reason']='BLOCK_OR_BYTECODE_MISMATCH'
    except Exception as e:row['reason']=type(e).__name__
    return row

async def run():
    result={'status':'HOLD','scope':'Fixed public wallet on five chains; Permit2 on Base; capped pages, no credentials. Not production provider equivalence or exhaustive inventory.','production':'NOT_RECHECKED','independent_infrastructure':'NOT_ESTABLISHED'};start=time.monotonic()
    try:
        assert {r.path for r in public_api.app.routes}=={'/api/health','/api/chains','/api/scan','/api/inventory/continue'}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=public_api.app),base_url='http://local',timeout=100) as client:
            h=await client.get('/api/health'); d=h.json();assert h.status_code==200 and d['release_id']==PIN and d['scan_enabled'] is True and d['wallet_signing'] is False and d['revoke_endpoints'] is False
            for label,address,chains in [('wallet',WALLET,CHAINS),('contract',CONTRACT,['base'])]:
                t=time.monotonic();r=await client.post('/api/scan',json={'address':address,'chains':chains});assert r.status_code==200 and 'no-store' in r.headers.get('cache-control','')
                rows,cs=checked_response(r.json(),address,chains,label=='contract');result[label]={'duration_seconds':round(time.monotonic()-t,2),'chains':rows}
                if label=='contract':result['cross_endpoint']=await compare_base(cs[0])
        if all(row['status']=='PASS' for label in ('wallet','contract') for row in result[label]['chains']) and result['cross_endpoint']['status']=='SCOPED_CROSS_ENDPOINT_MATCH':result['status']='SCOPED_LOCAL_LIVE_PASS'
    except Exception as e:result['error_type']=type(e).__name__
    result['duration_seconds']=round(time.monotonic()-start,2);print(json.dumps(result,indent=2))
if __name__=='__main__':asyncio.run(run())
