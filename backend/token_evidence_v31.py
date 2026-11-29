"""Bounded, read-only, chain+contract token metadata, DEX observation, and risk signals.

A DEX price is only an *indicative pool quote*, NEVER a trusted portfolio value.
Missing security signals do NOT certify safety. Missing market data does NOT mean $0.
One bounded collection of token contracts per chain; no wallet address is transmitted.
"""
from __future__ import annotations

import asyncio
import os
import re
import time
from decimal import Decimal, InvalidOperation

from alchemy_inventory_v31 import alchemy_enabled, alchemy_url
from forensic import classify_token

ADDRESS = re.compile(r'^0x[0-9a-fA-F]{40}$')
CHAIN_IDS = {'ethereum': 1, 'bsc': 56, 'base': 8453, 'arbitrum': 42161, 'avalanche': 43114}
DEX_NAMES = {'ethereum': 'ethereum', 'bsc': 'bsc', 'base': 'base',
             'arbitrum': 'arbitrum', 'avalanche': 'avalanche'}


def _decimal(value):
    try:
        out = Decimal(str(value))
        return out if out.is_finite() and out > 0 and out < Decimal('1e12') else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def _name(value, max_length):
    if not isinstance(value, str):
        return None
    value = ''.join(c for c in value.strip() if ord(c) >= 32 and c not in '\u202e\u202d\u200b')
    return value[:max_length] if value else None


def _is_missing(value):
    return not value or str(value).strip().lower() in ('unknown', 'token', 'unidentified token')


async def _alchemy_meta(client, chain, addresses):
    if not addresses or not alchemy_enabled(chain):
        return {}
    url = alchemy_url(chain)
    semaphore = asyncio.Semaphore(4)

    async def one(contract):
        async with semaphore:
            try:
                resp = await client.post(url, json={'jsonrpc': '2.0', 'id': 1,
                    'method': 'alchemy_getTokenMetadata', 'params': [contract]}, timeout=7)
                resp.raise_for_status()
                data = resp.json().get('result')
                if isinstance(data, dict):
                    return contract, {'symbol': _name(data.get('symbol'), 24),
                                      'name': _name(data.get('name'), 70)}
            except Exception:
                pass
        return contract, {}

    return dict(await asyncio.gather(*(one(c) for c in addresses[:12])))


async def _dex_pairs(client, chain, contracts):
    if not contracts:
        return {}
    try:
        url = ('https://api.dexscreener.com/tokens/v1/' + DEX_NAMES[chain] +
               '/' + ','.join(contracts[:30]))
        response = await client.get(url, timeout=8)
        response.raise_for_status()
        pairs = response.json()
        if not isinstance(pairs, list):
            return {}
        allowed = set(contracts)
        results = {}
        for pair in pairs[:150]:
            if not isinstance(pair, dict) or str(pair.get('chainId')) != DEX_NAMES[chain]:
                continue
            base = pair.get('baseToken') or {}
            if not isinstance(base, dict):
                continue
            address = str(base.get('address') or '').lower()
            if address not in allowed:
                continue  # priceUsd belongs to the BASE token, never infer quote-token USD.
            price = _decimal(pair.get('priceUsd'))
            liquidity = _decimal((pair.get('liquidity') or {}).get('usd'))
            activity = (pair.get('txns') or {}).get('h24') or {}
            try:
                trades = int(activity.get('buys') or 0) + int(activity.get('sells') or 0)
            except (ValueError, TypeError):
                trades = 0
            if price is None or liquidity is None or liquidity < 1000 or trades < 1:
                continue  # no sufficient evidence of an active liquid pool.
            prior = results.get(address)
            if prior and Decimal(prior['liquidity_usd']) >= liquidity:
                continue
            results[address] = {'price_usd': format(price, 'f'),
                                'liquidity_usd': format(liquidity, 'f'),
                                'volume_h24_usd': str((pair.get('volume') or {}).get('h24') or ''),
                                'dex': _name(pair.get('dexId'), 40) or 'unknown_dex',
                                'pair': _name(pair.get('pairAddress'), 90) or '',
                                'source': 'dexscreener_chain_contract_pool',
                                'observed_at': int(time.time()),
                                'kind': 'INDICATIVE_POOL_QUOTE_NOT_EXECUTABLE_PRICE'}
        return results
    except Exception:
        return {}


def _flags_from_goplus(info):
    flags = []
    if not isinstance(info, dict):
        return flags
    # GoPlus uses string '1'/'0'; missing/null is unknown, NOT false.
    def yes(k): return str(info.get(k)) == '1'
    if yes('is_honeypot'):
        flags.append('HONEYPOT_SIGNAL')
    if yes('cannot_sell_all'):
        flags.append('SELL_RESTRICTION_SIGNAL')
    if yes('is_blacklisted'):
        flags.append('BLACKLIST_CAPABILITY')
    fake = info.get('fake_token') or {}
    if isinstance(fake, dict) and str(fake.get('value')) == '1':
        flags.append('IMPERSONATION_SIGNAL')
    if yes('hidden_owner'):
        flags.append('HIDDEN_OWNER_SIGNAL')
    if yes('is_mintable'):
        flags.append('MINTABLE_CAPABILITY')
    if yes('transfer_pausable'):
        flags.append('PAUSABLE_CAPABILITY')
    for field, label in [('buy_tax', 'HIGH_BUY_TAX'), ('sell_tax', 'HIGH_SELL_TAX')]:
        try:
            if Decimal(str(info.get(field))) >= Decimal('0.20'):
                flags.append(label)
        except (ValueError, TypeError, InvalidOperation):
            pass
    return flags


async def _goplus(client, chain, contracts):
    if not contracts:
        return {}
    # GoPlus free unauthenticated API may return only ONE contract even if a
    # comma-separated batch was requested. Query individually and cap requests;
    # never silently mark the rest as checked. Free tier: 30 calls/minute.
    budget = max(0, min(8, int(os.getenv('G360_GOPLUS_MAX_CONTRACTS', '5'))))
    allowed = list(dict.fromkeys(contracts))[:budget]
    semaphore = asyncio.Semaphore(3)
    url = 'https://api.gopluslabs.io/api/v1/token_security/' + str(CHAIN_IDS[chain])

    async def one(contract):
        async with semaphore:
            try:
                response = await client.get(url, params={'contract_addresses': contract}, timeout=7)
                response.raise_for_status()
                data = response.json()
                raw = data.get('result') if isinstance(data, dict) else None
                if not isinstance(raw, dict):
                    return contract, None
                item = raw.get(contract) or raw.get(contract.lower())
                return contract, _flags_from_goplus(item) if isinstance(item, dict) else None
            except Exception:
                return contract, None
    results = await asyncio.gather(*(one(c) for c in allowed))
    return {c: flags for c, flags in results if flags is not None}


async def enrich_tokens(client, chain: str, tokens: list[dict]) -> tuple[list[dict], dict]:
    """Enhance identity and expose untrusted DEX/security observations separately.

    Never alter balance evidence, trusted USD fields, contract key, or source coverage.
    All tokens are retained even if enrichment fails or its budget is exhausted.
    """
    if chain not in CHAIN_IDS:
        raise ValueError('Unknown network')
    if os.getenv('G360_TOKEN_EVIDENCE_ENABLE', 'true').lower() != 'true':
        return tokens, {'state': 'disabled', 'checked': 0, 'total': len(tokens)}
    # Prioritize unknown metadata and verified positive holdings, not a global catalog.
    selected = sorted((t for t in tokens if ADDRESS.fullmatch(str(t.get('contract') or ''))),
                      key=lambda t: (t.get('balance_verification') != 'verified',
                                     not (_is_missing(t.get('symbol')) or _is_missing(t.get('name'))),
                                     str(t.get('contract') or '')))[:30]
    contracts = list(dict.fromkeys(str(t['contract']).lower() for t in selected))
    missing = [c for c in contracts if any(str(t.get('contract')).lower() == c and
                                (_is_missing(t.get('symbol')) or _is_missing(t.get('name'))) for t in selected)]
    metadata, markets, security = await asyncio.gather(
        _alchemy_meta(client, chain, missing), _dex_pairs(client, chain, contracts),
        _goplus(client, chain, contracts))
    output = []
    checked = set(contracts)
    for original in tokens:
        token = dict(original)
        contract = str(token.get('contract') or '').lower()
        if contract in checked:
            meta = metadata.get(contract) or {}
            if _is_missing(token.get('symbol')) and meta.get('symbol'):
                token['symbol'] = meta['symbol']
                token['metadata_source'] = 'alchemy_contract_metadata'
            if _is_missing(token.get('name')) and meta.get('name'):
                token['name'] = meta['name']
                token['metadata_source'] = 'alchemy_contract_metadata'
            if meta:
                # Recalculate identity and ticker-collision evidence with new metadata.
                token = classify_token(token, chain)
            token['risk_screening_status'] = ('SOURCE_RETURNED' if contract in security
                                              else 'NOT_ASSESSED_PROVIDER_OR_BUDGET')
            token['security_signals'] = list(security.get(contract, []))
            # A domain in unsolicited token metadata can be a phishing lure.
            # This is a review signal, never proof of malicious intent.
            metadata_text = str(token.get('name') or '') + ' ' + str(token.get('symbol') or '')
            if re.search(r'(?i)(?:https?://|www\.|\b[a-z0-9-]+\.(?:com|net|org|xyz|io)\b)', metadata_text):
                token['security_signals'].append('LINK_IN_TOKEN_METADATA_REVIEW')
            if token['security_signals']:
                current = list(token.get('risk_labels') or [])
                for flag in token['security_signals']:
                    if flag not in current:
                        current.append(flag)
                token['risk_labels'] = current
                if any(x in token['security_signals'] for x in
                       ('HONEYPOT_SIGNAL', 'SELL_RESTRICTION_SIGNAL', 'IMPERSONATION_SIGNAL')):
                    # Exclude risky items from trusted portfolio totals until independently reviewed.
                    token['trusted_usd_eligible'] = False
                    token['price_status'] = 'excluded_risk_provider_signal'
                token['risk_assessment'] = {**(token.get('risk_assessment') or {}),
                    'priority': ('ELEVATED' if any(x in token['security_signals'] for x in
                         ('HONEYPOT_SIGNAL', 'SELL_RESTRICTION_SIGNAL', 'IMPERSONATION_SIGNAL'))
                        else 'REVIEW'),
                    'risk_evidence': 'GOPLUS_PROVIDER_SIGNAL_NOT_CERTIFICATION',
                    'verified_safe': False}
            if contract in markets:
                token['dex_market'] = markets[contract]
        else:
            token['risk_screening_status'] = 'NOT_ASSESSED_BUDGET'
        output.append(token)
    return output, {'state': 'bounded_enrichment_not_complete',
                    'total': len(tokens), 'checked': len(checked),
                    'metadata_found': sum(bool(x.get('metadata_source')) for x in output),
                    'dex_observed': sum(bool(x.get('dex_market')) for x in output),
                    'risk_provider_responded': sum(x.get('risk_screening_status') == 'SOURCE_RETURNED' for x in output),
                    'risks_flagged': sum(bool(x.get('security_signals')) for x in output)}
