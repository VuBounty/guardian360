"""Deterministic P02b fixtures; never live-chain or security attestations."""
import asyncio
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from contract_xray_v32 import resolve_contract, BEACON_SLOT
from subject_v3 import EIP1967_IMPLEMENTATION, EIP1967_ADMIN

A, B, C, D, E, F = ['0x'+x*40 for x in 'abcdef']
H = '0x'+'12'*32
H2 = '0x'+'34'*32
ZERO = '0x'+'00'*32
TAG = {'blockHash': H, 'requireCanonical': True}
DIRECT = '0x60016000'

def clone(target): return '0x363d3d373d3d3d363d73'+target[2:]+'5af43d82803e903d91602b57fd5bf3'
def word(target): return '0x'+'00'*12+target[2:]

class Fixture:
    def __init__(self, codes, slots=None, beacon=ZERO, end=H):
        self.codes=codes; self.slots=slots or {}; self.beacon=beacon; self.end=end; self.calls=[]; self.headers=0
    async def read(self, method, params):
        self.calls.append((method, params))
        if method=='eth_getBlockByNumber':
            assert params==['0x7b',False]
            self.headers+=1
            return {'number':'0x7b','hash':H if self.headers==1 else self.end}
        assert params[-1]==TAG
        if method=='eth_getCode': v=self.codes[params[0]]
        elif method=='eth_getStorageAt':
            assert params[0]==A  # Never read implementation's own storage.
            v=self.slots.get(params[1],ZERO)
        elif method=='eth_call':
            if params[0]=={'to':A,'data':'0x8da5cb5b','gas':'0x186a0'}: v=ZERO
            else:
                assert params[0]=={'to':B,'data':'0x5c60da1b','gas':'0x186a0'}
                v=self.beacon
        else: raise AssertionError(method)
        if isinstance(v,Exception): raise v
        return v
    def resolve(self, prior=None, **kwargs):
        result=asyncio.run(resolve_contract(self.read,8453,A,123,self.codes[A] if prior is None else prior,**kwargs))
        assert result['budget']['logical_calls']==len(self.calls)<=12
        assert result['authority_status']==result['effective_execution_status']=='UNKNOWN'
        assert result['independent_corroboration'] is False
        return result

def test_exact_nested_clone_storage_context():
    f=Fixture({A:clone(B),B:clone(C),C:DIRECT})
    r=f.resolve()
    assert [n['code_address'] for n in r['nodes']]==[A,B,C]
    assert {n['storage_address'] for n in r['nodes']}=={A}
    assert len(r['edges'])==2 and all(e['execution_verified'] is False for e in r['edges'])
    assert r['stop_reason']=='UNSUPPORTED_DISPATCH' and r['resolution_state']=='PARTIAL'
    assert r['snapshot']['consistency']=='HASH_MATCH_BEFORE_AFTER_SINGLE_SOURCE'
    assert {s['storage_address'] for s in r['storage_observations']}=={A}
    assert {s['code_address'] for s in r['storage_observations']}=={C}

@pytest.mark.parametrize('target,reason', [('0x','NO_CODE_OBSERVED'),('0xGG','INVALID_OR_OVERSIZED_CODE'),(RuntimeError('credential-bearing private endpoint'),'RPC_UNAVAILABLE'),('0x'+'aa'*65537,'INVALID_OR_OVERSIZED_CODE')])
def test_target_failure_is_partial(target,reason):
    r=Fixture({A:clone(B),B:target}).resolve()
    assert r['stop_reason']==reason and r['resolution_state']=='PARTIAL'
    assert 'credential-bearing' not in str(r)

@pytest.mark.parametrize('codes', [{A:clone(A)},{A:clone(B),B:clone(A)}])
def test_cycle(codes):
    r=Fixture(codes).resolve()
    assert r['stop_reason']=='CYCLE'
    assert len(r['nodes'])==len(codes)

def test_edge_ceiling():
    r=Fixture({A:clone(B),B:clone(C),C:clone(D),D:clone(E),E:clone(F),F:DIRECT}).resolve(max_edges=999)
    assert r['stop_reason']=='EDGE_BUDGET' and len(r['edges'])==4

def test_call_ceiling_preserves_closing_header():
    f=Fixture({A:clone(B),B:DIRECT})
    r=f.resolve(max_calls=4)
    assert r['stop_reason']=='CALL_BUDGET' and f.headers==2
    assert r['budget']['logical_calls']==4

def test_zero_budget():
    r=Fixture({A:DIRECT}).resolve(max_calls=0)
    assert r['resolution_state']=='UNAVAILABLE' and r['budget']['logical_calls']==0

def test_timeout():
    async def slow(*args): await asyncio.sleep(1)
    r=asyncio.run(resolve_contract(slow,8453,A,123,DIRECT,timeout=.001))
    assert r['stop_reason']=='TIME_BUDGET' and r['resolution_state']=='UNAVAILABLE'

def test_root_conflict():
    r=Fixture({A:DIRECT}).resolve(prior=clone(B))
    assert r['stop_reason']=='ROOT_CODE_CONFLICT' and r['resolution_state']=='CONFLICTING'
    assert r['nodes'][0]['evidence_status']=='CONFLICTING'

def test_header_conflict_retains_observations():
    r=Fixture({A:clone(B),B:DIRECT},end=H2).resolve()
    assert r['resolution_state']==r['snapshot']['consistency']=='CONFLICTING'
    assert all(e['evidence_status']=='CONFLICTING' for e in r['edges']+r['nodes']+r['storage_observations'])

def test_invalid_final_header_downgrades():
    r=Fixture({A:DIRECT},end='bad').resolve()
    assert r['snapshot']['consistency']=='UNAVAILABLE'
    assert r['nodes'][0]['evidence_status']=='UNKNOWN'

@pytest.mark.parametrize('header',[None,{}, {'number':'0x7c','hash':H}, {'number':'0x7b','hash':ZERO}, {'number':'0x7b','hash':'0x01'}])
def test_invalid_initial_header(header):
    async def read(*args): return header
    r=asyncio.run(resolve_contract(read,8453,A,123,DIRECT))
    assert r['stop_reason']=='INVALID_BLOCK_HEADER' and not r['nodes']

def test_hash_unsupported_no_number_fallback():
    f=Fixture({A:RuntimeError('unsupported block object')})
    r=f.resolve(prior=DIRECT)
    assert r['resolution_state']=='UNAVAILABLE' and r['stop_reason']=='RPC_UNAVAILABLE'
    assert all(p[-1]==TAG for m,p in f.calls if m=='eth_getCode')

def test_slot_spoof_no_edge():
    r=Fixture({A:DIRECT},slots={EIP1967_IMPLEMENTATION:word(C),EIP1967_ADMIN:word(D)}).resolve()
    assert not r['edges'] and r['stop_reason']=='UNSUPPORTED_DISPATCH'
    assert r['storage_observations'][0]['value_address']==C
    assert r['storage_observations'][1]['value_address']==D

def test_slot_nonaddress_and_malformed():
    r=Fixture({A:DIRECT},slots={EIP1967_IMPLEMENTATION:'0x'+'ff'*32,EIP1967_ADMIN:'invalid'}).resolve()
    assert r['storage_observations'][0]['original_decode_status']=='CONFLICTING'
    assert r['storage_observations'][1]['evidence_status']=='UNKNOWN'
    assert not r['edges']

@pytest.mark.parametrize('raw,target',[(word(C),C),(ZERO,None),('0x1234',None),('0x'+'ff'*32,None)])
def test_beacon_getter_is_observation_not_dispatch(raw,target):
    r=Fixture({A:DIRECT},slots={BEACON_SLOT:word(B)},beacon=raw).resolve()
    assert r['beacon_observation']['value_address']==target
    assert r['beacon_observation']['dispatch_verified'] is False
    assert not r['edges']

def test_beacon_failure_retains_slot():
    r=Fixture({A:DIRECT},slots={BEACON_SLOT:word(B)},beacon=RuntimeError('revert')).resolve()
    assert r['stop_reason']=='RPC_UNAVAILABLE' and len(r['storage_observations'])==3
    assert r['beacon_observation'] is None

def test_two_slot_conflict_no_beacon_call():
    f=Fixture({A:DIRECT},slots={BEACON_SLOT:word(B),EIP1967_IMPLEMENTATION:word(C)})
    r=f.resolve()
    assert not r['edges'] and r['beacon_observation'] is None
    assert not any(m=='eth_call' for m,p in f.calls)

@pytest.mark.parametrize('codes',[{A:'0xef0100'+B[2:],B:'0xef0100'+C[2:]},{A:clone(B),B:'0xef0100'+C[2:]}])
def test_delegation_not_recursively_followed(codes):
    r=Fixture(codes).resolve()
    assert len(r['edges'])==1 and len(r['nodes'])==2
    assert r['stop_reason']=='DELEGATION_SEMANTICS_UNRESOLVED'

def test_direct_delegation_target_observation():
    r=Fixture({A:'0xef0100'+B[2:],B:DIRECT}).resolve()
    assert r['edges'][0]['kind']=='EIP7702_DESIGNATION_OBSERVATION'
    assert r['stop_reason']=='DELEGATION_SEMANTICS_UNRESOLVED'

def test_cross_chain_same_address_distinct_chain():
    f=Fixture({A:DIRECT});g=Fixture({A:clone(B),B:DIRECT})
    r=f.resolve(); s=asyncio.run(resolve_contract(g.read,1,A,123,clone(B)))
    assert r['chain_id']==8453 and s['chain_id']==1
    assert not r['edges'] and len(s['edges'])==1

@pytest.mark.parametrize('address,chain,block', [('bad',1,123),(A,0,123),(A,1,-1),(A,True,123)])
def test_invalid_context(address,chain,block):
    async def read(*args): raise AssertionError('no RPC expected')
    r=asyncio.run(resolve_contract(read,chain,address,block,DIRECT))
    assert r['stop_reason']=='INVALID_CONTEXT' and r['budget']['logical_calls']==0

@pytest.mark.parametrize('fail',[False,True])
def test_scan_sidecar_is_additive_and_wallet_survives(monkeypatch,fail):
    import main
    f=Fixture({A:clone(B),B:DIRECT})
    monkeypatch.setenv('INDEXER_BASE','')
    monkeypatch.delenv('MORALIS_API_KEY',raising=False)
    monkeypatch.setattr(main,'alchemy_enabled',lambda key:False)
    monkeypatch.setattr(main,'alchemy_nft_enabled',lambda key:False)
    async def rpc(client,url,method,params):
        if method=='eth_getCode' and params[-1]=='0x7b':return clone(B)
        if method=='eth_getStorageAt' and params[-1]=='0x7b':return ZERO
        if method in ('eth_getBlockByNumber','eth_getCode','eth_getStorageAt','eth_call'):
            if fail: raise RuntimeError('private endpoint')
            return await f.read(method,params)
        return {'eth_chainId':hex(8453),'eth_blockNumber':hex(123),'eth_getBalance':hex(1)}[method]
    async def valuation(*args):return [],{'balance_verification_failures':0,'price_service':'no_quote'}
    async def enrich(client,key,tokens):return tokens,{}
    async def price(*args):return None,'no_quote'
    async def logs(*args):return [],{'status':'none'}
    async def allowance(*args):return None
    for name,fn in [('rpc',rpc),('reconcile_assets',valuation),('enrich_tokens',enrich),('native_usd_quote',price),('fetch_rpc_logs',logs),('scan_permit2',logs),('check_candidate',allowance)]:monkeypatch.setattr(main,name,fn)
    out=asyncio.run(main.scan_chain(None,'base',main.CHAINS['base'],A))
    assert out['native_status']=='verified' and out['block']==123
    assert out['subject_intelligence']['canonical_erc1167']['embedded_target']==B
    assert out['contract_xray']['resolution_state']==('UNAVAILABLE' if fail else 'PARTIAL')
    assert 'private endpoint' not in str(out['contract_xray'])
    assert out['contract_xray']['contract_evidence']['authority']['effective_control_status']=='UNKNOWN'
    if not fail: assert out['contract_xray']['owner_observation']['call_address']==A
