"""V3 deterministic evidence and contract-observation regression checks."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from evidence_v3 import project_v3, STATUSES
from subject_v3 import classify_code, decode_eip1967_storage


def fake_report():
    return {'asset_register':{'assets':[
        {'id':'1:ERC20:'+'1'*40,'chain_id':1,'standard':'ERC20','contract':'0x'+'1'*40,
         'verification':'NOT_VERIFIED','value_usd':None,'category':'suspected_spam',
         'reasons':['Unsolicited indexing signal'], 'source':['indexer-A']},
        {'id':'56:ERC20:'+'1'*40,'chain_id':56,'standard':'ERC20','contract':'0x'+'1'*40,
         'verification':'VERIFIED','value_usd':None,'category':'recognized','source':['indexer-B'],
         'provider_balance_conflict':True}]},
         'chains':[{'chain':'ethereum','chain_id':1,'block':123,'native_status':'verified',
          'coverage':{'inventory_sources':[{'name':'indexer-A','state':'unavailable'}]}},
         {'chain':'bsc','chain_id':56,'block':777,'native_status':'verified',
          'coverage':{'inventory_sources':[{'name':'indexer-B','state':'exhausted'}]}}]}


def test_seven_labels_are_distinct():
    assert len(STATUSES)==7 and 'VERIFIED' in STATUSES and 'CONFLICTING' in STATUSES


def test_unpriced_spam_and_conflicts_are_all_retained():
    data=project_v3(fake_report())
    assert data['simple']['unpriced_assets']==2
    assert data['simple']['needs_review']==1
    assert data['advanced']['asset_count']==2
    assert {'SUSPECTED','CONFLICTING','UNKNOWN','VERIFIED','SUPPORTED'} <= set(c['status'] for c in data['claims'])


def test_exhausted_indexer_not_global_complete():
    data=project_v3(fake_report())
    assert data['global_completeness']=='NOT_ESTABLISHED'
    assert all(not c['global_discovery_complete'] for c in data['chain_coverage'])
    assert not data['simple']['approval_discovery_complete']
    assert not data['simple']['recoverable_value_verified']


def test_claim_includes_chain_block_method_and_source():
    c=next(c for c in project_v3(fake_report())['claims'] if c['status']=='VERIFIED')
    assert c['block_number']==777 and c['chain_id']==56
    assert c['method']==['eth_call(balanceOf)']
    assert set(c['sources'])=={'indexer-B','configured-rpc'}
    assert c['tx_hash'] is None


def test_no_code_at_block_not_claimed_as_eoa():
    x=classify_code('0x',44)
    assert x['state']=='NO_CODE_AT_BLOCK' and x['evidence_status']=='VERIFIED'


def test_invalid_code_is_unknown():
    assert classify_code('0xZZ',1)['state']=='UNKNOWN'
    assert classify_code(None,1)['state']=='UNKNOWN'


def test_7702_designation_is_not_a_contract_identity_certificate():
    x=classify_code('0xef0100'+'a'*40,4)
    assert x['state']=='EIP7702_DELEGATION'
    assert x['delegate']=='0x'+'a'*40
    assert not x['issuer_authenticated'] and not x['authority_verified']


def test_code_sha256_is_explicitly_not_keccak_evm_codehash():
    x=classify_code('0x60016000',10)
    assert x['state']=='CONTRACT_CODE_PRESENT'
    assert len(x['bytecode_sha256'])==64
    assert x['bytecode_length']==4


def test_nonzero_eip1967_slot_is_hint_not_proof():
    x=decode_eip1967_storage('0x'+'0'*24+'1'*40,'admin',7)
    assert x['evidence_status']=='SUPPORTED'
    assert 'no proof' in x['meaning']


def test_bad_slot_never_infers_ownership():
    x=decode_eip1967_storage('0x'+'f'*64,'implementation',8)
    assert x['evidence_status']=='CONFLICTING'
    assert x['value_address'] is None


def test_no_sign_or_revoke_permission_in_evidence_layer():
    x=project_v3(fake_report())['permissions']
    assert not any(x.values())


def test_no_false_listing_or_sellability_claims():
    x=project_v3(fake_report())
    assert x['advanced']['issuer_authentication']=='NOT_IMPLEMENTED'
    assert x['advanced']['sellability_simulation']=='NOT_IMPLEMENTED'
