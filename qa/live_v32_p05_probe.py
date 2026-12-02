"""Bounded public endpoint compatibility probe. No wallet scans, secrets or writes.
Uses fixed public contract address (Permit2) on each configured default chain.
Observations are not independent corroboration, deployment evidence or a safety clearance.
"""
import asyncio, json
import httpx
import main
from contract_xray_v32 import resolve_contract
from subject_v3 import classify_code

async def probe(client,key,cfg):
    out={'chain':key,'chain_id':cfg['id'],'status':'HOLD','native_wallet_scan':'NOT_RUN'}
    async def read(method,params):
        return await main.rpc(client,cfg['rpc'],method,params)
    try:
        chain,block=await asyncio.gather(read('eth_chainId',[]),read('eth_blockNumber',[]))
        if int(chain,16)!=cfg['id']:
            out['reason']='CHAIN_ID_MISMATCH';return out
        block=int(block,16)
        address=main.PERMIT2.lower()
        prior=await read('eth_getCode',[address,hex(block)])
        if classify_code(prior,block)['state']!='CONTRACT_CODE_PRESENT':
            out['reason']='POSITIVE_CONTROL_CODE_NOT_OBSERVED';return out
        r=await resolve_contract(read,cfg['id'],address,block,prior)
        out.update(snapshot=r['snapshot'],resolution_state=r['resolution_state'],stop_reason=r['stop_reason'],logical_calls=r['budget']['logical_calls'],effective_authority=r['authority_status'])
        if (r['snapshot']['consistency']=='HASH_MATCH_BEFORE_AFTER_SINGLE_SOURCE' and r['resolution_state']=='PARTIAL' and r.get('root_code_comparison',{}).get('match') is True and r['stop_reason']=='UNSUPPORTED_DISPATCH' and r['authority_status']=='UNKNOWN'):
            out['status']='SCOPED_HASH_RPC_PASS'
        else:out['reason']='HASH_RPC_OR_OBSERVATION_INCOMPLETE'
    except Exception as exc:
        out['reason']='UPSTREAM_UNAVAILABLE_OR_INVALID';out['error_type']=type(exc).__name__
    return out

async def run():
    async with httpx.AsyncClient(follow_redirects=False,trust_env=False) as client:
        rows=await asyncio.gather(*(probe(client,k,c) for k,c in main.CHAINS.items()))
    return {'status':'PUBLIC_RPC_COMPATIBILITY_PASS' if all(r['status']=='SCOPED_HASH_RPC_PASS' for r in rows) else 'PUBLIC_RPC_COMPATIBILITY_HOLD','scope':'Default public endpoints, fixed contract positive control; not production or full wallet scan','chains':rows,'independent_corroboration':False,'production':'NOT_RECHECKED'}

if __name__=='__main__':print(json.dumps(asyncio.run(run()),indent=2))
