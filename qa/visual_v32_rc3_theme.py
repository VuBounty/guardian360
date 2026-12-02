"""RC3 colour/core acceptance with fixed local fixtures, no live calls. Browser storage stub tests preference logic; real device remains a separate gate."""
import argparse, json, os, re, shutil
from pathlib import Path
from playwright.sync_api import sync_playwright
from visual_v32_p04 import fixture, A, ROOT
PIN='V32_PUBLIC_BETA_RC3_7139a9d'

def run(shots):
    if shots:shots.mkdir(parents=True,exist_ok=True)
    data=fixture("mixed")
    with sync_playwright() as p:
        binary=os.getenv('GUARDIAN_CHROMIUM_EXECUTABLE') or shutil.which('chromium') or shutil.which('chromium-browser')
        browser=p.chromium.launch(headless=True,**({'executable_path':binary} if binary else {}))
        for width in (320,390,768,1440):
            page=browser.new_page(viewport={'width':width,'height':900},color_scheme='dark',reduced_motion='reduce')
            errors=[]; network=[];page.on('pageerror',lambda e:errors.append(str(e)))
            def route(r):network.append(r.request.url);r.abort()
            page.route('**/*',route)
            html=(ROOT/'docs/index.html').read_text();html=re.sub(r'<script[^>]+src=[^>]+></script>','',html);html=re.sub(r'<link[^>]+rel="stylesheet"[^>]*>','',html)
            page.set_content(html)
            for name in ('styles.css','visual_v26.css','premium_v26.css','universal_v3.css'):page.add_style_tag(content=(ROOT/'docs'/name).read_text())
            page.evaluate("""()=>{window.g360Storage={};Object.defineProperty(window,'localStorage',{value:{getItem:k=>window.g360Storage[k]||null,setItem:(k,v)=>window.g360Storage[k]=v}})}""")
            page.add_script_tag(content=(ROOT/'docs/theme_v32.js').read_text());page.add_script_tag(content=(ROOT/'docs/config.js').read_text()+'\nwindow.GUARDIAN_API_URL="https://qa.invalid";')
            page.evaluate("""pin=>{window.scanCalls=0;window.fetch=async(url,opts)=>{if(url.endsWith('/api/health'))return {ok:true,json:async()=>({ok:true,version:'2.6.1-public-readonly',release_id:pin,scan_enabled:true,wallet_signing:false,revoke_endpoints:false,universal_intelligence:{schema:'guardian360.evidence.v3.0.dev1'}})};if(url.endsWith('/api/scan')){window.scanCalls++;return {ok:true,json:async()=>window.fixture}};throw Error('unexpected request');};}""",PIN)
            page.add_script_tag(content=(ROOT/'docs/app.js').read_text());page.wait_for_function("document.querySelector('#apiStatus').textContent === 'LIVE READ-ONLY API'")
            theme=page.locator('#themeMode');assert theme.input_value()=='system';assert page.locator('html').get_attribute('data-g360-theme')=='dark';page.emulate_media(color_scheme='light');page.wait_for_function("document.documentElement.dataset.g360Theme==='light'")
            font=page.locator('.hero h1').evaluate('e=>getComputedStyle(e).fontFamily');size=page.locator('.hero h1').evaluate('e=>getComputedStyle(e).fontSize')
            for mode in ('light','dark'):
                theme.select_option(mode);assert page.locator('html').get_attribute('data-g360-theme')==mode;assert page.evaluate("window.g360Storage['g360.v32.theme']")==mode
                assert page.locator('.hero h1').evaluate('e=>getComputedStyle(e).fontFamily')==font and page.locator('.hero h1').evaluate('e=>getComputedStyle(e).fontSize')==size
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
                if shots and width in (390,1440):page.locator('#top').scroll_into_view_if_needed();page.screenshot(path=str(shots/f'{mode}-landing-{width}.png'),animations='disabled')
            page.evaluate('(d)=>{window.fixture=d}',data);page.locator('#wallet').fill(A);page.locator('#scanButton').click();page.locator('#report').wait_for(state='visible');page.locator('#resultChain').select_option('base')
            assert page.locator('[data-tab="contract"]').get_attribute('aria-selected')=='true'
            for mode in ('light','dark'):
                theme.select_option(mode);page.locator('[data-tab="contract"]').click();assert 'Effective control is unknown' in page.locator('#tabcontent').inner_text()
                # Capture above-fold core navigation and contract result separately.
                page.locator('#report').scroll_into_view_if_needed()
                if shots and width in (390,1440):page.screenshot(path=str(shots/f'{mode}-contract-{width}.png'),animations='disabled')
                page.locator('.xray-card').locator('summary').first.click();assert page.locator('.execution-map .map-link').count()>0
                assert 'Storage context candidate' in page.locator('.execution-map').inner_text()
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1'),(mode,width,'map')
                page.locator('[data-tab="assets"]').click();assert 'Fixture asset' in page.locator('#tabcontent').inner_text();assert 'INTELLIGENCE BRIEF' in page.locator('#v3PlainAnswers').inner_text();assert page.evaluate('window.scanCalls')==1
                if shots and width in (390,1440):page.locator('#report').scroll_into_view_if_needed();page.screenshot(path=str(shots/f'{mode}-wallet-{width}.png'),animations='disabled')
                # Primary summary and core text contrast, actual computed foreground/opaque ancestor background.
                ratios=page.evaluate("""()=>{const rgb=s=>{const m=s.match(/[\\d.]+/g);return m?m.map(Number):[]};const lum=a=>a.slice(0,3).map(x=>{x/=255;return x<=.04045?x/12.92:((x+.055)/1.055)**2.4}).reduce((s,x,i)=>s+x*[.2126,.7152,.0722][i],0);return [...document.querySelectorAll('#themeMode,.intelligence-core strong,.intelligence-core small,.v3-answers h3,.v3-answers p')].filter(e=>e.getClientRects().length).map(e=>{let bg=[],n=e;while(n){bg=rgb(getComputedStyle(n).backgroundColor);if(bg.length===3||bg.length===4&&bg[3]===1)break;n=n.parentElement;}const f=lum(rgb(getComputedStyle(e).color)),b=lum(bg);return {text:e.textContent.slice(0,60),ratio:(Math.max(f,b)+.05)/(Math.min(f,b)+.05)}})}""")
                assert all(x['ratio']>=4.5 for x in ratios), (mode,width,ratios)
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1'),(mode,width,'wallet')
                for tab in ('approvals','overview','delegation','evidence','revoke'):
                    page.locator(f'[data-tab="{tab}"]').click();assert page.locator('#tabcontent').get_attribute('aria-labelledby')=='result-tab-'+tab;assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1'),(mode,width,tab)
                assert 'REVOKE DISABLED IN PUBLIC' in page.locator('#tabcontent').inner_text()
            assert not errors,errors;assert all('fonts.googleapis.com' in u or 'fonts.gstatic.com' in u for u in network),network
            theme.select_option('system');page.emulate_media(color_scheme='dark');page.wait_for_function("document.documentElement.dataset.g360Theme==='dark'")
            print(f'RC3 theme/core viewport {width}: light/dark/system, scoped contrast, same scan, map, all tabs PASS',flush=True);page.close()
        browser.close()
    print('RC3 THEME & CORE ACCEPTANCE: 4/4 PASS')
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--screenshots',type=Path);args=parser.parse_args();run(args.screenshots)
