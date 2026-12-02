/* Guardian 360: local-only theme preference, no network or account data. */
(()=>{'use strict';
 const key='g360.v32.theme';const media=window.matchMedia('(prefers-color-scheme: dark)');let choice='system';
 try{const saved=localStorage.getItem(key);if(['light','dark','system'].includes(saved))choice=saved;}catch{}
 function apply(){const mode=choice==='system'?(media.matches?'dark':'light'):choice;document.documentElement.dataset.g360Theme=mode;document.documentElement.style.colorScheme=mode;const select=document.getElementById('themeMode');if(select)select.value=choice;const meta=document.querySelector('meta[name="theme-color"]');if(meta)meta.content=mode==='dark'?'#0b1120':'#f5f7fa';}
 apply();function bind(){const select=document.getElementById('themeMode');if(!select)return;apply();select.addEventListener('change',()=>{if(!['light','dark','system'].includes(select.value))return;choice=select.value;try{localStorage.setItem(key,choice);}catch{}apply();});}
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',bind,{once:true});else bind();
 if(media.addEventListener)media.addEventListener('change',apply);else if(media.addListener)media.addListener(apply);
})();
