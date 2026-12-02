"""RC identity and API compatibility guard; no external I/O."""
from pathlib import Path
from fastapi.testclient import TestClient
import public_api
ROOT=Path(__file__).resolve().parents[1]
PIN='V32_PUBLIC_BETA_RC3_7139a9d'

def test_rc_identity_is_not_old_release():
    assert (ROOT/'backend/release_id.txt').read_text().strip()==PIN
    config=(ROOT/'docs/config.js').read_text()
    assert f"window.GUARDIAN_REQUIRED_RELEASE_ID = '{PIN}';" in config
    assert 'V31_PUBLIC_BETA_314b43e' not in config
    assert 'data.release_id!==window.GUARDIAN_REQUIRED_RELEASE_ID' in (ROOT/'docs/app.js').read_text()
    health=TestClient(public_api.app).get('/api/health')
    assert health.status_code==200 and health.json()['release_id']==PIN
    assert health.json()['version']=='2.6.1-public-readonly'
    assert health.json()['wallet_signing'] is False and health.json()['revoke_endpoints'] is False

def test_rc_product_identity_and_cache_keys():
    html=(ROOT/'docs/index.html').read_text()
    assert '<span>V3.2</span>' in html and '<span>V2.6.1</span>' not in html
    for name in ('config.js','app.js','universal_v3.css'):
        assert name+'?v=32rc3-7139a9d' in html
