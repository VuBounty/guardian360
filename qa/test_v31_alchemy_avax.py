"""V3.1 Alchemy/Avalanche deterministic boundaries; no real credentials/network calls."""
import asyncio
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
import main
import public_api
import alchemy_inventory_v31 as ai

WALLET = '0x' + 'a' * 40
T1 = '0x' + '1' * 40
T2 = '0x' + '2' * 40


def _enabled(monkeypatch):
    monkeypatch.setenv('ALCHEMY_API_KEY', 'SAFE_TEST_KEY')
    monkeypatch.setenv('G360_ALCHEMY_INVENTORY_ENABLE', 'true')
    monkeypatch.delenv('G360_ALCHEMY_TOKEN_CHAINS', raising=False)


def test_five_chains_and_avalanche_on_public_api(monkeypatch):
    assert len(main.CHAINS) == 5
    assert main.CHAINS['avalanche']['id'] == 43114
    assert main.CHAINS['avalanche']['symbol'] == 'AVAX'
    assert main.CHAINS['avalanche']['indexer'] == ''  # never assume Blockscout support
    assert main.KNOWN_TOKENS['avalanche'] == []
    assert len(main.ScanRequest(address=WALLET,chains=list(main.CHAINS)).chains) == 5
    assert 'avalanche' in [c['key'] for c in public_api.public_chains()['chains']]
    assert 'avalanche' in public_api.InventoryContinuation.model_fields['chain'].annotation.__args__
    assert len({r.path for r in public_api.app.routes}) == 4
    monkeypatch.setenv('GUARDIAN_PUBLIC_ENABLE_SCAN', 'false')
    assert TestClient(public_api.app).post('/api/scan',json={'address':WALLET}).status_code == 503


def test_alchemy_disabled_unless_explicitly_opted_in(monkeypatch):
    monkeypatch.setenv('ALCHEMY_API_KEY', 'SAFE_TEST_KEY')
    monkeypatch.delenv('G360_ALCHEMY_INVENTORY_ENABLE', raising=False)
    assert not ai.alchemy_enabled('ethereum')
    monkeypatch.setenv('G360_ALCHEMY_INVENTORY_ENABLE', 'true')
    monkeypatch.setenv('G360_ALCHEMY_TOKEN_CHAINS', 'base,avalanche')
    assert ai.alchemy_enabled('base')
    assert ai.alchemy_enabled('avalanche')
    assert not ai.alchemy_enabled('ethereum')
    assert not ai.alchemy_enabled('unknown')
    monkeypatch.setenv('ALCHEMY_API_KEY', 'bad/key?')
    assert not ai.alchemy_enabled('base')


def test_alchemy_token_page_parses_raw_unsigned_and_retains_unpriced(monkeypatch):
    _enabled(monkeypatch)
    seen = []
    async def run():
        def responder(req):
            seen.append(req)
            assert req.url.host == 'avax-mainnet.g.alchemy.com'
            d = __import__('json').loads(req.content)
            assert d['method'] == 'alchemy_getTokenBalances'
            assert d['params'][1] == 'erc20'
            assert d['params'][2]['maxCount'] == 100
            return httpx.Response(200, json={'jsonrpc':'2.0','id':1,'result':{
              'tokenBalances': [
                {'contractAddress':T1,'tokenBalance':'0x10'},
                {'contractAddress':T2,'tokenBalance':'0x0'},
                {'contractAddress':'0x123','tokenBalance':'0x1'},
                {'contractAddress':T2,'tokenBalance':None},
              ]}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder)) as client:
            result = await ai.alchemy_token_index(client,WALLET,'avalanche','https://snowtrace.io')
            assert result[1] is True and result.next_page_params is None
            assert len(result[0]) == 1
            t = result[0][0]
            assert t['contract'] == T1 and t['raw_balance'] == '16'
            assert t['decimals'] is None and t['usd_value'] is None
            assert t['source'] == 'alchemy-token-api'
    asyncio.run(run())
    assert len(seen) == 1


def test_alchemy_pagination_preserves_all_candidates(monkeypatch):
    _enabled(monkeypatch)
    calls = []
    async def run():
        def responder(req):
            d = __import__('json').loads(req.content)
            cursor = d['params'][2].get('pageKey')
            calls.append(cursor)
            if cursor is None:
                return httpx.Response(200,json={'result':{'tokenBalances':[
                    {'contractAddress':T1,'tokenBalance':'0x9'}], 'pageKey':'NEXT'}})
            assert cursor == 'NEXT'
            return httpx.Response(200,json={'result':{'tokenBalances':[
                {'contractAddress':T2,'tokenBalance':'0x4'}]}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder)) as client:
            result = await ai.alchemy_token_index(client,WALLET,'bsc','https://bscscan.com',max_pages=2)
            assert result[1] is True
            assert result.pages_fetched == 2
            assert {t['contract'] for t in result[0]} == {T1,T2}
    asyncio.run(run())
    assert calls == [None,'NEXT']


def test_alchemy_page_budget_exposes_cursor(monkeypatch):
    _enabled(monkeypatch)
    async def run():
        def responder(req):
            return httpx.Response(200,json={'result':{'tokenBalances':[
                {'contractAddress':T1,'tokenBalance':'0x8'}], 'pageKey':'NEXT'}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder)) as client:
            result = await ai.alchemy_token_index(client,WALLET,'ethereum','https://etherscan.io',max_pages=1)
            assert result[1] is False and result.next_page_params == {'pageKey':'NEXT'}
            assert result.truncated_reason == 'PAGE_BUDGET'
            # Continuation explicitly requires read-only, unverified values.
            payload = await main.continue_asset_inventory(client,WALLET,'ethereum','alchemy',{'pageKey':'A'})
            assert payload['global_completeness'] == 'NOT_ESTABLISHED'
            assert payload['revoke_enabled'] is False
            assert payload['tokens'][0]['usd_value'] is None
            assert payload['tokens'][0]['balance_verification'] == 'not_checked_continuation'
            assert payload['source'] == 'alchemy'
    asyncio.run(run())


def test_page_failure_preserves_prior_observations(monkeypatch):
    _enabled(monkeypatch)
    async def run():
        calls = 0
        def responder(req):
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(200,json={'result':{'tokenBalances':[
                    {'contractAddress':T1,'tokenBalance':'0x3'}], 'pageKey':'NEXT'}})
            return httpx.Response(429)
        async with httpx.AsyncClient(transport=httpx.MockTransport(responder)) as client:
            result = await ai.alchemy_token_index(client,WALLET,'base','https://basescan.org')
            assert result[1] is False
            assert len(result[0]) == 1
            assert result.next_page_params == {'pageKey':'NEXT'}
            assert result.truncated_reason == 'PAGE_ERROR:HTTPStatusError'
    asyncio.run(run())


def test_unknown_cursor_and_response_fail_closed(monkeypatch):
    _enabled(monkeypatch)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda req: httpx.Response(200,json={'result':{'tokenBalances':[],'pageKey':'BROKEN'}}))) as client:
            with pytest.raises(ValueError):
                await main.continue_asset_inventory(client,WALLET,'base','alchemy',{'host':'evil.test'})
            result = await ai.alchemy_token_index(client,WALLET,'base','https://basescan.org',max_pages=3)
            assert result[1] is False
            assert result.truncated_reason == 'CURSOR_LOOP'
            assert result.pages_fetched == 2
    asyncio.run(run())


def test_no_wallet_key_or_usd_assumed_from_provider(monkeypatch):
    _enabled(monkeypatch)
    assert ai.alchemy_url('avalanche').startswith('https://avax-mainnet.g.alchemy.com/v2/')
    with pytest.raises(ValueError):
        ai.alchemy_url('not-a-network')
    from inventory_sources import union_token_candidates, inventory_status
    rows, stats = union_token_candidates([ai.parse_alchemy_token(
        {'contractAddress':T1,'tokenBalance':'0xf'}, 'https://snowtrace.io')])
    assert len(rows) == 1 and rows[0]['usd_value'] is None
    assert stats['unique_contracts'] == 1
    assert inventory_status([{'name':'alchemy','state':'exhausted','global_completeness':False}]) == 'SOURCE_PAGES_EXHAUSTED_NOT_GLOBAL'


def test_rpc_fallback_is_operator_opt_in(monkeypatch):
    _enabled(monkeypatch)
    url = 'https://api.avax.network/ext/bc/C/rpc'
    assert ai.alchemy_rpc_url('avalanche',url) == url
    monkeypatch.setenv('G360_ALCHEMY_RPC_ENABLE','true')
    assert ai.alchemy_rpc_url('avalanche',url).startswith('https://avax-mainnet.g.alchemy.com/v2/')


def test_actual_scan_chain_uses_alchemy_when_blockscout_fails(monkeypatch):
    _enabled(monkeypatch)
    monkeypatch.delenv('INDEXER_AVALANCHE', raising=False)
    async def fake_rpc(client, url, method, params):
        return {'eth_chainId':hex(43114), 'eth_blockNumber':hex(123456),
                'eth_getBalance':hex(10**18), 'eth_getCode':'0x'}[method]
    async def fake_alchemy(client,wallet,chain,explorer,**kwargs):
        assert chain == 'avalanche'
        return ai.AlchemyPages([ai.parse_alchemy_token(
            {'contractAddress':T1,'tokenBalance':'0x9'},explorer)],True,None,1)
    async def fake_assets(client,rpc_call,rpc_url,wallet,chain,block,tokens,known,explorer):
        assert chain == 'avalanche' and len(tokens) == 1 and not known
        return ([{**tokens[0], 'balance_verification':'verified', 'raw_balance':'9',
                  'balance':'9','decimals':0,'usd_value':None,'trusted_usd_eligible':False}],
                {'balance_verification_failures':0,'price_service':'not_available','verified_positive_balances':1})
    async def fake_native(*args):
        return None,'not_available'
    async def fake_logs(*args):
        return [],{'status':'not_checked'}
    async def fake_permit(*args):
        return [],{'status':'not_checked'}
    monkeypatch.setattr(main,'rpc',fake_rpc)
    monkeypatch.setattr(main,'alchemy_token_index',fake_alchemy)
    monkeypatch.setattr(main,'reconcile_assets',fake_assets)
    monkeypatch.setattr(main,'native_usd_quote',fake_native)
    monkeypatch.setattr(main,'fetch_rpc_logs',fake_logs)
    monkeypatch.setattr(main,'scan_permit2',fake_permit)
    result = asyncio.run(main.scan_chain(None,'avalanche',main.CHAINS['avalanche'],WALLET))
    assert result['native_status'] == 'verified'
    assert len(result['tokens']) == 1 and result['tokens'][0]['usd_value'] is None
    assert result['coverage']['inventory_status'] == 'PARTIAL_SOURCE_COVERAGE'
    assert any(s['name']=='alchemy' and s['state']=='exhausted' for s in result['coverage']['inventory_sources'])
    assert result['coverage']['inventory_claim'] == 'SOURCE_BOUNDED; NEVER GLOBAL_COMPLETE'


def test_alchemy_preserves_unverified_candidates_when_rpc_fails(monkeypatch):
    _enabled(monkeypatch)
    async def no_rpc(*args):
        raise httpx.TimeoutException('RPC offline')
    async def fake_alchemy(client,wallet,chain,explorer,**kwargs):
        return ai.AlchemyPages([ai.parse_alchemy_token(
            {'contractAddress':T1,'tokenBalance':'0x99'},explorer)],True,None,1)
    monkeypatch.setattr(main,'rpc',no_rpc)
    monkeypatch.setattr(main,'alchemy_token_index',fake_alchemy)
    result = asyncio.run(main.scan_chain(None,'avalanche',main.CHAINS['avalanche'],WALLET))
    assert result['native_status']=='unverified'
    assert len(result['tokens'])==1
    assert result['tokens'][0]['usd_value'] is None
    assert result['tokens'][0]['trusted_usd_eligible'] is False
    assert result['tokens'][0]['balance_verification'] == 'not_checked_continuation'
    assert result['coverage']['inventory_claim']=='INDEXER_ONLY_RPC_UNAVAILABLE_NOT_GLOBAL_COMPLETE'
