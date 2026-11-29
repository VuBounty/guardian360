"""Public route and one-address compatibility checks with no real network calls."""
import sys
from pathlib import Path
from fastapi.testclient import TestClient
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import main, public_api


def test_default_scan_request_is_all_chains():
    assert main.ScanRequest(address='0x'+'1'*40).chains is None
    assert len(main.CHAINS)==5


def test_public_asgi_routes_are_only_read_only():
    routes={r.path for r in public_api.app.routes}
    assert routes=={'/api/health','/api/chains','/api/scan','/api/inventory/continue'}
    assert not any(x for x in routes if any(w in x for w in ('sign','send','revoke','transaction')))


def test_public_disabled_fails_closed(monkeypatch):
    monkeypatch.setenv('GUARDIAN_PUBLIC_ENABLE_SCAN','false')
    response=TestClient(public_api.app).post('/api/scan',json={'address':'0x'+'a'*40})
    assert response.status_code==503


def test_public_health_declares_no_wallet_signing():
    data=public_api.public_health()
    assert data['wallet_signing'] is False and data['revoke_endpoints'] is False
    assert data['universal_intelligence']['schema']=='guardian360.evidence.v3.0.dev1'
    assert data['universal_intelligence']['full_coverage_verified'] is False
