"""Source-level public-boundary and internationalization guards, RC only."""
from pathlib import Path
import re
ROOT=Path(__file__).resolve().parents[1]
html=(ROOT/'docs/index.html').read_text(encoding='utf-8')
config=(ROOT/'docs/config.js').read_text(encoding='utf-8')
app=(ROOT/'docs/app.js').read_text(encoding='utf-8')
assert '<html lang="en">' in html
assert '@SpaceAIFinance. All rights reserved.' in html
assert 'NOT AUDITED' not in html
assert 'No independent security audit has been completed' in html
assert 'GUARDIAN_ENABLE_REVOKE_TRANSACTIONS = false' in config
assert '<script src="revoke.js' not in html
assert not (ROOT/'docs/revoke.js').exists(), 'Remove signing code from public Pages bundle'
assert 'Revoke · locked' in html
assert 'eth_sendTransaction' not in app
for f in ('docs/index.html','docs/app.js','docs/analytics.js','docs/admin.html','docs/readability.js'):
    source=(ROOT/f).read_text(encoding='utf-8')
    assert not re.search(r'[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđĐ]',source,re.I),f
print('ENGLISH, READ-ONLY & NO PUBLIC TX BUNDLE: PASS')
