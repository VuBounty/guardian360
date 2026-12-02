"""Real loopback HTTP, public ASGI routes and browser. Only upstream RPC is fixture.
No production URL contacted. Test-only config response overrides API origin.
"""
import os, socket, threading, time, shutil
from pathlib import Path
import pytest
import uvicorn
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import sync_playwright
import public_api
from test_v32_p05_integration import setup, A
ROOT=Path(__file__).resolve().parents[1]

def run():
    mp=pytest.MonkeyPatch()
    calls=setup(mp,RuntimeError('native unavailable'))
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    origin=f'http://127.0.0.1:{port}'
    # Do not edit on-disk release config, use a test-only response.
    def config():
        code=(ROOT/'docs/config.js').read_text()
        code+='\nwindow.GUARDIAN_API_URL='+repr(origin)+';\n'
        return Response(code,media_type='application/javascript')
    app=public_api.app
    app.add_api_route('/config.js',config,methods=['GET'])
    app.mount('/',StaticFiles(directory=ROOT/'docs',html=True),name='test_static')
    server=uvicorn.Server(uvicorn.Config(app,log_level='error',access_log=False,host='127.0.0.1',port=port))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True);thread.start()
    try:
        deadline=time.monotonic()+10
        while not server.started and time.monotonic()<deadline:time.sleep(.05)
        assert server.started,'Loopback server unavailable'
        with sync_playwright() as p:
            binary=os.getenv('GUARDIAN_CHROMIUM_EXECUTABLE') or shutil.which('chromium') or shutil.which('chromium-browser')
            browser=p.chromium.launch(headless=True,**({'executable_path':binary} if binary else {}))
            page=browser.new_page(viewport={'width':390,'height':844})
            errors=[];blocked=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            def route(r):
                if r.request.url.startswith(origin+'/'):r.continue_()
                else:blocked.append(r.request.url);r.abort()
            page.route('**/*',route)
            page.goto(origin+'/',wait_until='domcontentloaded')
            page.wait_for_function("document.querySelector('#apiStatus').textContent === 'LIVE READ-ONLY API'")
            page.locator('#networkTrigger').click();page.locator('[data-chain="base"]').click();page.locator('#applyChains').click()
            page.locator('#wallet').fill(A)
            with page.expect_response(lambda r:r.url==origin+'/api/scan') as resp:
                page.locator('#scanButton').click()
            r=resp.value;assert r.status==200 and 'no-store' in r.headers.get('cache-control','')
            c=r.json()['chains'][0];assert c['chain']=='base' and c['native_balance'] is None
            assert c['contract_xray']['authority_status']=='UNKNOWN'
            page.locator('#report').wait_for(state='visible')
            assert page.locator('[data-tab="contract"]').get_attribute('aria-selected')=='true'
            assert 'Effective control is unknown' in page.locator('#tabcontent').inner_text()
            page.locator('[data-tab="assets"]').click();assert page.locator('#stats').is_visible()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
            assert 'eth_getCode' in calls and not errors,errors
            assert all('fonts.googleapis.com' in u or 'fonts.gstatic.com' in u for u in blocked),blocked
            browser.close()
        print('P05 LOOPBACK HTTP + PUBLIC ASGI + BROWSER: PASS')
    finally:
        server.should_exit=True;thread.join(10);sock.close();mp.undo()

if __name__=='__main__':run()
