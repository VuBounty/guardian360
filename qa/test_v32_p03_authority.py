"""Offline P03 authority/evidence tests; no live RPC or control assertions."""
import asyncio
import pytest
from test_v32_p02b_resolver import Fixture, A, B, C, D, H, H2, ZERO, DIRECT, TAG, clone, word
from contract_xray_v32 import resolve_contract, BEACON_SLOT
from subject_v3 import EIP1967_ADMIN, EIP1967_IMPLEMENTATION
from contract_evidence_v32 import decode_owner

class AuthorityFixture(Fixture):
    def __init__(self, *args, owner=ZERO, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner=owner
    async def read(self, method, params):
        if method=='eth_call' and params[0].get('data')=='0x8da5cb5b':
            self.calls.append((method,params))
            assert params==[{'to':A,'data':'0x8da5cb5b','gas':'0x186a0'},TAG]
            if isinstance(self.owner,Exception): raise self.owner
            return self.owner
        return await super().read(method,params)

def claims(r,kind): return [c for c in r['contract_evidence']['claims'] if c['kind']==kind]

@pytest.mark.parametrize('raw,state,expected',[(ZERO,'ZERO_ADDRESS_RETURN','0x'+'0'*40),(word(B),'ADDRESS_RETURN',B),('0x'+'ff'*32,'NON_ADDRESS_RETURN',None),('0x1234','INVALID_RETURN',None),(None,'INVALID_RETURN',None),('0x'+'gg'*32,'INVALID_RETURN',None),(word(B)+'00','INVALID_RETURN',None)])
def test_owner_decode(raw,state,expected):
    r=decode_owner(raw); assert r['state']==state and r['value_address']==expected

@pytest.mark.parametrize('raw,status',[(ZERO,'SUPPORTED'),(word(B),'SUPPORTED'),('0x1234','UNKNOWN'),('0x'+'ff'*32,'UNKNOWN'),(RuntimeError('sensitive provider text'),'UNAVAILABLE')])
def test_owner_claim_not_control(raw,status):
    r=AuthorityFixture({A:DIRECT},owner=raw).resolve()
    assert claims(r,'OWNER_GETTER_OBSERVATION')[0]['status']==status
    assert claims(r,'EFFECTIVE_AUTHORITY')[0]['status']=='UNKNOWN'
    assert r['contract_evidence']['authority']['ownership_renunciation_status']=='UNKNOWN'
    assert 'sensitive provider text' not in str(r)

@pytest.mark.parametrize('admin,owner',[(B,B),(B,C),(B,'0x'+'0'*40)])
def test_roles_not_equated(admin,owner):
    r=AuthorityFixture({A:DIRECT},slots={EIP1967_ADMIN:word(admin)},owner=word(owner)).resolve()
    assert claims(r,'ADMIN_SLOT_OBSERVATION')[0]['observation']['value_address']==admin
    assert claims(r,'OWNER_GETTER_OBSERVATION')[0]['observation']['value_address']==owner
    assert r['contract_evidence']['authority']['effective_control_status']=='UNKNOWN'
    assert all(c['status']!='CONFLICTING' for c in r['contract_evidence']['claims'])

def test_clone_owner_calls_original_context():
    f=AuthorityFixture({A:clone(B),B:DIRECT},owner=word(C));r=f.resolve()
    assert claims(r,'OWNER_GETTER_OBSERVATION')[0]['observation']['call_address']==A
    assert all(p[0]['to']==A for m,p in f.calls if m=='eth_call')

@pytest.mark.parametrize('codes',[{A:clone(A)},{A:clone(B),B:'0x'},{A:'0xef0100'+B[2:],B:DIRECT},{A:'0x'}])
def test_unsupported_path_no_owner(codes):
    r=AuthorityFixture(codes).resolve();assert r['owner_observation'] is None
    assert not claims(r,'OWNER_GETTER_OBSERVATION')

def test_conflicting_proxy_hints_no_owner():
    f=AuthorityFixture({A:DIRECT},slots={EIP1967_IMPLEMENTATION:word(C),BEACON_SLOT:word(B)})
    r=f.resolve();assert r['owner_observation'] is None and not any(m=='eth_call' for m,p in f.calls)

@pytest.mark.parametrize('end,status',[(H2,'CONFLICTING'),('bad','UNKNOWN')])
def test_closing_header_downgrades_owner(end,status):
    r=AuthorityFixture({A:DIRECT},owner=word(B),end=end).resolve()
    assert claims(r,'OWNER_GETTER_OBSERVATION')[0]['status']==status
    assert claims(r,'OWNER_GETTER_OBSERVATION')[0]['observation']['value_address']==B
    assert claims(r,'EFFECTIVE_AUTHORITY')[0]['status']=='UNKNOWN'

def test_owner_budget_reserves_closing_header():
    f=AuthorityFixture({A:DIRECT});r=f.resolve(max_calls=6)
    assert r['owner_observation']['reason']=='CALL_BUDGET' and f.headers==2
    assert len(f.calls)==6 and not any(m=='eth_call' for m,p in f.calls)

def test_provenance_dependency_integrity():
    r=AuthorityFixture({A:clone(B),B:DIRECT},owner=word(C)).resolve()
    items=r['contract_evidence']['claims'];seen=set()
    for c in items:
        assert c['claim_id'] not in seen and set(c['dependencies'])<=seen
        seen.add(c['claim_id']);assert c['chain_id']==8453 and c['block_hash']==H and c['subject_address']==A
        assert c['source']=='configured_chain_rpc' and not c['independent_corroboration']
    assert set(r['contract_evidence']['authority']['observation_claim_ids'])<=seen

def test_cross_chain_claim_ids_distinct():
    f=AuthorityFixture({A:DIRECT});g=AuthorityFixture({A:DIRECT})
    r=f.resolve();s=asyncio.run(resolve_contract(g.read,1,A,123,DIRECT))
    assert {x['claim_id'] for x in r['contract_evidence']['claims']}.isdisjoint(x['claim_id'] for x in s['contract_evidence']['claims'])

def test_root_conflict_preserves_both_fingerprints():
    r=AuthorityFixture({A:DIRECT}).resolve(prior=clone(B))
    c=claims(r,'ROOT_CODE_COMPARISON')[0]
    assert c['status']=='CONFLICTING' and c['observation']['match'] is False
    assert c['observation']['prior_block_hash'] is None
    assert c['observation']['prior_block_number_observation']['bytecode_sha256']!=c['observation']['hash_pinned_observation']['bytecode_sha256']
    assert claims(r,'SNAPSHOT_CONSISTENCY')[0]['status']=='SUPPORTED'
    assert r['owner_observation'] is None
