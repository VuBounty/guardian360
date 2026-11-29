'use strict';
const fs=require('fs'),vm=require('vm'),assert=require('assert'),path=require('path');
const root=process.argv[2] ? path.resolve(process.argv[2]) : path.join(__dirname,'payload');
const source=fs.readFileSync(path.join(root,'docs/app.js'),'utf8');
const listeners=new Map(),elements=new Map(),calls=[];
function make(id){
 const obj={id,value:'',innerHTML:'',textContent:'',hidden:id==='networkMenu',disabled:false,
  dataset:{},style:{},classList:{add(){},remove(){},toggle(){}},
  addEventListener(event,fn){listeners.set(id+':'+event,fn)},
  setAttribute(){},removeAttribute(){},focus(){},replaceChildren(){},appendChild(){},scrollIntoView(){},
  querySelectorAll(){return []},closest(){return null}};
 return obj;
}
const document={
  body:{classList:{add(){},remove(){},toggle(){}}},
  getElementById(id){if(!elements.has(id))elements.set(id,make(id));return elements.get(id)},
  querySelectorAll(){return []},querySelector(){return null},
  addEventListener(event,fn){listeners.set('document:'+event,fn)},
  createElement(tag){return make(tag)},
};
const window={GUARDIAN_API_URL:'http://127.0.0.1:8775',GUARDIAN_REQUIRED_API_VERSION:'2.6.1-public-readonly',GUARDIAN_REQUIRED_RELEASE_ID:'V31_FEEDBACK_PREVIEW_ONLY'};
const fetch=async(url,options)=>{
 if(url.endsWith('/api/health'))return {ok:true,json:async()=>({ok:true,version:window.GUARDIAN_REQUIRED_API_VERSION,scan_enabled:true,revoke_endpoints:false,wallet_signing:false,release_id:window.GUARDIAN_REQUIRED_RELEASE_ID,universal_intelligence:{schema:'guardian360.evidence.v3.0.dev1'}})};
 if(url.endsWith('/api/scan')){calls.push(JSON.parse(options.body));return {ok:false,status:503,json:async()=>({detail:'QA mock; no network request'})};}
 throw Error('Unexpected URL '+url);
};
const ctx={document,window,fetch,location:{hostname:'127.0.0.1',origin:'http://127.0.0.1:8776'},URL,setTimeout,clearTimeout,AbortController,Intl,Date,console};
vm.runInNewContext(source,ctx,{filename:'docs/app.js'});
const fire=(id,event,obj={})=>{const fn=listeners.get(id+':'+event);assert(fn,`Missing ${id}:${event}`);return fn(obj)};
const selected=(chain,checked)=>fire('networkOptions','change',{target:{dataset:{chain},checked,closest(){return this}}});
const scan=async()=>{await fire('scanForm','submit',{preventDefault(){}});return calls.at(-1)};
(async()=>{
 await new Promise(r=>setImmediate(r));
 assert.equal(document.getElementById('selectedCount').textContent,'(5 SELECTED)');
 document.getElementById('wallet').value='0xd8da6bf26964af9d7eed9e03e53415d37aa96045';
 selected('ethereum',false);
 assert.equal(document.getElementById('selectedCount').textContent,'(1 SELECTED)');
 assert.deepEqual([...((await scan()).chains)],['ethereum']);
 console.log('PASS default 5 -> click Ethereum -> only Ethereum requested');
 selected('base',true);
 assert.equal(document.getElementById('selectedCount').textContent,'(2 SELECTED)');
 assert.deepEqual([...((await scan()).chains)],['ethereum','base']);
 console.log('PASS add Base -> only Ethereum + Base requested');
 fire('selectAll','click');
 assert.deepEqual([...((await scan()).chains)],['bsc','ethereum','base','arbitrum','avalanche']);
 console.log('PASS ALL -> 5 networks requested');
 const previous=calls.length;
 fire('clearChains','click');
 assert.equal(document.getElementById('scanButton').disabled,true);
 await scan();
 assert.equal(calls.length,previous);
 console.log('PASS CLEAR -> no API scan request');
 console.log('V3.1 CHAIN SELECTION BEHAVIOR: 4/4 PASS');
})().catch(err=>{console.error(err);process.exitCode=1});
