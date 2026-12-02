"""Final V3.1 closure coverage: NFT source, continuation UI, onchain NFT verification.
All tests use deterministic MockTransport; no real secrets or network requests.
"""
import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
import alchemy_inventory_v31 as ai
import main
import public_api

WALLET = '0x' + 'a'*40
TOKEN = '0x' + 'b'*40
NFT = '0x' + 'c'*40


def enable(monkeypatch):
    monkeypatch.setenv('ALCHEMY_API_KEY', 'LOCAL_TEST_ONLY_NOT_A_SECRET')
    monkeypatch.setenv('G360_ALCHEMY_INVENTORY_ENABLE', 'true')
    monkeypatch.setenv('G360_ALCHEMY_NFT_ENABLE', 'true')
    monkeypatch.delenv('G360_ALCHEMY_TOKEN_CHAINS', raising=False)


def test_nft_source_optin_five_chains(monkeypatch):
    monkeypatch.setenv('ALCHEMY_API_KEY', 'LOCAL_TEST_ONLY_NOT_A_SECRET')
    monkeypatch.setenv('G360_ALCHEMY_INVENTORY_ENABLE', 'true')
    monkeypatch.delenv('G360_ALCHEMY_NFT_ENABLE', raising=False)
    assert not ai.alchemy_nft_enabled('ethereum')
    monkeypatch.setenv('G360_ALCHEMY_NFT_ENABLE', 'true')
    assert all(ai.alchemy_nft_enabled(c) for c in main.CHAINS)
    assert 'alchemy-nft' in public_api.InventoryContinuation.model_fields['source'].annotation.__args__


def test_nft_parsing_no_filters_no_price(monkeypatch):
    enable(monkeypatch)
    calls = []
    def handler(req):
        calls.append(req)
        assert req.method == 'GET'
        assert req.url.host == 'avax-mainnet.g.alchemy.com'
        assert req.url.path.endswith('/getNFTsForOwner')
        assert 'excludeFilters' not in str(req.url)
        assert req.url.params['withMetadata'] == 'true'
        assert req.url.params['tokenUriTimeoutInMs'] == '0'
        return httpx.Response(200, json={'ownedNfts':[
            {'contract':{'address':NFT,'tokenType':'ERC721'}, 'tokenId':'0x05', 'balance':'1'},
            {'contract':{'address':TOKEN,'tokenType':'ERC1155'}, 'tokenId':'23','balance':'7'},
            {'contract':{'address':TOKEN,'tokenType':'ERC1155'}, 'tokenId':'24','balance':'0'},
            {'contract':{'address':NFT,'tokenType':'ERC721'}, 'tokenId':'bad'},
        ]})
    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            result = await ai.alchemy_nft_index(c,WALLET,'avalanche','https://snowtrace.io')
            assert result[1] is True and result.pages_fetched == 1
            assert len(result[0]) == 2
            assert {i['standard'] for i in result[0]} == {'ERC-721','ERC-1155'}
            assert result[0][0]['token_id'] == '5'
            assert result[0][0]['usd_value'] is None
            assert result[0][0]['verification_status'] == 'INDEXER_REPORTED_NOT_ONCHAIN_RECHECKED'
    asyncio.run(check())
    assert len(calls) == 1


def test_nft_pagination_ledger(monkeypatch):
    enable(monkeypatch)
    calls=[]
    def handler(req):
        cursor=req.url.params.get('pageKey')
        calls.append(cursor)
        if not cursor:
            return httpx.Response(200,json={'ownedNfts':[{'contract':{'address':NFT,'tokenType':'ERC721'},'tokenId':'1'}], 'pageKey':'NEXT'})
        assert cursor=='NEXT'
        return httpx.Response(200,json={'ownedNfts':[{'contract':{'address':NFT,'tokenType':'ERC721'},'tokenId':'2'}]})
    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            p=await ai.alchemy_nft_index(c,WALLET,'base','https://basescan.org',max_pages=1)
            assert p[1] is False and p.next_page_params=={'pageKey':'NEXT'}
            follow=await main.continue_asset_inventory(c,WALLET,'base','alchemy-nft',{'pageKey':'NEXT'})
            assert follow['source']=='alchemy-nft'
            assert follow['nft_assets'][0]['token_id']=='2'
            assert follow['tokens']==[] and follow['global_completeness']=='NOT_ESTABLISHED'
            assert follow['balance_scope']=='NFT_INDEXER_ONLY_NOT_ONCHAIN_RECHECKED'
            assert follow['revoke_enabled'] is False
    asyncio.run(check())
    assert calls==[None,'NEXT']


def test_nft_bad_cursor_and_host_rejected(monkeypatch):
    enable(monkeypatch)
    with pytest.raises(ValueError):
        ai.parse_alchemy_nft({},'') if False else ai.alchemy_url('untrusted')
    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'ownedNfts':[]}))) as c:
            with pytest.raises(ValueError):
                await main.continue_asset_inventory(c,WALLET,'base','alchemy-nft',{'pageKey':'NEXT','url':'https://evil.example'})
            with pytest.raises(ValueError):
                await ai.alchemy_nft_page(c,WALLET,'base','https://basescan.org',page_key='\n')
    asyncio.run(check())


def test_nft_source_page_error_fail_closed(monkeypatch):
    enable(monkeypatch)
    i=0
    def handler(req):
        nonlocal i
        i+=1
        if i==1:
            return httpx.Response(200,json={'ownedNfts':[{'contract':{'address':NFT,'tokenType':'ERC721'},'tokenId':'1'}],'pageKey':'TWO'})
        return httpx.Response(403)
    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            p=await ai.alchemy_nft_index(c,WALLET,'ethereum','https://etherscan.io',max_pages=2)
            assert p[1] is False and len(p[0])==1
            assert p.next_page_params=={'pageKey':'TWO'}
            assert p.truncated_reason.startswith('PAGE_ERROR:')
    asyncio.run(check())


def test_nft_pinned_ownerof_and_1155_balance(monkeypatch):
    enable(monkeypatch)
    monkeypatch.setenv('INDEXER_BSC','')
    # A synthetic full chain scan with two NFTs; no actual outbound calls.
    async def rpc(client,url,method,params):
        if method=='eth_chainId': return hex(56)
        if method=='eth_blockNumber': return hex(123)
        if method=='eth_getBalance': return hex(0)
        if method=='eth_getCode': return '0x'
        if method=='eth_call':
            data=params[0]['data']
            if data.startswith('0x6352211e'):
                assert params[1]==hex(123)
                return '0x'+WALLET[2:].zfill(64)
            if data.startswith('0x00fdd58e'):
                assert params[1]==hex(123)
                return hex(7)
        raise AssertionError(method)
    async def alchemy_nfts(*args,**kwargs):
        return ai.AlchemyPages([
            {'contract':NFT,'standard':'ERC-721','token_id':'1','balance':'1','symbol':'NFT','name':'One','source':'alchemy-nft-api','usd_value':None},
            {'contract':NFT,'standard':'ERC-1155','token_id':'2','balance':'7','symbol':'NFT','name':'Many','source':'alchemy-nft-api','usd_value':None},
        ], True, None, 1)
    async def empty_pages(*args,**kwargs):
        return ai.AlchemyPages([],True,None,1)
    async def price(*args,**kwargs): return None,'no_quote'
    async def valuation(*args,**kwargs): return [],{'balance_verification_failures':0,'price_service':'no_quote','candidates_not_checked':0}
    async def fetch_logs(*args,**kwargs):return [],{'status':'none'}
    async def permit(*args,**kwargs):return [],{'status':'none'}
    async def check_allow(*args,**kwargs):return None
    monkeypatch.setattr(main,'rpc',rpc)
    monkeypatch.setattr(main,'alchemy_nft_index',alchemy_nfts)
    monkeypatch.setattr(main,'alchemy_token_index',empty_pages)
    monkeypatch.setattr(main,'native_usd_quote',price)
    monkeypatch.setattr(main,'reconcile_assets',valuation)
    monkeypatch.setattr(main,'fetch_rpc_logs',fetch_logs)
    monkeypatch.setattr(main,'scan_permit2',permit)
    monkeypatch.setattr(main,'check_candidate',check_allow)
    result=asyncio.run(main.scan_chain(None,'bsc',main.CHAINS['bsc'],WALLET))
    assert len(result['nft_assets'])==2
    assert all(n['verification_status']=='ONCHAIN_HOLDING_VERIFIED_AT_BLOCK' for n in result['nft_assets'])
    assert result['coverage']['nft_rpc_verification']['verified_holding']==2
    assert result['nft_assets'][1]['balance']=='7'
    assert all(n['usd_value'] is None for n in result['nft_assets'])


def test_ui_alchemy_next_page_clickable_and_no_price_trust():
    script=(ROOT/'docs/app.js').read_text()
    assert "'alchemy','alchemy-nft'].includes(x.name)" in script
    assert "'alchemy','alchemy-nft'].includes(source)" in script
    assert "balance_verification:'not_checked_continuation'" in script
    assert "usd_value:null,trusted_usd_eligible:false" in script
    assert "status:nftStatus" in script
    assert "disputed?'0 — disputed indexer report'" in script
    assert "window.GUARDIAN_REQUIRED_RELEASE_ID = 'V32_PUBLIC_BETA_RC2_4ef0cf3';" in (ROOT/'docs/config.js').read_text()
    assert (ROOT/'backend/release_id.txt').read_text().strip() == 'V32_PUBLIC_BETA_RC2_4ef0cf3'


def test_public_nft_is_not_auto_valued():
    import inventory_sources
    c={'chain':'avalanche','chain_id':43114,'native_status':'unverified',
       'symbol':'AVAX','tokens':[],'nft_assets':[{'contract':NFT,'standard':'ERC-721','token_id':'1','balance':'1','source':'alchemy-nft-api',
                         'verification_status':'ONCHAIN_HOLDING_VERIFIED_AT_BLOCK','usd_value':'999'}], 'coverage':{}}
    report=inventory_sources.asset_register([c])
    assert report['assets'][0]['verification']=='VERIFIED'
    assert report['assets'][0]['value_usd'] is None
