"""Regression: bounded transient retry must never hide permanent auth failures."""
import asyncio
import importlib.util
import sys
from pathlib import Path

import httpx
import pytest

from alchemy_inventory_v31 import alchemy_token_page

WALLET = '0x' + '1' * 40
CONTRACT = '0x' + '2' * 40
EXPLORER = 'https://etherscan.io'


def _run_with_statuses(monkeypatch, statuses):
    monkeypatch.setenv('ALCHEMY_API_KEY', 'OFFLINE_KEY_123')
    seen = []
    async def perform():
        def handler(request):
            seen.append(request)
            status = statuses[len(seen)-1]
            if status == 200:
                return httpx.Response(200, json={'result': {'tokenBalances': [
                    {'contractAddress': CONTRACT, 'tokenBalance': '0xa'}], 'pageKey': None}})
            return httpx.Response(status, json={'error': {'code': status}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await alchemy_token_page(client, WALLET, 'ethereum', EXPLORER)
    return perform, seen


def test_transient_429_then_200(monkeypatch):
    perform, seen = _run_with_statuses(monkeypatch, [429, 200])
    items, cursor = asyncio.run(perform())
    assert len(seen) == 2
    assert len(items) == 1 and cursor is None
    assert items[0]['balance_verification'] == 'indexer_unverified'
    assert items[0]['usd_value'] is None


def test_permanent_403_never_retried(monkeypatch):
    perform, seen = _run_with_statuses(monkeypatch, [403])
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(perform())
    assert len(seen) == 1


def test_transient_exhausted_429_stops_after_two(monkeypatch):
    perform, seen = _run_with_statuses(monkeypatch, [429, 429])
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(perform())
    assert len(seen) == 2


def test_failed_first_page_no_false_exhaustion(monkeypatch):
    monkeypatch.setenv('ALCHEMY_API_KEY','OFFLINE_KEY_123')
    monkeypatch.setenv('G360_ALCHEMY_INVENTORY_ENABLE','true')
    from alchemy_inventory_v31 import alchemy_token_index
    calls=[]
    async def run():
        def handler(req):
            calls.append(req)
            return httpx.Response(503, json={'error':'busy'})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await alchemy_token_index(c,WALLET,'ethereum',EXPLORER, max_pages=2)
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(run())
    assert len(calls)==2


def test_safe_error_metadata_only():
    # Validate safe allowlist in the actual Step19 UI report summarizer.
    path=Path(__file__).with_name('live_e2e_v31.py')
    spec=importlib.util.spec_from_file_location('test_step19_safe', path)
    mod=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=mod
    spec.loader.exec_module(mod)
    base={'chain':'ethereum','chain_id':1,'native_status':'verified','tokens':[],
          'coverage':{'inventory_sources':[{'name':'alchemy','state':'unavailable',
            'reason':'UPSTREAM_HTTP_429'}]}}
    row=mod.safe_summary(base)
    assert row['alchemy_error_code']=='UPSTREAM_HTTP_429'
    base['coverage']['inventory_sources'][0]['reason']='https://keysecret.g.alchemy.com/private'
    row=mod.safe_summary(base)
    assert row['alchemy_error_code']=='UPSTREAM_UNCLASSIFIED'
    assert 'keysecret' not in str(row)
