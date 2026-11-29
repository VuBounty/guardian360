"""Local browser-only regression with mocked responses; NOT a live chain benchmark.

Run: python qa/visual_v261_continuation.py [--screenshot /path.png]
Requires Playwright + Chromium. No production requests are made.
"""
from __future__ import annotations
import argparse
import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from pathlib import Path
import os
import shutil
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
W = '0x'+'1'*40
T1 = '0x'+'2'*40
T2 = '0x'+'3'*40


def api(path):
    if path.endswith('/api/health'):
        return {'ok': True, 'version': '2.6.1-public-readonly',
                'release_id':'UNRELEASED_V261', 'scan_enabled': True,
                'wallet_signing': False, 'revoke_endpoints': False}
    if path.endswith('/api/scan'):
        return {'address':W, 'timestamp':1793995000,'requested_chains':['bsc'],
                'chains':[{'chain':'bsc','chain_id':56,'name':'BNB Smart Chain','symbol':'BNB',
                 'native_status':'verified','native_balance':'0.002','native_usd':None,
                 'nft_assets':[],'approvals':[],'delegation':{'status':'none_detected'},
                 'quality':{'status':'incomplete'},
                 'tokens':[{'contract':T1,'symbol':'FIRST','name':'First indexed token',
                            'balance':'100','balance_verification':'verified',
                            'usd_value':None,'trusted_usd_eligible':False,
                            'asset_category':'recognized','risk_labels':['BALANCE_VERIFIED','UNPRICED_OR_EXCLUDED']}],
                 'coverage':{'inventory_status':'PARTIAL_SOURCE_COVERAGE',
                  'approvals_completeness':'partial_historical_discovery',
                  'inventory_sources':[{'name':'blockscout-compatible','state':'partial',
                    'observations':1,'pages_fetched':1,'next_page_params':{'cursor':'NEXT'}}]}}]}
    if path.endswith('/api/inventory/continue'):
        return {'chain':'bsc','source':'blockscout-compatible',
                'tokens':[{'contract':T2,'symbol':'FREE','name':'New suspicious unpriced token',
                           'balance':'900','balance_verification':'not_checked_continuation',
                           'usd_value':None,'trusted_usd_eligible':False,
                           'risk_labels':['INDEXER_ONLY','UNPRICED_OR_EXCLUDED','POTENTIAL_SPAM'],
                           'asset_category':'suspected_spam'}],
                'next_page_params':None,'source_pages_exhausted':True,
                'fetched_records':1,'global_completeness':'NOT_ESTABLISHED',
                'revoke_enabled':False}
    if path.endswith('/api/chains'):
        return {'chains':[{'key':'bsc','name':'BNB Smart Chain','chain_id':56}]}
    raise AssertionError(path)


def run(width, height, screenshot=None):
    handler=partial(SimpleHTTPRequestHandler,directory=str(ROOT/'docs'))
    server=ThreadingHTTPServer(('127.0.0.1',0),handler)
    thread=Thread(target=server.serve_forever,daemon=True)
    thread.start()
    with sync_playwright() as p:
        binary=os.getenv('GUARDIAN_CHROMIUM_EXECUTABLE') or shutil.which('chromium') or shutil.which('chromium-browser')
        opts={'headless':True,'args':['--no-sandbox','--disable-dev-shm-usage']}
        if binary:opts['executable_path']=binary
        browser=p.chromium.launch(**opts)
        page=browser.new_page(viewport={'width':width,'height':height})
        errors=[]; calls=[]
        page.on('pageerror',lambda exc:errors.append(str(exc)))
        def router(route):
            path=route.request.url
            calls.append(path)
            if 'guardian360-vubounty-readonly.onrender.com/api/' not in path:
                return route.abort()
            route.fulfill(status=200,content_type='application/json',body=json.dumps(api(path)))
        page.route('**/*', lambda route:router(route) if 'guardian360-vubounty-readonly.onrender.com/api/' in route.request.url else route.continue_())
        import re
        html=(ROOT/'docs/index.html').read_text()
        html=re.sub(r'<script[^>]+src=[^>]+></script>','',html)
        html=re.sub(r'<link[^>]+rel="stylesheet"[^>]*>','',html)
        page.set_content(html)
        for name in ('styles.css','visual_v26.css','premium_v26.css'):
            page.add_style_tag(content=(ROOT/'docs'/name).read_text())
        page.add_script_tag(content=(ROOT/'docs/config.js').read_text())
        page.add_script_tag(content=(ROOT/'docs/app.js').read_text())
        page.wait_for_function("document.querySelector('#apiStatus').textContent === 'LIVE READ-ONLY API'")
        page.locator('#wallet').fill(W)
        page.locator('#scanButton').click()
        page.locator('.source-pagination button').wait_for()
        assert 'First indexed token' in page.locator('#tabcontent').inner_text()
        page.locator('.source-pagination button').click()
        page.wait_for_function("document.querySelector('#tabcontent').innerText.includes('New suspicious unpriced token')")
        assert page.locator('.source-pagination button').count()==0
        assert 'UNPRICED' in page.locator('#tabcontent').inner_text().upper()
        assert page.locator('script[src*="revoke.js"]').count()==0
        horizontal=page.evaluate('document.documentElement.scrollWidth > window.innerWidth + 2')
        if screenshot:page.screenshot(path=str(screenshot),full_page=True)
        browser.close()
        server.shutdown()
        assert not errors, errors
        assert not horizontal, f'Page overflow at {width}px'
        assert len([u for u in calls if '/inventory/continue' in u])==1
        print(f'PASS viewport {width}x{height} | one source continuation | no JS errors / overflow')


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--screenshot',type=Path)
    args=ap.parse_args()
    run(1440,900,args.screenshot)
    run(390,844)
