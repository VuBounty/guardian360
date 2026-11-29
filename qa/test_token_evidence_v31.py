"""Contract-identity safety boundaries for optional v3.1 token enrichment."""
import asyncio
from types import SimpleNamespace
from unittest.mock import patch

from token_evidence_v31 import enrich_tokens, _flags_from_goplus, _dex_pairs, _decimal

ETH = '0x' + '1' * 40
OTHER = '0x' + '2' * 40


class Response:
    def __init__(self, payload): self.payload = payload
    def raise_for_status(self): pass
    def json(self): return self.payload


class Client:
    def __init__(self, *, fail=False): self.fail = fail; self.calls=[]
    async def get(self, url, **kw):
        self.calls.append(('GET', url, kw.get('params')))
        if self.fail: raise RuntimeError('upstream unavailable')
        if 'dexscreener' in url:
            return Response([
                {'chainId': 'ethereum', 'baseToken': {'address': ETH},
                 'priceUsd': '0.0004925', 'liquidity': {'usd': 200000},
                 'txns': {'h24': {'buys': 10, 'sells': 8}},
                 'dexId': 'uniswap', 'pairAddress': OTHER},
                {'chainId': 'ethereum', 'baseToken': {'address': OTHER},
                 'quoteToken': {'address': ETH}, 'priceUsd': '999999',
                 'liquidity': {'usd': 9000000}, 'txns': {'h24': {'buys': 99}},
                 'dexId': 'other'},
            ])
        if 'goplus' in url:
            return Response({'result': {ETH: {'is_honeypot': '1', 'is_mintable': '0'},
                                        OTHER: {'is_blacklisted': '0'}}})
        raise AssertionError(url)
    async def post(self, url, **kw):
        self.calls.append(('POST', url, kw.get('json')))
        return Response({'result': {'symbol': 'GEC', 'name': 'Green Example Coin'}})


def run(coro): return asyncio.run(coro)


def subject(contract=ETH):
    return {'contract': contract, 'symbol': 'UNKNOWN', 'name': 'Token',
            'raw_balance': '10000', 'balance': '0.00001', 'balance_verification': 'verified',
            'usd_value': None, 'usd_price': None, 'trusted_usd_eligible': False}


def test_contract_metadata_and_dex_are_separate_from_portfolio_value(monkeypatch):
    monkeypatch.setenv('G360_TOKEN_EVIDENCE_ENABLE', 'true')
    c=Client()
    with patch('token_evidence_v31.alchemy_enabled', return_value=True), \
         patch('token_evidence_v31.alchemy_url', return_value='https://eth-mainnet.g.alchemy.com/v2/test'):
        data, state = run(enrich_tokens(c, 'ethereum', [subject()]))
    t=data[0]
    assert t['symbol']=='GEC' and t['metadata_source']=='alchemy_contract_metadata'
    assert t['dex_market']['price_usd']=='0.0004925'
    assert t['security_signals']==['HONEYPOT_SIGNAL']
    assert t['risk_assessment']['priority']=='ELEVATED'
    assert t['usd_value'] is None and t['usd_price'] is None
    assert t['trusted_usd_eligible'] is False
    assert state['dex_observed']==1 and state['risks_flagged']==1


def test_cross_chain_fake_dex_pairs_never_substitute_price():
    c=Client()
    result=run(_dex_pairs(c, 'ethereum', [ETH]))
    assert result[ETH]['price_usd']=='0.0004925'
    assert result[ETH]['price_usd']!='999999'


def test_missing_upstream_never_claims_safe_or_zero(monkeypatch):
    monkeypatch.setenv('G360_TOKEN_EVIDENCE_ENABLE', 'true')
    with patch('token_evidence_v31.alchemy_enabled', return_value=False):
        data, status=run(enrich_tokens(Client(fail=True), 'ethereum', [subject()]))
    assert data[0]['risk_screening_status']=='NOT_ASSESSED_PROVIDER_OR_BUDGET'
    assert data[0]['security_signals']==[]
    assert data[0]['usd_value'] is None
    assert status['risk_provider_responded']==0


def test_disabled_feature_leaves_tokens_unchanged(monkeypatch):
    monkeypatch.setenv('G360_TOKEN_EVIDENCE_ENABLE', 'false')
    original=[subject()]
    data, status=run(enrich_tokens(Client(), 'ethereum', original))
    assert data == original and status['state']=='disabled'


def test_security_flags_distinguish_zero_from_missing():
    assert _flags_from_goplus({'is_honeypot':'0'})==[]
    assert _flags_from_goplus({'is_honeypot':'1', 'fake_token':{'value':1}})==[
        'HONEYPOT_SIGNAL', 'IMPERSONATION_SIGNAL']
    assert _flags_from_goplus({'is_mintable':'1'})==['MINTABLE_CAPABILITY']


def test_negative_or_forged_prices_rejected():
    assert _decimal('NaN') is None
    assert _decimal('-1') is None
    assert _decimal('Infinity') is None


def test_phishing_style_token_name_is_review_only(monkeypatch):
    monkeypatch.setenv('G360_TOKEN_EVIDENCE_ENABLE', 'true')
    token=subject();token['name']='CLAIM at phishing.example.com';token['symbol']='CLM'
    with patch('token_evidence_v31.alchemy_enabled', return_value=False):
        data,_=run(enrich_tokens(Client(fail=True), 'ethereum', [token]))
    assert 'LINK_IN_TOKEN_METADATA_REVIEW' in data[0]['security_signals']
    assert data[0]['risk_assessment']['priority']=='REVIEW'
    assert data[0]['risk_assessment']['verified_safe'] is False
