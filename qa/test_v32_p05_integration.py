"""Final integration regression: public API, chain validation and independent subject attempt."""
import asyncio
import pytest
import httpx
import main
import public_api
from test_v32_p03_authority import AuthorityFixture, A, B, C, DIRECT, clone, word, ZERO


def setup(monkeypatch, native, *, chain=8453, code=clone(B), fail_code=False):
    f=AuthorityFixture({A:code,B:DIRECT},owner=word(C))
    calls=[]
    monkeypatch.setenv('INDEXER_BASE','')
    monkeypatch.delenv('MORALIS_API_KEY',raising=False)
    monkeypatch.setattr(main,'alchemy_enabled',lambda key:False)
    monkeypatch.setattr(main,'alchemy_nft_enabled',lambda key:False)
    monkeypatch.setattr(main,'record_aggregate_scan',lambda:None)
    monkeypatch.setenv('GUARDIAN_PUBLIC_ENABLE_SCAN','true')
    monkeypatch.setattr(public_api,'_hits',__import__('collections').deque())
    async def rpc(client,url,method,params):
        calls.append(method)
        if method=='eth_chainId': return hex(chain)
        if method=='eth_blockNumber': return '0x7b'
        if method=='eth_getBalance':
            if isinstance(native,Exception):raise native
            return native
        if method=='eth_getCode' and params[-1]=='0x7b':
            if fail_code:raise RuntimeError('private endpoint')
            return code
        if method=='eth_getStorageAt' and params[-1]=='0x7b':return ZERO
        return await f.read(method,params)
    monkeypatch.setattr(main,'rpc',rpc)
    return calls

@pytest.mark.parametrize('native',[RuntimeError('private endpoint'),'0x','0x00','0x-1','0x'+'f'*65,None])
def test_native_failure_preserves_subject_and_wallet_uncertainty(monkeypatch,native):
    calls=setup(monkeypatch,native)
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=public_api.app),base_url='http://local') as client:
            response=await client.post('/api/scan',json={'address':A,'chains':['base']})
            assert response.status_code==200
            assert 'no-store' in response.headers['cache-control']
            return response.json()
    r=asyncio.run(exercise());c=r['chains'][0]
    assert r['summary']['security_clearance'] is False
    assert c['native_status']=='unverified' and c['native_balance'] is None and c['native_usd'] is None
    assert c['block']==123 and c['subject_intelligence']['state']=='CONTRACT_CODE_PRESENT'
    assert c['contract_xray']['contract_evidence']['authority']['effective_control_status']=='UNKNOWN'
    assert c['contract_xray']['snapshot']['consistency']=='HASH_MATCH_BEFORE_AFTER_SINGLE_SOURCE'
    assert c['coverage']['asset_valuation']['scope']=='NO_VERIFIED_BALANCES'
    assert c['coverage']['approvals_completeness']=='NOT_CHECKED_RPC_UNAVAILABLE'
    assert 'private endpoint' not in str(r)
    assert 'eth_getCode' in calls

def test_wrong_chain_stops_before_subject_or_balance(monkeypatch):
    calls=setup(monkeypatch,RuntimeError('no balance'),chain=1)
    c=asyncio.run(main.scan_chain(None,'base',main.CHAINS['base'],A))
    assert c['coverage']['inventory_status']=='CHAIN_ID_MISMATCH_STOPPED'
    assert 'eth_getCode' not in calls and 'eth_getBalance' not in calls
    assert 'contract_xray' not in c

@pytest.mark.parametrize('code,fail_code,state',[('0x',False,'NO_CODE_AT_BLOCK'),(DIRECT,True,'UNAVAILABLE')])
def test_native_and_code_failure_or_empty_remain_separate(monkeypatch,code,fail_code,state):
    setup(monkeypatch,RuntimeError('private endpoint'),code=code,fail_code=fail_code)
    c=asyncio.run(main.scan_chain(None,'base',main.CHAINS['base'],A))
    assert c['subject_intelligence']['state']==state and c['native_balance'] is None
    assert 'contract_xray' not in c
