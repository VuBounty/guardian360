// Static source-boundary regression; does not claim live browser QA.
const fs=require('fs'), assert=require('assert'), path=require('path');
const root=path.resolve(__dirname,'..'),html=fs.readFileSync(path.join(root,'docs/index.html'),'utf8');
const js=fs.readFileSync(path.join(root,'docs/app.js'),'utf8');
const css=fs.readFileSync(path.join(root,'docs/universal_v3.css'),'utf8');
let passed=0;function check(name,fn){fn();++passed;console.log('PASS '+name)}
check('One EXPLORE action',()=>assert.match(html,/id="scanButton"[\s\S]*?EXPLORE/));
check('One wallet-or-contract input',()=>assert.match(html,/id="wallet"/));
check('All five networks selected automatically',()=>assert.match(js,/new Set\(\['bsc','ethereum','base','arbitrum','avalanche'\]\)/));
check('Network picker visible on landing page',()=>{assert.match(css,/\.network\{display:block!important/);assert.doesNotMatch(css,/\.fieldlabel,\.network,\.consent-panel/)});
check('User explanation text escaped before insertion',()=>assert.match(js,/h\(words\.what_this_means\)/));
check('V3 evidence stylesheet included',()=>assert.match(html,/universal_v3\.css/));
check('No public revoke transaction script loaded',()=>assert.doesNotMatch(html,/<script[^>]+src=["']revoke\.js/));
check('No transaction-capable public script file',()=>assert(!fs.existsSync(path.join(root,'docs/revoke.js'))));
check('No wallet request API',()=>assert.doesNotMatch(js,/ethereum\.request|wallet_requestPermissions|eth_sendTransaction|eth_signTypedData/));
check('API must advertise V3 capability before scan allowed',()=>assert.match(js,/data.universal_intelligence\?\.schema/));
check('Continuation never hides stale plain-language evidence',()=>assert.match(js,/initial evidence and risk summary above has NOT been re-verified/));
check('Source HTML remains English',()=>assert.match(html,/<html lang="en">/));
console.log(`${passed}/${passed} V3 UI static tests PASS`);
