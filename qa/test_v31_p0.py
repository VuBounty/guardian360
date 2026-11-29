"""V3.1 P0 regressions: RPC failure must not delete discoverable assets.

All fixtures are synthetic, no assertion is a live-chain attestation.
"""
import asyncio
import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import main
import public_api
from intelligence_v31 import build_assessment

W='0x'+'a'*40
TOKEN='0x'+'b'*40
NFT='0x'+'c'*40


def _fake_page(rows, complete=True):
    return main.IndexerPages(rows,complete,None,1,None)


def _fake_rpc_down(monkeypatch):
    async def rpc(*args,**kwargs):
        raise OSError('RPC provider unavailable')
    monkeypatch.setattr(main,'rpc',rpc)
    monkeypatch.setenv('INDEXER_BASE','https://indexer.example/api/v2')
    monkeypatch.delenv('MORALIS_API_KEY',raising=False)


def test_rpc_failure_keeps_unpriced_spam_and_nft(monkeypatch):
    _fake_rpc_down(monkeypatch)
    async def indexer_pages(client,base,path,limit,params=None):
        if path.endswith('/nft'):
            return _fake_page([{'token':{'type':'ERC-721','address_hash':NFT,'symbol':'NFT'},'id':'100'}])
        assert params=={'type':'ERC-20'}
        return _fake_page([{'token':{'type':'ERC-20','address_hash':TOKEN,
                        'symbol':'USDT','decimals':18,'reputation':'spam',
                        'exchange_rate':'9999999'}, 'value':str(10**18)}])
    async def indexer_get(client,base,path):
        assert path.endswith('/token-balances')
        return []
    monkeypatch.setattr(main,'indexer_pages',indexer_pages)
    monkeypatch.setattr(main,'indexer_get',indexer_get)
    result=asyncio.run(main.scan_chain(None,'base',main.CHAINS['base'],W))
    assert result['native_status'] == 'unverified'
    assert result['block'] is None and result['error']
    assert len(result['tokens'])==1
    token=result['tokens'][0]
    assert token['raw_balance']==str(10**18)
    assert token['usd_value'] is None and not token['trusted_usd_eligible']
    assert token['balance_verification']=='not_checked_continuation'
    assert 'POTENTIAL_SPAM' in token['risk_labels']
    assert len(result['nft_assets'])==1
    assert result['approvals']==[]
    assert result['coverage']['inventory_status']=='PARTIAL_SOURCE_COVERAGE'
    assert 'NOT_CHECKED' in result['coverage']['approvals_completeness']


def test_rpc_failure_with_no_indexer_is_not_false_empty_wallet(monkeypatch):
    _fake_rpc_down(monkeypatch)
    monkeypatch.setenv('INDEXER_BASE','')
    async def forbidden(*args,**kwargs):
        raise AssertionError('should not access a missing indexer')
    monkeypatch.setattr(main,'indexer_pages',forbidden)
    monkeypatch.setattr(main,'indexer_get',forbidden)
    r=asyncio.run(main.scan_chain(None,'base',main.CHAINS['base'],W))
    assert r['coverage']['inventory_status']=='SOURCE_UNAVAILABLE'
    assert r['coverage']['inventory_claim']=='INDEXER_ONLY_RPC_UNAVAILABLE_NOT_GLOBAL_COMPLETE'
    assert r['tokens']==[] and r['coverage']['asset_valuation']['trusted_usd_total'] is None


def test_indexer_source_error_does_not_cancel_other_provider(monkeypatch):
    _fake_rpc_down(monkeypatch)
    async def pages(client,base,path,limit,params=None):
        raise RuntimeError('indexer timeout')
    async def balances(client,base,path):
        raise RuntimeError('indexer timeout')
    async def moralis(client,wallet,chain,explorer):
        return main.IndexerPages([{'contract':TOKEN,'raw_balance':'9','symbol':'ALT',
                                   'source':'moralis-indexer'}],True,None,1)
    monkeypatch.setattr(main,'indexer_pages',pages)
    monkeypatch.setattr(main,'indexer_get',balances)
    monkeypatch.setattr(main,'moralis_token_index',moralis)
    monkeypatch.setenv('MORALIS_API_KEY','test-only-not-production')
    r=asyncio.run(main.scan_chain(None,'base',main.CHAINS['base'],W))
    assert len(r['tokens'])==1
    assert r['coverage']['inventory_status']=='PARTIAL_SOURCE_COVERAGE'
    assert any(x['name']=='moralis' and x['state']=='exhausted' for x in r['coverage']['inventory_sources'])
    assert r['tokens'][0]['usd_value'] is None


def test_wrong_rpc_chain_id_does_not_claim_indexer_fallback(monkeypatch):
    async def wrong_rpc(client,url,method,params):
        return {'eth_chainId':hex(1),'eth_blockNumber':hex(20)}[method]
    async def forbidden(*args,**kwargs):
        raise AssertionError('must fail closed on wrong chain ID')
    monkeypatch.setattr(main,'rpc',wrong_rpc)
    monkeypatch.setattr(main,'indexer_pages',forbidden)
    r=asyncio.run(main.scan_chain(None,'base',main.CHAINS['base'],W))
    assert r['coverage']['inventory_status']=='CHAIN_ID_MISMATCH_STOPPED'
    assert not r['tokens']


def _report(status='NOT_VERIFIED', conflict=False, valued=None):
    return {'timestamp':10,'chains':[{'chain':'ethereum','chain_id':1,'block':100,
            'coverage':{'inventory_status':'PARTIAL_SOURCE_COVERAGE',
                        'rpc':'live_head_checked','inventory_sources':[{'state':'partial'}],
                        'approvals_completeness':'partial'}}],
        'asset_register':{'assets':[{'id':'1:ERC20:'+TOKEN,'chain':'ethereum',
               'chain_id':1,'standard':'ERC20','contract':TOKEN,
               'verification':status,'provider_balance_conflict':conflict,
               'category':'suspected_spam','value_usd':valued,
               'source':['indexer-a','indexer-b']}]}}


def test_evidence_has_all_twelve_independent_dimensions():
    a=build_assessment(_report())
    row=a['asset_assessments'][0]
    assert all('E%02d_'%i in k for i in range(1,13) for k in [next(x for x in row if x.startswith('E%02d_'%i))])
    assert row['E02_verification_status']=='INDEXER_REPORTED_OR_RPC_UNAVAILABLE'
    assert row['E08_execution_status']=='NO_TRANSACTION_OR_SIMULATION_PERFORMED'
    assert row['E09_confidence']=='LOW_UNVERIFIED'
    assert row['priced_usd_partial'] is None
    assert a['financial_claims']['recoverable_value']=='UNKNOWN'
    assert a['model_routing']['implemented'] is False


def test_conflicting_indexers_do_not_override_verified_rpc_value():
    a=build_assessment(_report('VERIFIED',True,'10.50'))
    row=a['asset_assessments'][0]
    assert row['E06_evidence_consistency']=='CONFLICTING'
    assert row['E02_verification_status']=='VERIFIED_ONCHAIN_BALANCE_AT_BLOCK'
    assert row['priced_usd_partial']=='10.50'
    assert a['financial_claims']['recoverable_value']=='UNKNOWN'
    assert a['user_summary']['safety_verdict']=='NOT_PROVIDED'


@pytest.mark.parametrize('quote',['NaN','Infinity','-10','broken',None])
def test_false_or_nonfinite_valuation_excluded(quote):
    row=build_assessment(_report('VERIFIED',False,quote))['asset_assessments'][0]
    assert row['priced_usd_partial'] is None


def test_missing_source_never_becomes_global_complete():
    a=build_assessment({'chains':[{'chain':'bsc','coverage':{'inventory_status':'SOURCE_UNAVAILABLE'}}],
                        'asset_register':{'assets':[]}})
    assert a['scope']['global_discovery_complete'] is False
    assert a['user_summary']['zero_approvals_means_safe'] is False
    assert a['measured_counts']['observed_asset_records']==0


def test_api_headers_prevent_caching_portfolio_data():
    response=TestClient(public_api.app).get('/api/health')
    assert response.status_code==200
    assert response.headers['cache-control'].startswith('no-store')
    assert response.headers['referrer-policy']=='no-referrer'
    assert response.headers['x-content-type-options']=='nosniff'


def test_public_api_excludes_transaction_routes():
    paths={r.path for r in public_api.app.routes}
    assert paths=={'/api/health','/api/chains','/api/scan','/api/inventory/continue'}



def test_public_diagnostics_do_not_echo_secret_bearing_urls():
    import httpx
    secret='MY_PRIVATE_PROVIDER_KEY_TEST_ONLY'
    url='https://provider.example/rpc/'+secret+'?api_key='+secret
    response=httpx.Response(401,request=httpx.Request('GET',url))
    exc=httpx.HTTPStatusError('401 from '+url,request=response.request,response=response)
    assert main.short_error(exc)=='UPSTREAM_HTTP_401'
    assert secret not in main.short_error(exc)
    assert secret not in main.short_error(RuntimeError('failure at '+url))
    assert secret not in main.short_error(OSError('failure at '+url))
