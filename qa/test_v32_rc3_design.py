"""Source-level preservation and versioned-deployment boundary checks."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def test_separate_backend_binding_required():
    cfg=(ROOT/'docs/config.js').read_text(); app=(ROOT/'docs/app.js').read_text()
    assert "window.GUARDIAN_API_URL = '';" in cfg
    assert 'guardian360-vubounty-readonly.onrender.com' not in cfg
    assert "if(!API)throw Error('Independent V3.2 API is not configured')" in app
    assert 'data.release_id!==window.GUARDIAN_REQUIRED_RELEASE_ID' in app

def test_single_scanner_dual_core_and_local_theme():
    html=(ROOT/'docs/index.html').read_text(); theme=(ROOT/'docs/theme_v32.js').read_text();css=(ROOT/'docs/universal_v3.css').read_text()
    assert html.count('id="scanButton"')==html.count('id="wallet"')==1
    assert html.count('id="result-tab-contract"')==html.count('id="result-tab-assets"')==1
    assert 'g360.v32.theme' in theme and 'localStorage' in theme and 'matchMedia' in theme
    assert 'fetch(' not in theme and 'XMLHttpRequest' not in theme
    # Theme stylesheet defines no new font face or font family.
    assert '@font-face' not in css and 'data-g360-theme="light"' in css
