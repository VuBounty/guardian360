"""GUARDIAN 360 V3.1: opt-in Blockscout Pro provider boundary.

Synthetic tests; do NOT assert any paid/free chain entitlements.
"""
import asyncio
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
import main


def test_no_key_does_not_change_existing_provider_defaults(monkeypatch):
    monkeypatch.delenv('BLOCKSCOUT_PRO_API_KEY', raising=False)
    monkeypatch.delenv('INDEXER_BSC', raising=False)
    assert main.choose_inventory_indexer('bsc', main.CHAINS['bsc']) == main.CHAINS['bsc']['indexer']


def test_opt_in_pro_per_chain_and_base_excluded_by_default(monkeypatch):
    monkeypatch.setenv('BLOCKSCOUT_PRO_API_KEY', 'proapi_TEST_NOT_REAL')
    for chain in main.CHAINS:
        monkeypatch.delenv('INDEXER_' + chain.upper(), raising=False)
    monkeypatch.delenv('G360_BLOCKSCOUT_PRO_CHAINS', raising=False)
    assert main.choose_inventory_indexer('bsc', main.CHAINS['bsc']) == main.CHAINS['bsc']['indexer']
    assert main.choose_inventory_indexer('arbitrum', main.CHAINS['arbitrum']) == 'https://api.blockscout.com/42161/api/v2'
    assert main.choose_inventory_indexer('ethereum', main.CHAINS['ethereum']) == 'https://api.blockscout.com/1/api/v2'
    assert main.choose_inventory_indexer('base', main.CHAINS['base']) == main.CHAINS['base']['indexer']
    monkeypatch.setenv('G360_BLOCKSCOUT_PRO_CHAINS', 'bsc')
    assert main.choose_inventory_indexer('bsc', main.CHAINS['bsc']) == 'https://api.blockscout.com/56/api/v2'
    monkeypatch.setenv('G360_BLOCKSCOUT_PRO_CHAINS', 'base')
    assert main.choose_inventory_indexer('base', main.CHAINS['base']) == 'https://api.blockscout.com/8453/api/v2'


def test_explicit_provider_override_has_priority(monkeypatch):
    monkeypatch.setenv('BLOCKSCOUT_PRO_API_KEY', 'proapi_TEST_NOT_REAL')
    monkeypatch.setenv('INDEXER_BASE', 'https://private.example/api/v2')
    assert main.choose_inventory_indexer('base', main.CHAINS['base']) == 'https://private.example/api/v2'
    monkeypatch.setenv('INDEXER_BSC', '')
    assert main.choose_inventory_indexer('bsc', main.CHAINS['bsc']) == ''


def test_pro_credential_is_attached_only_to_exact_trusted_host(monkeypatch):
    secret = 'proapi_TEST_NOT_REAL'
    monkeypatch.setenv('BLOCKSCOUT_PRO_API_KEY', secret)
    seen = []
    async def run():
        def handler(req):
            seen.append(req)
            return httpx.Response(200, json={'items':[]})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            payload = await main.indexer_get(client, 'https://api.blockscout.com/56/api/v2', '/stats')
            assert payload == {'items':[]}
            assert seen[-1].url.params.get('apikey') == secret
            await main.indexer_get(client, 'https://private.example/api/v2', '/stats')
            assert seen[-1].url.params.get('apikey') is None
            for unsafe_pro in (
                'https://api.blockscout.com:444/56/api/v2',
                'https://api.blockscout.com/9999/api/v2',
                'https://api.blockscout.com/56/api/v2?leak=1',
            ):
                before = len(seen)
                with pytest.raises(RuntimeError):
                    await main.indexer_get(client, unsafe_pro, '/stats')
                assert len(seen) == before
            # A custom indexer host is allowed, but receives no Pro secret.
            await main.indexer_get(client,
                    'https://api.blockscout.com.evil.example/56/api/v2', '/stats')
            assert seen[-1].url.params.get('apikey') is None
            await main.indexer_get(client, 'http://api.blockscout.com/56/api/v2', '/stats')
            assert seen[-1].url.params.get('apikey') is None
    asyncio.run(run())


def test_provider_exception_cannot_expose_api_key(monkeypatch):
    secret='proapi_TEST_NOT_REAL'
    monkeypatch.setenv('BLOCKSCOUT_PRO_API_KEY',secret)
    async def run():
        def handler(request):
            return httpx.Response(403,request=request)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(httpx.HTTPStatusError) as exc:
                await main.indexer_get(client, 'https://api.blockscout.com/42161/api/v2', '/stats')
            public_message = main.short_error(exc.value)
            assert public_message == 'UPSTREAM_HTTP_403'
            assert secret not in public_message
    asyncio.run(run())
