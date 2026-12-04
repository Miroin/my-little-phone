import {useEffect,useRef,useState} from 'react';
import {apiFetch,currentApiBase} from '../api';
import {surpriseDocument} from './surpriseFrame';
import type {SurpriseVersion} from './surpriseFrame';
import './companion.css';
import {RepositoryAutonomy} from './RepositoryAutonomy';

async function request(path:string,body?:unknown,method=body?'POST':'GET'){
  const response=await apiFetch(currentApiBase()+'/api/companion/'+path,{method,headers:body?{'Content-Type':'application/json'}:undefined,body:body?JSON.stringify(body):undefined});
  if(!response.ok)throw new Error(response.status===404?'服务器还没有更新到支持这个功能的版本。':response.status===401?'请先在服务连接中填写访问口令。':'暂时无法读取或保存，请稍后重试。');
  return response.json();
}
interface SiteState{active:SurpriseVersion|null;candidate:SurpriseVersion|null;enabled:boolean;last_error:string|null}
interface ClockState{activity_hint:string;local_time:string;drive:Record<string,number>;drive_display:Record<string,number>;circadian:{enabled:boolean;phase:string}}

function WorkFrame({version,probe,onResult}:{version:SurpriseVersion;probe:boolean;onResult:(ok:boolean)=>void}){
  const frame=useRef<HTMLIFrameElement>(null),token=useRef(crypto.randomUUID().replaceAll('-',''));
  const [source,setSource]=useState(''),[error,setError]=useState('');
  const report=useRef(onResult);report.current=onResult;
  useEffect(()=>{let live=true;request('site/data/'+version.id).then(result=>{if(live)setSource(surpriseDocument(version,token.current,result.value));}).catch(e=>{if(live)setError(e.message);});return()=>{live=false}},[version]);
  useEffect(()=>{
    if(!source)return;
    let done=false,lastSave=0;
    const timeout=window.setTimeout(()=>{if(!done){done=true;report.current(false)}},15000);
    const listener=async(event:MessageEvent)=>{
      if(event.source!==frame.current?.contentWindow||event.data?.token!==token.current)return;
      if(event.data.type==='failed'){if(!done||!probe){done=true;clearTimeout(timeout);report.current(false)}return;}
      if(event.data.type==='ready'&&!done){done=true;clearTimeout(timeout);if(probe)report.current(true);return;}
      if(event.data.type==='save'){
        const {id,value}=event.data;let ok=false;
        try{
          if(value===null||typeof value!=='object'||Array.isArray(value)||JSON.stringify(value).length>32768)throw new Error('invalid');
          if(!probe){if(Date.now()-lastSave<300)throw new Error('too frequent');lastSave=Date.now();await request('site/data/'+version.id,{value},'PUT');}ok=true;
        }catch{ok=false;}
        frame.current?.contentWindow?.postMessage({token:token.current,type:'saved',id,ok},'*');
      }
    };
    window.addEventListener('message',listener);return()=>{clearTimeout(timeout);window.removeEventListener('message',listener)};
  },[source,version.id,probe]);
  if(error)return <p role="alert">{error}</p>;
  return <iframe ref={frame} title={probe?'新作品自动检查':version.title} className={probe?'surprise-probe':'surprise-frame'} sandbox="allow-scripts" referrerPolicy="no-referrer" allow="camera 'none'; microphone 'none'; geolocation 'none'; clipboard-read 'none'; clipboard-write 'none'" srcDoc={source||undefined}/>;
}

export function CompanionSpace(){
  const [state,setState]=useState<SiteState|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  const handling=useRef(new Set<string>());
  const load=()=>{setError('');request('site').then(setState).catch(e=>setError(e.message));};
  useEffect(load,[]);
  async function feedback(version:SurpriseVersion,ok:boolean){
    const key=version.id+':'+ok;if(handling.current.has(key))return;handling.current.add(key);
    try{setState(await request('site/'+version.id+'/feedback',{ok}));}catch(e){setError((e as Error).message);handling.current.delete(key);}
  }
  async function toggle(){if(!state)return;setBusy(true);try{setState(await request('site/settings',{enabled:!state.enabled},'PUT'));}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
  return <section className="companion-space"><div className="companion-space-intro"><small>MADE BY SHEN YAN</small><h1>陪伴对象的工作室</h1><p>他对整个小手叽的改进，还有留给你的独立小作品。</p></div>
    <div className="companion-space-controls"><button onClick={load}>刷新作品</button><button disabled={!state||busy} onClick={()=>void toggle()}>{state?.enabled?'暂停自主更新':'继续自主更新'}</button></div>
    <RepositoryAutonomy/>
    {error&&<p role="alert">{error}</p>}{!state&&!error&&<p>正在打开他的作品…</p>}
    {state?.last_error&&<p role="status">{state.last_error}</p>}
    {state?.candidate&&state.enabled&&<><p role="status">有一份新作品，正在自动检查…</p><WorkFrame key={state.candidate.id+'-probe'} version={state.candidate} probe onResult={ok=>void feedback(state.candidate!,ok)}/></>}
    {state?.active?<><h2>{state.active.title}</h2><p>{state.active.description}</p><WorkFrame key={state.active.id} version={state.active} probe={false} onResult={ok=>void feedback(state.active!,ok)}/><small>更新于 {new Date(state.active.created_at).toLocaleString('zh-CN')}</small></>:state&&!state.candidate&&<div className="companion-space-empty"><h2>第一份惊喜还没送到</h2><p>自动调度接通后，他每天最多尝试制作一份。这里会展示真正生成并通过运行检查的作品。</p></div>}
    <small className="companion-space-note">作品独立运行，只保存自己的记录。更新不会改动聊天、记忆和小家存档；旧作品记录保留在完整备份中。</small>
  </section>;
}

export function LifeClockPanel(){
  const [state,setState]=useState<ClockState|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  useEffect(()=>{let live=true;const load=()=>request('life-state').then(value=>{if(live){setState(value);setError('')}}).catch(e=>{if(live)setError(e.message)});void load();const timer=setInterval(load,60000);return()=>{live=false;clearInterval(timer)}},[]);
  async function toggle(){if(!state)return;setBusy(true);try{setState(await request('life-clock',{enabled:!state.circadian.enabled},'PUT'));setError('')}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
  return <section className="life-clock-panel"><small>HIS DAILY RHYTHM</small><h3>陪伴对象的生活节奏</h3>{error&&<p role="alert">{error}</p>}{state&&<><p>{state.circadian.phase} · {state.activity_hint}</p><small>默认作息参考，实际活动以你们的对话为准。</small><button disabled={busy} onClick={()=>void toggle()}>{state.circadian.enabled?'关闭时辰影响':'开启时辰影响'}</button><div className="life-clock-drives">{([['attachment','亲近'],['curiosity','好奇'],['fatigue','疲惫']] as const).map(([key,label])=><label key={key}><span>{label}</span><span className="life-clock-meter" title={`事件状态 ${Math.round(state.drive[key]*100)}%，时辰后 ${Math.round(state.drive_display[key]*100)}%`}><i style={{width:state.drive_display[key]*100+'%'}}/><b style={{left:state.drive[key]*100+'%'}}/></span></label>)}</div><small>细线是事件状态，色条含轻微时辰影响。这是角色状态模拟。</small></>}</section>;
}
