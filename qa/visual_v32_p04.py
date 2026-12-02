"""Offline browser acceptance. No external network, no real funds or live RPC.
Run with --screenshots PATH for locally generated evidence (outside source tree).
"""
import argparse
import json
import os
from pathlib import Path
import shutil
from playwright.sync_api import sync_playwright
from test_v32_p03_authority import AuthorityFixture, A, B, C, DIRECT, clone, word, H2
from subject_v3 import EIP1967_ADMIN

ROOT = Path(__file__).resolve().parents[1]
URL = 'http://127.0.0.1:8776/'
CHAINS = {'bsc':56,'ethereum':1,'base':8453,'arbitrum':42161,'avalanche':43114}

def fixture(mode):
    graph = AuthorityFixture({A:clone(B),B:DIRECT}, slots={EIP1967_ADMIN:word(C)}, owner=word(C)).resolve()
    if mode == 'conflict':
        graph = AuthorityFixture({A:DIRECT}, owner=word(C), end=H2).resolve()
    if mode == 'malicious':
        graph['contract_evidence']['claims'][0]['interpretation'] = '<img src=x onerror=alert(1)>'
    result = []
    for chain, chain_id in CHAINS.items():
        state = 'CONTRACT_CODE_PRESENT' if chain == 'base' and mode != 'wallet' else 'NO_CODE_AT_BLOCK'
        c = {'chain':chain,'chain_id':chain_id,'symbol':'ETH','native_status':'verified','native_balance':'0.01',
             'tokens':[], 'nft_assets':[], 'approvals':[], 'quality':{'status':'incomplete'},
             'coverage':{'inventory_sources':[], 'inventory_status':'PARTIAL_SOURCE_COVERAGE'},
             'delegation':{'status':'none_detected'},'subject_intelligence':{'state':state}}
        if chain == 'base':
            c['coverage']['inventory_sources']=[{'name':'blockscout-compatible','state':'partial','observations':1,'pages_fetched':1,'next_page_params':{'cursor':'NEXT'}}]
            c['tokens'] = [{'contract':C,'name':'Fixture asset','symbol':'FIX','balance':'10','asset_category':'recognized','balance_verification':'verified'}]
            if mode not in ('wallet','legacy'):
                c['contract_xray'] = graph if mode != 'unavailable' else {'schema':'guardian360.contract_xray.v1','chain_id':chain_id,'subject_address':A,'resolution_state':'UNAVAILABLE','stop_reason':'RESOLVER_UNAVAILABLE'}
            if mode == 'wrong-chain': c['contract_xray']['chain_id'] = 1
        if mode == 'all-unknown':
            c['subject_intelligence']={'state':'UNAVAILABLE'};c.pop('contract_xray',None)
        result.append(c)
    return {'address':A,'timestamp':1793995000,'requested_chains':list(CHAINS),'chains':result,
            'intelligence_v3':{'schema':'guardian360.evidence.v3.0.dev1','simple':{'headline':'Wallet observations','what_this_means':'Partial coverage','what_to_do_next':'Review evidence'}}}

def run(screenshots=None, baseline=False):
    if screenshots: screenshots.mkdir(parents=True,exist_ok=True)
    fixtures={m:fixture(m) for m in ('mixed','wallet','legacy','unavailable','wrong-chain','conflict','all-unknown','malicious')}
    with sync_playwright() as p:
        binary=os.getenv('GUARDIAN_CHROMIUM_EXECUTABLE') or shutil.which('chromium') or shutil.which('chromium-browser')
        opts={'headless':True}
        if binary: opts['executable_path']=binary
        browser=p.chromium.launch(**opts)
        for width in (320,390,768,1440):
            page=browser.new_page(viewport={'width':width,'height':900}, reduced_motion='reduce')
            mode='mixed'; errors=[]; unexpected=[]
            page.on('pageerror',lambda exc:errors.append(str(exc)))
            def route(r):
                unexpected.append(r.request.url)
                r.abort()
            page.route('**/*',route)
            import re
            html=(ROOT/'docs/index.html').read_text()
            html=re.sub(r'<script[^>]+src=[^>]+></script>','',html)
            html=re.sub(r'<link[^>]+rel="stylesheet"[^>]*>','',html)
            page.set_content(html)
            for name in ('styles.css','visual_v26.css','premium_v26.css','universal_v3.css'):
                page.add_style_tag(content=(ROOT/'docs'/name).read_text())
            page.add_script_tag(content=(ROOT/'docs/config.js').read_text()+'\nwindow.GUARDIAN_API_URL="https://qa.invalid";')
            page.evaluate("""() => { window.fetch = async (url, opts) => { if(url.endsWith('/api/health')) return {ok:true,json:async()=>({ok:true,version:'2.6.1-public-readonly',release_id:'V32_PUBLIC_BETA_RC3_7139a9d',scan_enabled:true,wallet_signing:false,revoke_endpoints:false,universal_intelligence:{schema:'guardian360.evidence.v3.0.dev1'}})}; if(url.endsWith('/api/scan')) return {ok:true,json:async()=>window.fixture}; if(url.endsWith('/api/inventory/continue')) return await new Promise(resolve=>{window.finishPage=()=>resolve({ok:true,json:async()=>window.pageFixture})}); throw Error('Unexpected request'); }; }""")
            page.add_script_tag(content=(ROOT/'docs/app.js').read_text())
            assert page.locator('html').get_attribute('lang')=='en'
            assert page.title()=='GUARDIAN 360 — Universal Blockchain Intelligence'
            page.wait_for_function("document.querySelector('#apiStatus').textContent === 'LIVE READ-ONLY API'")
            if screenshots:page.screenshot(path=str(screenshots/f'landing-{width}.png'),full_page=True,animations='disabled')
            def scan():
                page.evaluate('(data)=>{window.fixture=data}',fixtures[mode])
                page.locator('#wallet').fill(A);page.locator('#scanButton').click();page.locator('#report').wait_for(state='visible')
                page.wait_for_function("document.querySelector('#scanButton').disabled === false")
            scan()
            if baseline:
                if screenshots:page.screenshot(path=str(screenshots/f'wallet-{width}.png'),full_page=True,animations='disabled')
                page.close();continue
            content=page.locator('#tabcontent')
            assert page.locator('[data-tab="contract"]').get_attribute('aria-selected')=='true'
            assert 'Effective control is unknown' in content.inner_text()
            assert 'Base' in content.inner_text() and 'No code observed' in content.inner_text()
            assert page.locator('#v3PlainAnswers').is_hidden() and page.locator('#stats').is_hidden()
            assert page.locator('.xray-card').count()==5
            if screenshots:
                page.locator('#report').scroll_into_view_if_needed();page.screenshot(path=str(screenshots/f'overview-{width}.png'),animations='disabled')
            if screenshots:page.locator('#tabcontent').screenshot(path=str(screenshots/f'contract-{width}.png'),animations='disabled')
            page.locator('.xray-card').filter(has_text='Base').locator('summary').first.focus()
            page.keyboard.press('Enter'); assert page.locator('.xray-card').filter(has_text='Base').locator('details').first.get_attribute('open') is not None
            page.locator('.xray-card').filter(has_text='Base').locator('summary').last.click()
            assert 'eth_call owner()' in content.inner_text()
            assert 'configured_chain_rpc' in content.inner_text()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), f'page overflow {width}'
            assert content.evaluate('(e)=>e.scrollWidth<=e.clientWidth+1'),f'content overflow {width}'
            if screenshots:page.locator('.xray-card').filter(has_text='Base').screenshot(path=str(screenshots/f'forensic-{width}.png'),animations='disabled')
            page.locator('#resultChain').select_option('base');assert page.locator('.xray-card').count()==1
            page.locator('[data-tab="assets"]').click();assert 'Fixture asset' in content.inner_text();assert page.locator('#stats').is_visible()
            if screenshots:page.screenshot(path=str(screenshots/f'wallet-{width}.png'),full_page=True,animations='disabled')
            page.locator('[data-tab="contract"]').focus();page.keyboard.press('ArrowRight')
            assert page.locator('[data-tab="assets"]').get_attribute('aria-selected')=='true'
            if width==390:
                page.evaluate('(data)=>{window.pageFixture=data}',{'chain':'base','source':'blockscout-compatible','tokens':[{'contract':B,'name':'Continuation fixture','symbol':'NEXT','balance':'99','asset_category':'suspected_spam'}],'nft_assets':[],'revoke_enabled':False,'global_completeness':'NOT_ESTABLISHED','source_pages_exhausted':True,'next_page_params':None,'fetched_records':1})
                page.locator('[data-continue-inventory]').click();page.wait_for_function('typeof window.finishPage === "function"')
                page.locator('[data-tab="contract"]').click();page.evaluate('window.finishPage()')
                page.wait_for_function("document.querySelector('#v3ContinuationNote') !== null")
                assert 'Effective control is unknown' in content.inner_text()
                page.locator('[data-tab="assets"]').click();assert 'Continuation fixture' in content.inner_text()
                assert 'NOT been re-verified' in page.locator('#v3ContinuationNote').inner_text()
                # New scan while a prior page is pending must not receive stale records or notes.
                mode='mixed';scan();page.locator('#resultChain').select_option('base');page.locator('[data-tab="assets"]').click()
                page.evaluate('window.finishPage=null');page.locator('[data-continue-inventory]').click();page.wait_for_function('typeof window.finishPage === "function"')
                mode='wallet';scan();page.evaluate('window.finishPage()');page.wait_for_timeout(100)
                assert page.locator('#v3ContinuationNote').count()==0 and 'Continuation fixture' not in content.inner_text()
                for m,expected,initial in [('wallet','No code observed','assets'),('legacy','Contract X-Ray details unavailable','contract'),('unavailable','Contract X-Ray details unavailable','contract'),('wrong-chain','Contract X-Ray details unavailable','contract'),('conflict','Conflicting observations','contract'),('all-unknown','Subject not established','assets'),('malicious','Effective control is unknown','contract')]:
                    mode=m;scan();assert page.locator(f'[data-tab="{initial}"]').get_attribute('aria-selected')=='true',m
                    page.locator('[data-tab="contract"]').click();assert expected in content.inner_text(),(m,content.inner_text())
                    if m=='malicious':
                        page.locator('.xray-card').filter(has_text='Base').locator('summary').last.click()
                        assert '<img src=x onerror=alert(1)>' in content.inner_text() and content.locator('img').count()==0
            assert not errors,errors
            # Fonts may be declared externally in legacy CSS; blocked, not used as acceptance evidence.
            assert all('fonts.googleapis.com' in u or 'fonts.gstatic.com' in u for u in unexpected),unexpected
            print(f'P04 viewport {width}: PASS',flush=True);page.close()
        browser.close()
    print('P04 BASELINE SCREENSHOTS CAPTURED' if baseline else 'P04 MOCKED BROWSER ACCEPTANCE: 4/4 PASS')

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--screenshots',type=Path);parser.add_argument('--baseline',action='store_true');args=parser.parse_args();run(args.screenshots,args.baseline)
