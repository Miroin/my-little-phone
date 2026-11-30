export interface SurpriseVersion{id:string;title:string;description:string;html:string;css:string;script:string;created_at:string;status:string}
const json=(value:unknown)=>JSON.stringify(value).replace(/</g,'\\u003c');

/** Opaque origin, no network, no access to host credentials or app storage. */
export function surpriseDocument(version:SurpriseVersion,token:string,data:Record<string,unknown>){
  const csp="default-src 'none'; script-src 'nonce-"+token+"'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; font-src 'none'; media-src 'none'; frame-src 'none'; worker-src 'none'; form-action 'none'; base-uri 'none'";
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${csp}"><meta name="viewport" content="width=device-width,initial-scale=1"><style>*{box-sizing:border-box}body{margin:0;padding:18px;background:#faf7f3;color:#39333f;font-family:system-ui,sans-serif;overflow-wrap:anywhere}button,input,select,textarea{font:inherit;max-width:100%}button{min-height:44px;cursor:pointer}canvas{max-width:100%}@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}${version.css}</style></head><body>${version.html}
<script nonce="${token}">(()=>{
const token=${json(token)};let failed=false,counter=0;const pending=new Map();
const send=(type,extra={})=>parent.postMessage({token,type,...extra},'*');
const fail=()=>{if(!failed){failed=true;send('failed')}};
addEventListener('error',fail);addEventListener('unhandledrejection',fail);
addEventListener('securitypolicyviolation',fail);
Object.defineProperty(window,'home',{value:Object.freeze({initialData:${json(data)},saveData(value){return new Promise((resolve,reject)=>{const id=++counter;const timer=setTimeout(()=>{pending.delete(id);reject(new Error('保存超时'))},10000);pending.set(id,{resolve,reject,timer});send('save',{id,value})})}})});
addEventListener('message',e=>{if(e.source!==parent||e.data?.token!==token||e.data?.type!=='saved')return;const p=pending.get(e.data.id);if(p){clearTimeout(p.timer);pending.delete(e.data.id);e.data.ok?p.resolve():p.reject(new Error('保存未完成'))}});
addEventListener('load',()=>setTimeout(()=>{if(!document.body.innerText.trim()||document.documentElement.scrollWidth>innerWidth+2)fail();if(!failed)send('ready')},2500));
})();</script>
<script nonce="${token}">${version.script}</script></body></html>`;
}
