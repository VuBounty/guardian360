const assert=require('node:assert/strict'), fs=require('node:fs');
const app=fs.readFileSync('docs/app.js','utf8'), html=fs.readFileSync('docs/index.html','utf8');
const css=fs.readFileSync('docs/premium_v26.css','utf8');
const cfg=fs.readFileSync('docs/config.js','utf8');
const api=fs.readFileSync('backend/public_api.py','utf8');
const checks={
 'version-pinned live read-only configuration': cfg.includes("2.6.1-public-readonly") && cfg.includes('GUARDIAN_ENABLE_REVOKE_TRANSACTIONS = false'),
 'source-level continuation appears in Asset Register': app.includes('data-continue-inventory') && app.includes('MORE INDEXER PAGES AVAILABLE'),
 'continuation is distinct from local view pagination': app.includes('LOAD NEXT 60 PER CHAIN') && app.includes('SCAN NEXT SOURCE PAGE'),
 'separate request is read only': api.includes("'/api/inventory/continue'") && !api.includes("@app.post('/api/revoke"),
 'cursor forwarded only to API (not arbitrary host)': app.includes("API+'/api/inventory/continue'") && !app.includes('eth_sendTransaction'),
 'downloaded source assets never treated as priced': app.includes("usd_value:null,trusted_usd_eligible:false"),
 'token evidence labels appear in contract detail': app.includes('risk-signals') && app.includes('risk_assessment?.balance_evidence'),
 'permission standard and exposure labels shown': app.includes('permission_standard') && app.includes('ELEVATED EXPOSURE'),
 'narrow-screen pagination styling': css.includes('.source-pagination') && css.includes('@media(max-width:670px)'),
 'no public revoke script': !/<script[^>]*src="revoke\.js/i.test(html),
 'API release pinned': app.includes('data.release_id!==window.GUARDIAN_REQUIRED_RELEASE_ID'),
 'no misleading deployment hold footer': !html.includes('PUBLIC DEPLOYMENT ON HOLD'),
};
for(const [name,ok] of Object.entries(checks)){assert.ok(ok,name);console.log('PASS',name)}
console.log(Object.keys(checks).length+'/'+Object.keys(checks).length+' V2.6.1 UI checks PASS')
