"""Bounded Ethereum NFT positive control, opt-in provider credential only.
No secret/raw response logging. No external metadata fetching or transaction.
"""
import asyncio
import json
import os
import re
import httpx
import main
import public_api
from alchemy_inventory_v31 import alchemy_nft_index, parse_alchemy_nft, alchemy_key

WALLET='0xd8da6bf26964af9d7eed9e03e53415d37aa96045'
HOST='https://eth-mainnet.g.alchemy.com'
HASH=re.compile(r'0x[0-9a-fA-F]{64}')
ADDRESS=re.compile(r'0x[0-9a-fA-F]{40}')

async def positive_control(client,key):
    out={'status':'HOLD','scope':'Ethereum fixed public QA reference; one compact page, one typed page, up to 12 NFT ownership calls at a single block; no global completeness.'}
    headers={'Authorization':'Bearer '+key}
    async def read(method,params):
        response=await client.post(HOST+'/v2',headers=headers,json={'jsonrpc':'2.0','id':1,'method':method,'params':params},timeout=18)
        response.raise_for_status();data=response.json()
        if data.get('error') is not None or 'result' not in data:raise ValueError('RPC_RESULT_UNAVAILABLE')
        return data['result']
    if int(await read('eth_chainId',[]),16)!=1:raise ValueError('CHAIN_MISMATCH')
    block=await read('eth_getBlockByNumber',['latest',False]);number=block['number'];h=block['hash']
    if not HASH.fullmatch(h) or not re.fullmatch(r'0x[0-9a-fA-F]+',number):raise ValueError('BLOCK_INVALID')
    # Compare the provider's compact response to the typed parser, without saving raw metadata.
    try:
        compact=await client.get(HOST+'/nft/v3/getNFTsForOwner',headers=headers,params={'owner':WALLET,'pageSize':100,'withMetadata':'false'},timeout=18)
        compact.raise_for_status();raw=compact.json()['ownedNfts']
        if not isinstance(raw,list) or len(raw)>100:raise ValueError('COMPACT_RESPONSE_INVALID')
        out['compact']={'status':'OBSERVED','rows':len(raw),'flat_contract_address_rows':sum(isinstance(r,dict) and isinstance(r.get('contractAddress'),str) for r in raw),'typed_parser_accepts':sum(parse_alchemy_nft(r,'https://etherscan.io') is not None for r in raw)}
    except Exception as exc:out['compact']={'status':'UNAVAILABLE','error_type':type(exc).__name__}
    page=await alchemy_nft_index(client,WALLET,'ethereum','https://etherscan.io',max_pages=1)
    nfts=page[0]
    out['typed']={'parsed_rows':len(nfts),'source_exhausted':page[1],'reason':page.truncated_reason,'erc721':sum(n['standard']=='ERC-721' for n in nfts),'erc1155':sum(n['standard']=='ERC-1155' for n in nfts)}
    async def check(n):
        try:
            contract=n['contract'];tid=int(n['token_id'])
            if not ADDRESS.fullmatch(contract) or not 0<=tid<1<<256:raise ValueError('NFT_IDENTITY')
            if n['standard']=='ERC-721':data='0x6352211e'+format(tid,'064x')
            elif n['standard']=='ERC-1155':data='0x00fdd58e'+WALLET[2:].zfill(64)+format(tid,'064x')
            else:raise ValueError('NFT_TYPE')
            raw=await read('eth_call',[{'to':contract,'data':data},number])
            if not isinstance(raw,str) or not HASH.fullmatch(raw):raise ValueError('ABI_RETURN')
            v=int(raw,16)
            if n['standard']=='ERC-721':
                if v>>160:raise ValueError('ABI_ADDRESS')
                return 'HELD' if v==int(WALLET,16) else 'NOT_HELD'
            return 'HELD' if v>0 else 'NOT_HELD'
        except Exception:return 'UNAVAILABLE'
    # At most three concurrent calls; deterministic candidate order, no adaptive unbounded queries.
    sem=asyncio.Semaphore(3)
    async def bounded(n):
        async with sem:return await check(n)
    checks=await asyncio.gather(*(bounded(n) for n in nfts[:12]))
    last=await read('eth_getBlockByNumber',[number,False]);consistent=last.get('number')==number and str(last.get('hash','')).lower()==h.lower()
    out['ownership']={'block_number':int(number,16),'block_hash':h,'hash_match_before_after':consistent,'checked':len(checks),'held':checks.count('HELD'),'not_held':checks.count('NOT_HELD'),'unavailable':checks.count('UNAVAILABLE')}
    if nfts and consistent and checks.count('HELD')>0 and not str(page.truncated_reason).startswith('NFT_SCHEMA_UNRESOLVED_ROWS:'):
        out['status']='SCOPED_TYPED_NFT_POSITIVE_PASS'
    return out

async def run():
    key=alchemy_key()
    result={'status':'HOLD','scope':'Opt-in live Alchemy NFT positive control and Ethereum public API integration, not production.'}
    if not key:return dict(result,reason='KEY_NOT_CONFIGURED')
    try:
        async with httpx.AsyncClient(trust_env=False,follow_redirects=False,timeout=18) as client:
            result['provider']=await positive_control(client,key)
        # Actual local public API, with the same configured Alchemy provider.
        main.record_aggregate_scan=lambda:None
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=public_api.app),base_url='http://local',timeout=100) as c:
            response=await c.post('/api/scan',json={'address':WALLET,'chains':['ethereum']})
            response.raise_for_status();data=response.json();chain=data['chains'][0]
            src=next((s for s in chain.get('coverage',{}).get('inventory_sources',[]) if s.get('name')=='alchemy-nft'),{})
            nft=chain.get('nft_assets') or []
            register=[a for a in data.get('asset_register',{}).get('assets',[]) if a.get('standard') in ('ERC721','ERC1155')]
            result['public_api']={'chain':chain.get('chain'),'native_status':chain.get('native_status'),'source_state':src.get('state'),'source_observations':src.get('observations',0),'source_truncated_reason':src.get('truncated_reason'),'nft_records':len(nft),'register_nft_records':len(register),'all_nfts_unpriced':all(n.get('usd_value') is None for n in nft),'global_completeness':data.get('asset_register',{}).get('global_completeness')}
            ok=(chain.get('chain')=='ethereum' and chain.get('native_status')=='verified' and src.get('state') in ('partial','exhausted') and src.get('observations',0)>0 and bool(nft) and bool(register) and all(n.get('usd_value') is None for n in nft) and data.get('asset_register',{}).get('global_completeness')=='NOT_ESTABLISHED' and not str(src.get('truncated_reason')).startswith('NFT_SCHEMA_UNRESOLVED_ROWS:'))
            if ok and result['provider']['status']=='SCOPED_TYPED_NFT_POSITIVE_PASS':result['status']='SCOPED_LIVE_NFT_INTEGRATION_PASS'
    except Exception as e:result['error_type']=type(e).__name__
    return result

if __name__=='__main__':
    os.environ.update(GUARDIAN_PUBLIC_ENABLE_SCAN='true',MAX_TOKEN_PAGES='1',MAX_TX_PAGES='1',APPROVAL_LOG_LOOKBACK_BLOCKS='32',G360_ALCHEMY_INVENTORY_ENABLE='true',G360_ALCHEMY_NFT_ENABLE='true',G360_ALCHEMY_RPC_ENABLE='false')
    print(json.dumps(asyncio.run(run()),indent=2))
