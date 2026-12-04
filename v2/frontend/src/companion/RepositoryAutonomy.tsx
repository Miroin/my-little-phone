import {useEffect,useState} from 'react';
import {apiFetch,currentApiBase} from '../api';
interface Run{id:string;status:string;summary:string;commit_sha:string|null;updated_at:string}
interface State{enabled:boolean;runs:Run[];revision:string}
const labels:Record<string,string>={running:'正在修改与测试',publishing:'正在备份与发布',failed:'本次没有发布',unchanged:'今天保留原样',published:'代码已发布，等待部署',deployed:'网站已更新',deployment_pending:'等待服务器更新',rollback_requested:'等待撤销网站改动，已暂停更新',rollback_publishing:'正在发布撤销结果',rollback_pending:'撤销代码已发布，等待上线',rolled_back:'网站改动已撤销'};
export function RepositoryAutonomy(){
  const [state,setState]=useState<State|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  async function request(path='',body?:unknown,method='POST'){
    const response=await apiFetch(currentApiBase()+'/api/companion/repository'+path,{method:body===undefined?'GET':method,headers:body===undefined?undefined:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
    if(!response.ok)throw new Error(response.status===404?'服务器尚未接通网站自主更新。':response.status===401?'请先连接你的小手叽服务。':(await response.json().catch(()=>null))?.detail||'暂时无法更新状态。');
    return response.json() as Promise<State>;
  }
  useEffect(()=>{let live=true;const load=()=>request().then(value=>{if(live){setState(value);setError('')}}).catch(e=>{if(live)setError(e.message)});void load();const timer=setInterval(load,30000);return()=>{live=false;clearInterval(timer)}},[]);
  async function act(path:string,body:unknown,method='POST'){setBusy(true);try{setState(await request(path,body,method));setError('')}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
  return <section className="repository-autonomy"><small>THIS PLACE, HIS IDEAS</small><h2>他在照顾整个小手叽</h2><p>陪伴对象可以自己改进桌面、聊天和其他应用的功能与界面。每次先测试、再备份和发布，你不用逐次批准。</p>
    {error&&<p role="alert">{error}</p>}{state&&<><div className="companion-space-controls"><button disabled={busy} onClick={()=>void act('/settings',{enabled:!state.enabled},'PUT')}>{state.enabled?'暂停网站自主修改':'继续网站自主修改'}</button><button disabled={busy||!state.runs.some(r=>['published','deployed','deployment_pending'].includes(r.status))||state.runs.some(r=>['running','publishing','rollback_requested','rollback_publishing','rollback_pending'].includes(r.status))} onClick={()=>void act('/rollback',{})}>撤销最近一次网站改动</button></div>
    <small>{state.enabled?'已允许自主修改':'自主修改已暂停'} · 每天最多尝试一次；撤销会在下次调度执行，只处理网站代码，聊天、思绪和存档保留。</small>
    {state.runs.length?<ol className="repository-history">{state.runs.map(run=><li key={run.id}><strong>{labels[run.status]||run.status}</strong><p>{run.summary||'执行记录会在本次结束后补上。'}</p><small>{new Date(run.updated_at).toLocaleString('zh-CN')}{run.commit_sha&&` · ${run.commit_sha.slice(0,7)}`}</small></li>)}</ol>:<p>还没有自主代码更新记录。接通发布流程后的第一次修改会记录在这里。</p>}</>}
    <small>聊天、记忆和小家存档保留；密钥、登录权限与发布检查不参与自由修改。</small>
  </section>;
}
