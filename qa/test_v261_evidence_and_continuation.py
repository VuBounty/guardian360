"""V2.6.1 read-only source pagination, asset classification and permission gates."""
from __future__ import annotations
import asyncio
import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import main
import public_api
from forensic import classify_token, annotate_permission
from inventory_sources import validated_page_cursor, union_token_candidates

WALLET='0x'+'1'*40
TOKEN='0x'+'2'*40


def test_indexer_page_budget_retains_cursor_and_all_rows(monkeypatch):
    n=0
    async def indexer_get(client,base,path,params=None):
        nonlocal n
        n+=1
        return {'items':[{'page':n}], 'next_page_params':{'cursor':'after-'+str(n)}}
    monkeypatch.setattr(main,'indexer_get',indexer_get)
    pages=asyncio.run(main.indexer_pages(None,'https://indexer.example','/tokens',3))
    rows,complete=pages
    assert not complete and [x['page'] for x in rows]==[1,2,3]
    assert pages.next_page_params=={'cursor':'after-3'}
    assert pages.truncated_reason=='PAGE_BUDGET' and pages.pages_fetched==3


def test_partial_error_preserves_cursor_for_retry(monkeypatch):
    calls=0
    async def indexer_get(*args,**kwargs):
        nonlocal calls
        calls+=1
        if calls==1:return {'items':[{'page':1}], 'next_page_params':{'cursor':'again'}}
        raise TimeoutError('upstream timeout')
    monkeypatch.setattr(main,'indexer_get',indexer_get)
    pages=asyncio.run(main.indexer_pages(None,'https://indexer.example','/tokens',5))
    assert pages[0]==[{'page':1}] and pages[1] is False
    assert pages.next_page_params=={'cursor':'again'}
    assert pages.truncated_reason=='PAGE_ERROR:TimeoutError'


def test_cyclic_pagination_never_claims_complete(monkeypatch):
    async def indexer_get(*args,**kwargs):
        return {'items':[{'page':1}], 'next_page_params':{'cursor':'same'}}
    monkeypatch.setattr(main,'indexer_get',indexer_get)
    pages=asyncio.run(main.indexer_pages(None,'https://indexer.example','/tokens',10))
    assert len(pages[0])==2 and pages[1] is False
    assert pages.next_page_params is None and pages.truncated_reason=='CURSOR_LOOP'


@pytest.mark.parametrize('cursor',[{'type':'ERC-721'}, {'apiKey':'fake'}, {'host':'evil.example'},
                                  {'x':[]},{'cursor':{'nested':'no'}},{'cursor':'a'*1100},{}])
def test_continuation_rejects_invalid_or_override_cursor(monkeypatch,cursor):
    async def indexer_get(*args,**kwargs):
        raise AssertionError('No upstream call should be made')
    monkeypatch.setattr(main,'indexer_get',indexer_get)
    with pytest.raises((ValueError,AssertionError)):
        asyncio.run(main.continue_asset_inventory(None,WALLET,'ethereum','blockscout-compatible',cursor))


def test_blockscout_next_page_never_prices_unverified_assets(monkeypatch):
    calls=[]
    async def indexer_get(client,base,path,params=None):
        calls.append((base,path,params))
        return {'items':[{'token':{'type':'ERC-20','address_hash':TOKEN,'symbol':'USDT',
                                    'name':'Lookalike','decimals':'18','exchange_rate':'99999999',
                                    'reputation':'spam'},'value':str(10**22)}],
                'next_page_params':{'cursor':'NEXT'}}
    monkeypatch.setattr(main,'indexer_get',indexer_get)
    data=asyncio.run(main.continue_asset_inventory(None,WALLET,'base','blockscout-compatible',{'cursor':'FIRST'}))
    assert data['source_pages_exhausted'] is False
    assert data['next_page_params']=={'cursor':'NEXT'}
    assert len(data['tokens'])==1
    item=data['tokens'][0]
    assert item['usd_value'] is None and item['trusted_usd_eligible'] is False
    assert item['balance_verification']=='not_checked_continuation'
    assert {'INDEXER_ONLY','UNPRICED_OR_EXCLUDED','POTENTIAL_SPAM','TICKER_COLLISION_REVIEW'} <= set(item['risk_labels'])
    assert data['global_completeness']=='NOT_ESTABLISHED'
    assert calls[0][2] == {'type':'ERC-20','cursor':'FIRST'}


def test_moralis_continuation_bounds_source_and_never_prices(monkeypatch):
    monkeypatch.setenv('MORALIS_API_KEY','secret-in-memory')
    class R:
        def raise_for_status(self):pass
        def json(self):
            return {'result':[{'token_address':TOKEN,'balance':str(10**18),'decimals':18,
                               'symbol':'ABC','usd_value':'10000000000','possible_spam':True}],
                    'cursor':None}
    class Client:
        async def get(self,url,params,headers,timeout):
            assert url.startswith('https://deep-index.moralis.io/')
            assert headers['X-API-Key']=='secret-in-memory'
            assert params['cursor']=='FIRST'
            return R()
    data=asyncio.run(main.continue_asset_inventory(Client(),WALLET,'arbitrum','moralis',{'cursor':'FIRST'}))
    assert data['source_pages_exhausted'] is True and data['next_page_params'] is None
    assert data['tokens'][0]['usd_value'] is None
    assert data['tokens'][0]['risk_assessment']['verified_safe'] is False


def test_contract_price_without_rpc_evidence_is_never_trusted():
    t=classify_token({'contract':'0xdac17f958d2ee523a2206206994597c13d831ec7',
                      'symbol':'USDT','balance':'100', 'usd_value':'100',
                      'price_source':'defillama_by_chain_and_contract'},'ethereum')
    assert not t['trusted_usd_eligible']
    assert 'BALANCE_NOT_VERIFIED' in t['risk_labels']


def test_known_verified_balance_with_good_quote_does_not_mean_safe():
    t=classify_token({'contract':'0xdac17f958d2ee523a2206206994597c13d831ec7',
                      'symbol':'USDT','balance':'100', 'usd_value':'100',
                      'balance_verification':'verified',
                      'price_source':'defillama_by_chain_and_contract'},'ethereum')
    assert t['trusted_usd_eligible']
    assert {'BALANCE_VERIFIED','RECOGNIZED_CONTRACT_IDENTITY'} <= set(t['risk_labels'])
    assert t['risk_assessment']['verified_safe'] is False


def test_source_conflict_is_evidence_not_scamming_accusation():
    t=classify_token({'contract':TOKEN,'symbol':'ALT', 'balance':'5',
                      'provider_balance_conflict':True},'bsc')
    assert 'SOURCE_BALANCE_CONFLICT' in t['risk_labels']
    assert t['risk_assessment']['priority']=='REVIEW'
    assert t['risk_assessment']['verified_safe'] is False


def test_permission_labels_are_standard_specific_not_malicious_verdict():
    for kind,expected in [('erc20_allowance','ERC20'),('nft_operator','ERC721_OR_ERC1155_OPERATOR'),
                          ('permit2_spender','PERMIT2_ALLOWANCE_TRANSFER')]:
        out=annotate_permission({'kind':kind,'unlimited':True, 'active':True})
        assert out['permission_standard']==expected
        assert out['risk_severity']=='ELEVATED_EXPOSURE'
        assert out['is_malicious_confirmed'] is False


def test_extra_public_route_is_read_only_and_revoke_absent():
    routes={r.path for r in public_api.app.routes}
    assert routes=={'/api/health','/api/chains','/api/scan','/api/inventory/continue'}
    assert not any('revoke' in r or 'sign' in r or 'broadcast' in r for r in routes)


def test_continuation_closed_when_scan_disabled(monkeypatch):
    monkeypatch.setenv('GUARDIAN_PUBLIC_ENABLE_SCAN','false')
    r=TestClient(public_api.app).post('/api/inventory/continue',json={
        'address':WALLET,'chain':'base','source':'blockscout-compatible','cursor':{'cursor':'X'}})
    assert r.status_code==503


def test_unpriced_and_spam_sources_merged_without_ticker_dedup():
    a,b='0x'+'3'*40,'0x'+'4'*40
    rows,stats=union_token_candidates([
        {'contract':a,'symbol':'FAKE','raw_balance':'4','source':'indexer'},
        {'contract':b,'symbol':'FAKE','raw_balance':'3','source':'indexer'}])
    assert len(rows)==2 and stats['unique_contracts']==2


def test_nft_source_continuation_preserves_erc721_and_erc1155_and_never_prices(monkeypatch):
    nft_contract='0x'+'5'*40
    async def indexer_get(client,base,path,params=None):
        assert path.endswith('/nft')
        assert params=={'token_id':'19','items_count':50}
        return {'items':[
            {'token':{'address_hash':nft_contract,'type':'ERC-721','symbol':'ART'},'id':'20'},
            {'token':{'address_hash':nft_contract,'type':'ERC-1155','symbol':'EDITION'},'token_id':'21','value':'3'},
            {'token':{'address_hash':nft_contract,'type':'ERC-721'},'id':'not-a-number'}],
            'next_page_params':None}
    monkeypatch.setattr(main,'indexer_get',indexer_get)
    data=asyncio.run(main.continue_asset_inventory(None,WALLET,'ethereum','blockscout-nft',
               {'token_id':'19','items_count':50}))
    assert data['tokens']==[]
    assert len(data['nft_assets'])==2
    assert {row['standard'] for row in data['nft_assets']}=={'ERC-721','ERC-1155'}
    assert all(row['usd_value'] is None for row in data['nft_assets'])
    assert all(row['verification_status']=='INDEXER_REPORTED_NOT_ONCHAIN_RECHECKED' for row in data['nft_assets'])
    assert data['source_pages_exhausted'] is True and data['revoke_enabled'] is False


def test_nft_bad_metadata_does_not_create_a_holding():
    from main import parse_indexed_nft
    assert parse_indexed_nft({'token':{'address_hash':TOKEN,'type':'ERC-721'},'id':'abc'},'https://etherscan.io') is None
    assert parse_indexed_nft({'token':{'address_hash':TOKEN,'type':'ERC-404'},'id':'123'},'https://etherscan.io') is None
    assert parse_indexed_nft({'token':{'address_hash':TOKEN,'type':'ERC-721'},'id':'1','value':'0'},'https://etherscan.io') is None
