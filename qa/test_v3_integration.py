"""Integration through real scan handler, with explicit stubs; never a live-chain claim."""
import asyncio
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import main

WALLET='0x'+'a'*40

def test_one_address_scans_all_configured_chains_and_adds_v3_evidence(monkeypatch):
    async def fake_chain(client,key,cfg,wallet):
        assert wallet==WALLET
        return {'chain':key,'chain_id':cfg['id'],'block':111,
                'name':cfg['name'],'symbol':cfg['symbol'],
                'native_balance':'0','native_status':'verified','native_usd':None,
                'tokens':[],'nft_assets':[],'approvals':[],
                'sweeper':{'status':'no_pattern_in_sample'},
                'delegation':{'status':'none_detected'},
                'coverage':{'inventory_sources':[{'name':'mock-indexer','state':'unavailable'}]},
                'quality':{'status':'incomplete'}}
    monkeypatch.setattr(main,'scan_chain',fake_chain)
    monkeypatch.setattr(main,'record_aggregate_scan',lambda:None)
    result=asyncio.run(main.scan(main.ScanRequest(address=WALLET)))
    assert len(result['chains'])==5
    assert set(result['requested_chains'])=={'bsc','ethereum','base','arbitrum','avalanche'}
    assert result['intelligence_v3']['global_completeness']=='NOT_ESTABLISHED'
    assert result['intelligence_v3']['simple']['approval_discovery_complete'] is False
    assert result['asset_register']['discovered_assets']==0
    assert result['intelligence_v3']['simple']['headline'].startswith('0 asset record')
    assert 'more assets may exist' in result['intelligence_v3']['simple']['what_this_means']
    assert result['intelligence_v3']['permissions']['wallet_connection'] is False
