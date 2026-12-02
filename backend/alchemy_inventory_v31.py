"""GUARDIAN 360 V3.1: optional read-only Alchemy ERC-20 candidate discovery.

One provider's exposed ERC-20 holdings, even when every page is fetched, do not
establish global token inventory completeness. All balances MUST be rechecked
on-chain at the chosen block before becoming verified holdings or priced USD.
No key is stored, returned, logged or attached to a user-controlled URL.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from urllib.parse import quote

import httpx

ADDRESS = re.compile(r'^0x[0-9a-fA-F]{40}$')
HEX_256 = re.compile(r'^0x[0-9a-fA-F]{1,64}$')
# This is an intentionally static allowlist, never user supplied.
ALCHEMY_NETWORKS = {
    'ethereum': 'eth-mainnet',
    'bsc': 'bnb-mainnet',
    'base': 'base-mainnet',
    'arbitrum': 'arb-mainnet',
    'avalanche': 'avax-mainnet',
}


def alchemy_key() -> str | None:
    key = os.getenv('ALCHEMY_API_KEY', '')
    if not key:
        return None
    if len(key) > 256 or not all(33 <= ord(c) <= 126 for c in key) or '/' in key or '?' in key or '#' in key:
        return None
    return key


def alchemy_enabled(chain: str) -> bool:
    """Requires explicit operator opt-in, even with credentials configured."""
    if os.getenv('G360_ALCHEMY_INVENTORY_ENABLE', 'false').lower() != 'true':
        return False
    allowed = {x.strip().lower() for x in
               os.getenv('G360_ALCHEMY_TOKEN_CHAINS', ','.join(ALCHEMY_NETWORKS)).split(',')
               if x.strip()}
    return chain in ALCHEMY_NETWORKS and chain in allowed and alchemy_key() is not None


def alchemy_url(chain: str) -> str:
    if chain not in ALCHEMY_NETWORKS:
        raise ValueError('Unsupported Alchemy network')
    key = alchemy_key()
    if not key:
        raise RuntimeError('Alchemy backend credential not configured')
    return f'https://{ALCHEMY_NETWORKS[chain]}.g.alchemy.com/v2/{quote(key, safe="")}'


def alchemy_rpc_url(chain: str, original: str) -> str:
    """Opt-in Alchemy RPC: chainId is STILL rechecked by the scanner."""
    if os.getenv('G360_ALCHEMY_RPC_ENABLE', 'false').lower() == 'true' and alchemy_enabled(chain):
        return alchemy_url(chain)
    return original


class AlchemyPages(tuple):
    """(items, provider_pages_exhausted), with continuation provenance."""
    def __new__(cls, items, complete, next_page_params=None, pages_fetched=0,
                truncated_reason=None):
        obj = tuple.__new__(cls, (items, complete))
        obj.next_page_params = next_page_params
        obj.pages_fetched = pages_fetched
        obj.truncated_reason = truncated_reason
        return obj


def parse_alchemy_token(row: dict, explorer: str) -> dict | None:
    if not isinstance(row, dict):
        return None
    contract = row.get('contractAddress')
    raw_hex = row.get('tokenBalance')
    if not isinstance(contract, str) or not ADDRESS.fullmatch(contract):
        return None
    if not isinstance(raw_hex, str) or not HEX_256.fullmatch(raw_hex):
        return None
    raw = int(raw_hex, 16)
    if not 0 < raw < 2**256:
        return None
    return {
        'symbol': 'UNKNOWN', 'name': 'Token', 'contract': contract.lower(),
        'raw_balance': str(raw), 'decimals': None, 'balance': None,
        'usd_price': None, 'usd_value': None, 'reputation': None,
        'source': 'alchemy-token-api',
        'explorer_url': explorer + '/token/' + contract,
        # Source observation ≠ proof of a verified snapshot balance.
        'balance_verification': 'indexer_unverified',
    }


async def alchemy_token_page(client: httpx.AsyncClient, wallet: str, chain: str,
                             explorer: str, *, page_key: str | None = None) -> tuple[list[dict], str | None]:
    if not ADDRESS.fullmatch(wallet) or chain not in ALCHEMY_NETWORKS:
        raise ValueError('Invalid Alchemy request')
    if page_key is not None and (not isinstance(page_key, str) or
                                 not 0 < len(page_key) <= 1024 or
                                 any(ord(c) < 32 or ord(c) > 126 for c in page_key)):
        raise ValueError('Invalid Alchemy pageKey')
    params: dict = {'maxCount': 100}
    if page_key:
        params['pageKey'] = page_key
    # One bounded retry for transient upstream errors only. Never retry
    # 400/401/402/403/404 or malformed responses (permissions/config failures).
    # Public wallet scans must not create uncontrolled provider request loops.
    rpc_body = {
        'jsonrpc': '2.0', 'id': 1, 'method': 'alchemy_getTokenBalances',
        'params': [wallet, 'erc20', params],
    }
    for attempt in range(2):
        try:
            response = await client.post(alchemy_url(chain), json=rpc_body,
                                         headers={'Content-Type': 'application/json'}, timeout=22)
            response.raise_for_status()
            break
        except httpx.HTTPStatusError as exc:
            if attempt or exc.response.status_code not in (429, 500, 502, 503, 504):
                raise
        except httpx.TransportError:
            if attempt:
                raise
        await asyncio.sleep(0.75)
    payload = response.json()
    if not isinstance(payload, dict) or payload.get('error') is not None:
        raise ValueError('Unexpected Alchemy JSON-RPC result')
    result = payload.get('result')
    if not isinstance(result, dict) or not isinstance(result.get('tokenBalances'), list):
        raise ValueError('Unexpected Alchemy token response')
    rows = result['tokenBalances']
    if len(rows) > 100:
        raise ValueError('Alchemy token page larger than requested')
    nxt = result.get('pageKey')
    if nxt is not None and (not isinstance(nxt, str) or not 0 < len(nxt) <= 1024 or
                            any(ord(c) < 32 or ord(c) > 126 for c in nxt)):
        raise ValueError('Malformed Alchemy continuation cursor')
    parsed = [parse_alchemy_token(item, explorer) for item in rows]
    return [item for item in parsed if item], nxt or None


async def alchemy_token_index(client: httpx.AsyncClient, wallet: str, chain: str,
                              explorer: str, *, max_pages: int = 16,
                              initial_page_key: str | None = None) -> AlchemyPages:
    """Retrieve up to max_pages, preserving positives on partial upstream errors."""
    if not isinstance(max_pages, int) or not 1 <= max_pages <= 80:
        raise ValueError('Alchemy page budget must be 1..80')
    if not alchemy_enabled(chain):
        raise RuntimeError('Alchemy token inventory not enabled for chain')
    rows: list[dict] = []
    seen: set[str] = set()
    cursor = initial_page_key
    pages = 0
    for _ in range(max_pages):
        try:
            items, nxt = await alchemy_token_page(client, wallet, chain, explorer, page_key=cursor)
        except Exception as exc:
            if not pages:
                raise
            return AlchemyPages(rows, False, {'pageKey': cursor} if cursor else None,
                                pages, 'PAGE_ERROR:' + type(exc).__name__)
        rows.extend(items)
        pages += 1
        if not nxt:
            return AlchemyPages(rows, True, None, pages)
        if nxt == cursor or nxt in seen:
            return AlchemyPages(rows, False, None, pages, 'CURSOR_LOOP')
        seen.add(nxt)
        cursor = nxt
    return AlchemyPages(rows, False, {'pageKey': cursor} if cursor else None,
                        pages, 'PAGE_BUDGET')


# Optional, bounded NFT owner inventory. Evidence only until direct RPC recheck.
# The provider's compact owner rows omit tokenType; never guess ERC-721/1155.
MAX_NFT_RESPONSE_BYTES = 16 * 1024 * 1024


class NftPage(tuple):
    def __new__(cls, items, next_cursor, unresolved_count=0):
        obj = tuple.__new__(cls, (items, next_cursor))
        obj.unresolved_count = unresolved_count
        return obj


def _potential_nft_identity(item):
    """Detect otherwise plausible NFT candidates rejected by the typed parser."""
    if not isinstance(item, dict):
        return False
    meta = item.get('contract')
    addr = meta.get('address') if isinstance(meta, dict) else None
    if not isinstance(addr, str) or not ADDRESS.fullmatch(addr):
        addr = item.get('contractAddress')
    ident = item.get('tokenId')
    if not isinstance(addr, str) or not ADDRESS.fullmatch(addr):
        return False
    if not isinstance(ident, str) or len(ident) > 80 or not re.fullmatch(r'(?:[0-9]+|0[xX][0-9a-fA-F]+)', ident):
        return False
    num = int(ident, 16) if ident.lower().startswith('0x') else int(ident, 10)
    if num >= 1 << 256:
        return False
    qty = str(item.get('balance'))
    if re.fullmatch(r'[0-9]{1,78}', qty) and int(qty) == 0:
        return False
    return True

def alchemy_nft_enabled(chain: str) -> bool:
    return (os.getenv('G360_ALCHEMY_NFT_ENABLE', 'false').lower() == 'true'
            and alchemy_enabled(chain))


def parse_alchemy_nft(item: dict, explorer: str) -> dict | None:
    if not isinstance(item, dict):
        return None
    contract_meta = item.get('contract')
    if not isinstance(contract_meta, dict):
        return None
    contract = contract_meta.get('address')
    if not isinstance(contract, str) or not ADDRESS.fullmatch(contract):
        return None
    standard = str(item.get('tokenType') or contract_meta.get('tokenType') or '').upper().replace('-', '')
    if standard not in ('ERC721', 'ERC1155'):
        return None
    ident = item.get('tokenId')
    if not isinstance(ident, str) or not ident:
        return None
    try:
        num = int(ident, 16) if ident.lower().startswith('0x') else int(ident, 10)
        if num < 0 or num >= (1 << 256):
            return None
    except ValueError:
        return None
    raw_qty = item.get('balance')
    if raw_qty is None and standard == 'ERC721':
        raw_qty = '1'
    if raw_qty is not None:
        qty = str(raw_qty)
        if not qty.isdecimal() or len(qty) > 78 or int(qty) == 0:
            return None
        qty = str(int(qty))
    else:
        qty = None
    return {
        'contract': contract.lower(), 'standard': 'ERC-721' if standard == 'ERC721' else 'ERC-1155',
        'token_id': str(num), 'balance': qty,
        'symbol': str(contract_meta.get('symbol') or 'NFT')[:24],
        'name': str(item.get('name') or contract_meta.get('name') or 'Unknown NFT')[:70],
        'source': 'alchemy-nft-api', 'verification_status': 'INDEXER_REPORTED_NOT_ONCHAIN_RECHECKED',
        'usd_value': None, 'explorer_url': explorer + '/token/' + contract,
    }


async def alchemy_nft_page(client: httpx.AsyncClient, wallet: str, chain: str, explorer: str,
                           *, page_key: str | None = None) -> tuple[list[dict], str | None]:
    if not ADDRESS.fullmatch(wallet) or chain not in ALCHEMY_NETWORKS:
        raise ValueError('Invalid Alchemy NFT request')
    if page_key is not None and (not isinstance(page_key, str) or not 0 < len(page_key) <= 1024
                                 or any(ord(c) < 32 or ord(c) > 126 for c in page_key)):
        raise ValueError('Invalid Alchemy NFT pageKey')
    key = alchemy_key()
    if not key:
        raise RuntimeError('Alchemy backend credential not configured')
    # No SPAM/AIRDROP exclusion filters: source observations remain visible.
    url = ('https://' + ALCHEMY_NETWORKS[chain] + '.g.alchemy.com/nft/v3/'
           + quote(key, safe='') + '/getNFTsForOwner')
    # Request the typed response, not RawOwnedBaseNft (contractAddress/tokenId/balance only).
    # Cache-only metadata avoids live token-URI fetching; no media is consumed here.
    query = {'owner': wallet, 'pageSize': 100, 'withMetadata': 'true',
             'tokenUriTimeoutInMs': 0}
    if page_key:
        query['pageKey'] = page_key
    body = bytearray()
    async with client.stream('GET', url, params=query, timeout=18, follow_redirects=False) as response:
        response.raise_for_status()
        async for chunk in response.aiter_bytes(chunk_size=65536):
            if len(body) + len(chunk) > MAX_NFT_RESPONSE_BYTES:
                raise ValueError('NFT_RESPONSE_BYTE_BUDGET')
            body.extend(chunk)
    payload = json.loads(body)
    if not isinstance(payload, dict) or not isinstance(payload.get('ownedNfts'), list):
        raise ValueError('Unexpected Alchemy NFT response')
    rows = payload['ownedNfts']
    if len(rows) > 100:
        raise ValueError('Alchemy NFT page larger than requested')
    nxt = payload.get('pageKey')
    if nxt is not None and (not isinstance(nxt, str) or not 0 < len(nxt) <= 1024
                            or any(ord(c) < 32 or ord(c) > 126 for c in nxt)):
        raise ValueError('Malformed Alchemy NFT continuation cursor')
    parsed = [parse_alchemy_nft(item, explorer) for item in rows]
    unresolved = sum(value is None and _potential_nft_identity(raw)
                     for raw, value in zip(rows, parsed))
    return NftPage([item for item in parsed if item], nxt or None, unresolved)


async def alchemy_nft_index(client: httpx.AsyncClient, wallet: str, chain: str,
                            explorer: str, *, max_pages: int = 2,
                            initial_page_key: str | None = None) -> AlchemyPages:
    if not isinstance(max_pages, int) or not 1 <= max_pages <= 4:
        raise ValueError('Alchemy NFT page budget must be 1..4')
    if not alchemy_nft_enabled(chain):
        raise RuntimeError('Alchemy NFT inventory not enabled for chain')
    rows = []
    cursor = initial_page_key
    seen = set()
    for page in range(max_pages):
        try:
            response = await alchemy_nft_page(client, wallet, chain, explorer, page_key=cursor)
            items, next_cursor = response
        except Exception as exc:
            if page == 0:
                raise
            return AlchemyPages(rows, False, {'pageKey': cursor} if cursor else None,
                                page, 'PAGE_ERROR:' + type(exc).__name__)
        rows.extend(items)
        if response.unresolved_count:
            # Preserve typed observations, but do not advance past unresolved identities.
            # A fresh scan after source recovery is necessary, not a false empty/exhausted page.
            return AlchemyPages(rows, False, None, page + 1,
                                'NFT_SCHEMA_UNRESOLVED_ROWS:' + str(response.unresolved_count))
        if not next_cursor:
            return AlchemyPages(rows, True, None, page + 1)
        if next_cursor == cursor or next_cursor in seen:
            return AlchemyPages(rows, False, None, page + 1, 'CURSOR_LOOP')
        seen.add(next_cursor)
        cursor = next_cursor
    return AlchemyPages(rows, False, {'pageKey': cursor}, max_pages, 'PAGE_BUDGET')
