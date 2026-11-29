"""Public Guardian 360 scanner API: read-only boundary.

ONLY health, chains, scan and read-only inventory continuation are exposed. No revoke verification,
wallet signing, status/receipt endpoints or analytics/admin routes.
Public scans default OFF until explicitly enabled after HTTPS QA.
"""
from __future__ import annotations

import asyncio
import os
import time
from collections import deque
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from typing import Literal
import httpx
from fastapi.middleware.cors import CORSMiddleware

from main import ScanRequest, scan as internal_scan, available_chains, continue_asset_inventory

app = FastAPI(title='Guardian 360 PUBLIC READ-ONLY API', version='2.6.1-public-readonly',
              docs_url=None, redoc_url=None, openapi_url=None)
allowed = [x.strip() for x in os.getenv('CORS_ORIGINS', 'https://vubounty.github.io').split(',') if x.strip()]
app.add_middleware(CORSMiddleware, allow_origins=allowed, allow_credentials=False,
                   allow_methods=['GET','POST'], allow_headers=['Content-Type'])

# Global per-process limiter protects a free/public RPC pool and never stores IPs.
# This is NOT a distributed rate limiter; add a WAF or gateway before scaling.
_hits: deque[float] = deque()
_limiter = asyncio.Lock()

def enabled() -> bool:
    return os.getenv('GUARDIAN_PUBLIC_ENABLE_SCAN','false').lower() == 'true'

async def admission() -> None:
    now=time.monotonic()
    limit=max(1,min(60,int(os.getenv('GUARDIAN_PUBLIC_MAX_SCANS_PER_MINUTE','8'))))
    async with _limiter:
        while _hits and _hits[0] <= now-60: _hits.popleft()
        if len(_hits)>=limit:
            raise HTTPException(429,'Public beta rate limit reached. Retry in one minute.',headers={'Retry-After':'60'})
        _hits.append(now)

@app.middleware('http')
async def privacy_headers(request: Request, call_next):
    """Discourage browser/proxy storage of financial scan results; no cookies."""
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.get('/api/health')
def public_health():
    return {'ok':True,'service':'guardian360','version':'2.6.1-public-readonly',
            'mode':'PUBLIC_READ_ONLY','scan_enabled':enabled(),
            'universal_intelligence':{'schema':'guardian360.evidence.v3.0.dev1',
              'stage':'FOUNDATION_NOT_CERTIFIED','zero_wallet_connection':True,'full_coverage_verified':False},
            'revoke_endpoints':False,'wallet_signing':False,
            'audit_coverage':'INCOMPLETE; no safety clearance',
            'release_id': Path(__file__).with_name('release_id.txt').read_text(encoding='utf-8').strip() if Path(__file__).with_name('release_id.txt').exists() else 'UNSTAMPED'}

@app.get('/api/chains')
def public_chains():
    return available_chains()

@app.post('/api/scan')
async def public_scan(payload: ScanRequest, request: Request):
    if not enabled():
        raise HTTPException(503,'Public scan is not enabled until HTTPS release gates are approved.')
    length=request.headers.get('content-length')
    if length and (not length.isdigit() or int(length)>4096):
        raise HTTPException(413,'Request exceeds public beta input limit')
    await admission()
    try:
        return await asyncio.wait_for(internal_scan(payload),timeout=90)
    except TimeoutError:
        raise HTTPException(504,'Scan timed out; audit incomplete. Please retry later.')


class InventoryContinuation(BaseModel):
    address: str = Field(min_length=42, max_length=42)
    chain: Literal['bsc', 'ethereum', 'base', 'arbitrum', 'avalanche']
    source: Literal['blockscout-compatible', 'blockscout-nft', 'moralis', 'alchemy', 'alchemy-nft']
    cursor: dict


@app.post('/api/inventory/continue')
async def public_continue_inventory(payload: InventoryContinuation, request: Request):
    """One additional indexer page; no signing and no trusted valuation.

    A continuation is subject to the same public rate limiter as a scan. A
    result is indexer-reported (not balanceOf-verified) until rescanned by RPC.
    """
    if not enabled():
        raise HTTPException(503, 'Live scan is disabled')
    length = request.headers.get('content-length')
    if length and (not length.isdigit() or int(length) > 3072):
        raise HTTPException(413, 'Continuation request too large')
    await admission()
    try:
        async with httpx.AsyncClient(follow_redirects=False) as client:
            return await asyncio.wait_for(
                continue_asset_inventory(client, payload.address, payload.chain,
                                         payload.source, payload.cursor), timeout=25)
    except ValueError as exc:
        raise HTTPException(422, str(exc)[:120]) from exc
    except TimeoutError as exc:
        raise HTTPException(504, 'Indexer request timed out; source coverage is incomplete') from exc
    except (httpx.HTTPError, RuntimeError) as exc:
        raise HTTPException(503, 'Indexer temporarily unavailable; source coverage is incomplete') from exc
