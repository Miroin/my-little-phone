import './chatDeletion.css';
import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import type {CSSProperties,FormEvent,RefObject} from 'react';
import type {Message} from '../types';
import {useConversationScroll} from './useConversationScroll';
import {QuietIcon} from '../ui/QuietIcon';
import {Avatar} from './AvatarEditor';
import type {Avatars,AvatarSubject} from './AvatarEditor';
import {splitThought} from './chatThoughts';
import {thoughtKey,useMessageThoughts} from './useMessageThoughts';

type Appearance={paper:'paper'|'rose'|'dusk';image:string;veil:number};
const defaultAppearance:Appearance={paper:'paper',image:'',veil:78};
function readAppearance():Appearance{
  try{const saved=JSON.parse(localStorage.getItem('mlp_v2_chat_appearance')||'{}');return {paper:['paper','rose','dusk'].includes(saved.paper)?saved.paper:'paper',image:typeof saved.image==='string'&&/^data:image\/(png|jpeg|webp);base64,/.test(saved.image)?saved.image:'',veil:Number.isFinite(saved.veil)?Math.max(35,Math.min(95,saved.veil)):78};}catch{return defaultAppearance;}
}
function clock(value:string){const date=new Date(value);return Number.isNaN(date.getTime())?'':date.toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'});}
function messageTime(value:string,previous?:string){const date=new Date(value);if(Number.isNaN(date.getTime()))return '';const time=date.toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'});if(!previous)return time;const prev=new Date(previous);if(Number.isNaN(prev.getTime()))return time;return date.toDateString()===prev.toDateString()?time:date.toLocaleDateString('zh-CN',{month:'long',day:'numeric'})+' '+time;}
const DRAFT_KEY='mlp_v2_chat_draft';
function draftKey(scope:string){return DRAFT_KEY+':'+scope;}
function readDraft(scope:string):string{try{return localStorage.getItem(draftKey(scope))||localStorage.getItem(DRAFT_KEY)||'';}catch{return '';}}
function writeDraft(scope:string,value:string){try{const key=draftKey(scope);if(value)localStorage.setItem(key,value);else localStorage.removeItem(key);}catch{}}

export function PrivateChat({onDelete,deleting=false,companionName='未命名',avatars,onEditAvatar,messages,messagesRef,input,setInput,busy,error,retry,onRetry,onSubmit,onStop,onGallery,hasOlder,loadingOlder,onOlder,volume,transcripts,onTranscript,onRetryVoice,draftStatus,thoughtLoader}:{
  onDelete?:(scope:'selected'|'all',ids?:string[])=>Promise<number>;deleting?:boolean;
  companionName?:string;
  thoughtLoader?:(id:string)=>Promise<{thought:string;generated:boolean}>;
  avatars:Avatars;onEditAvatar:(subject:AvatarSubject)=>void;draftStatus?:string;messages:Message[];messagesRef:RefObject<HTMLDivElement|null>;input:string;setInput:(value:string)=>void;busy:boolean;error:string;retry:boolean;onRetry:()=>void;onSubmit:(event:FormEvent)=>void;onStop:()=>void;onGallery:()=>void;hasOlder:boolean;loadingOlder:boolean;onOlder:()=>void;volume:number;transcripts:string[];onTranscript:(id:string)=>void;onRetryVoice:(id:string)=>void;
}){
  const {openThoughts,expandedThoughts,collapsedThoughts,thoughts,toggleThought,closeThought,retryThought,toggleExpandedThought,toggleCollapsedThought,setAllThoughtsExpanded}=useMessageThoughts(messages,thoughtLoader);
  const expandableThoughts=messages.filter(message=>message.speaker==='assistant'&&message.kind!=='call_event'&&!message.id.startsWith('stream-')&&(splitThought(message.text).thought||thoughts[message.id]?.thought));
  const allThoughtsExpanded=expandableThoughts.length>0&&expandableThoughts.every(message=>expandedThoughts.has(thoughtKey(message)));
  function jumpThought(message:Message,direction:-1|1){const index=expandableThoughts.findIndex(item=>thoughtKey(item)===thoughtKey(message));const target=expandableThoughts[index+direction];if(!target)return;const targetKey=thoughtKey(target);if(!openThoughts.has(targetKey))toggleThought(target);requestAnimationFrame(()=>{const node=document.getElementById('thought-'+target.id);node?.scrollIntoView({block:'nearest',behavior:'smooth'});node?.focus({preventScroll:true});});}
  const [query,setQuery]=useState(''),[searchOpen,setSearchOpen]=useState(false),[selected,setSelected]=useState(''),[actionStatus,setActionStatus]=useState('');
  const [managing,setManaging]=useState(false),[checked,setChecked]=useState<string[]>([]),[deleteError,setDeleteError]=useState('');
  const deleteLocked=busy||deleting||loadingOlder;
  const chosen=checked.filter(id=>messages.some(m=>m.id===id));
  function toggleChecked(id:string){setChecked(values=>values.includes(id)?values.filter(v=>v!==id):[...values,id]);}
  async function remove(scope:'selected'|'all',ids=chosen){
    if(!onDelete||deleteLocked||(scope==='selected'&&!ids.length))return;
    if(!window.confirm(scope==='all'?'清空全部聊天记录？包含尚未加载的历史消息及其思绪、语音，无法撤销。长期记忆、人格和其他应用数据保留。':'确定删除选中的 '+ids.length+' 条聊天消息及其思绪、语音？无法撤销，长期记忆与人格保留。'))return;
    setDeleteError('');
    try{const count=await onDelete(scope,ids);setChecked([]);setSelected('');setActionStatus('已删除 '+count+' 条聊天记录');}
    catch(e){setDeleteError(e instanceof Error?e.message:'删除失败，请重试');}
  }
  const longPress=useRef<ReturnType<typeof setTimeout>|null>(null),pointerStart=useRef({x:0,y:0});
  const term=query.trim().toLocaleLowerCase();
  const visibleMessages=term?messages.filter(message=>message.text.toLocaleLowerCase().includes(term)):messages;
  const scroll=useConversationScroll(messages,messagesRef,Boolean(term));
  function cancelPress(){if(longPress.current)clearTimeout(longPress.current);longPress.current=null;}
  useEffect(()=>()=>cancelPress(),[]);
  async function copyText(text:string,label:string){try{await navigator.clipboard.writeText(text);setActionStatus(label);setSelected('');return;}catch{}try{const area=document.createElement('textarea');area.value=text;area.setAttribute('readonly','');area.style.position='fixed';area.style.opacity='0';document.body.appendChild(area);area.select();const ok=document.execCommand('copy');document.body.removeChild(area);if(ok){setActionStatus(label);setSelected('');return;}}catch{}setActionStatus('浏览器未允许复制，请长按文字选择复制。');}
  function fullMessageText(message:Message){const parts=message.speaker==='assistant'?splitThought(message.text):{dialogue:message.text,thought:''};const lines:string[]=[];if(parts.dialogue)lines.push(parts.dialogue);else if(message.text)lines.push(message.text);if(parts.thought)lines.push('【思绪】'+parts.thought);if(message.speaker==='user')lines.push('—— 我');else lines.push('—— '+companionName);return lines.join('\n');}
  async function copyMessage(message:Message){const text=message.speaker==='assistant'?splitThought(message.text).dialogue:message.text;await copyText(text,'已复制文字');}
  async function copyFullMessage(message:Message){await copyText(fullMessageText(message),'已复制全文');}
  function quoteMessage(message:Message){setInput('引用'+(message.speaker==='user'?'我':companionName)+'：\n「'+(message.speaker==='assistant'?splitThought(message.text).dialogue:message.text).slice(0,500)+'」\n\n'+input);setSelected('');setActionStatus('已放入引用，可编辑后发送');textarea.current?.focus();}
  const [appearance,setAppearance]=useState(readAppearance),[appearanceError,setAppearanceError]=useState('');
  const draftScope=companionName;
  const restored=useRef(false);
  const [draftRestored,setDraftRestored]=useState(false);
  useEffect(()=>{if(restored.current)return;restored.current=true;if(!input){const saved=readDraft(draftScope);if(saved){setInput(saved);setDraftRestored(true);}}},[]);
  useEffect(()=>{if(!restored.current)return;if(input.trim())writeDraft(draftScope,input);else writeDraft(draftScope,'');},[input,draftScope]);
  const textarea=useRef<HTMLTextAreaElement>(null),settings=useRef<HTMLDetailsElement>(null),picker=useRef<HTMLInputElement>(null);
  useLayoutEffect(()=>{if(textarea.current){const field=textarea.current;field.style.height='auto';const height=field.scrollHeight+2;field.style.height=`${Math.min(124,height)}px`;field.style.overflowY=height>124?'auto':'hidden';}},[input]);
  useEffect(()=>{const dismiss=(event:KeyboardEvent)=>{if(event.key==='Escape'&&settings.current)settings.current.open=false;};document.addEventListener('keydown',dismiss);return()=>document.removeEventListener('keydown',dismiss);},[]);
  function save(next:Appearance){try{localStorage.setItem('mlp_v2_chat_appearance',JSON.stringify(next));setAppearance(next);setAppearanceError('');}catch{setAppearanceError('这张照片太大，未能保存。请选一张更小的图片。');}}
  async function importBackground(file?:File){
    if(!file)return;
    if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>2*1024*1024){setAppearanceError('请选择 2 MB 以内的 JPG、PNG 或 WebP 图片。');return;}
    const reader=new FileReader();reader.onload=()=>save({...appearance,image:String(reader.result)});reader.onerror=()=>setAppearanceError('图片读取失败，请重新选择。');reader.readAsDataURL(file);
  }
  const wallpaperStyle={'--chat-image':appearance.image?`url("${appearance.image}")`:'none','--chat-veil':appearance.veil/100} as CSSProperties;
  return <section className={`chat-page private-chat correspondence paper-${appearance.paper}${appearance.image?' has-wallpaper':''}`} style={wallpaperStyle}>
    <div className="correspondence-toolbar"><span>JUST US</span>{onDelete&&<button type="button" aria-expanded={managing} onClick={()=>{setManaging(value=>!value);setChecked([]);setDeleteError('');}} disabled={deleting}>管理</button>}<button type="button" onClick={()=>onEditAvatar('shenyan')}>头像</button><button className="chat-search-toggle" type="button" aria-expanded={searchOpen} onClick={()=>{setSearchOpen(value=>!value);setQuery('');}}>查找</button><details ref={settings} className="chat-appearance"><summary aria-label="聊天背景设置"><QuietIcon name="palette"/><span>背景</span></summary><div className="appearance-panel">
      <div className="appearance-heading"><b>对话的底色</b><button type="button" aria-label="关闭背景设置" onClick={()=>{if(settings.current)settings.current.open=false;}}><QuietIcon name="close"/></button></div>
      <p>只改变这里的背景，聊天内容会保留。</p><div className="paper-swatches">{([['paper','奶油纸'],['rose','玫瑰雾'],['dusk','月光灰']] as const).map(([id,label])=><button type="button" key={id} aria-pressed={!appearance.image&&appearance.paper===id} onClick={()=>save({...appearance,paper:id,image:''})}><i className={`swatch-${id}`}/>{label}</button>)}</div>
      <input hidden ref={picker} type="file" accept="image/jpeg,image/png,image/webp" onChange={event=>{void importBackground(event.target.files?.[0]);event.target.value='';}}/>
      <button className="wallpaper-upload" type="button" onClick={()=>picker.current?.click()}><QuietIcon name="photo"/>使用自己的照片</button>
      {appearance.image&&<label className="wallpaper-veil">背景柔化 <span>{appearance.veil}%</span><input type="range" min="35" max="95" value={appearance.veil} onChange={event=>save({...appearance,veil:Number(event.target.value)})}/></label>}
      <small>保存在这台设备 · 不会上传照片</small>{appearanceError&&<p role="alert">{appearanceError}</p>}
    </div></details></div>
    <div className="conversation-body">
    {managing&&<div className="chat-record-manager" aria-label="聊天记录管理">
      <div><b>已选 {chosen.length} 条</b><button type="button" disabled={deleteLocked} onClick={()=>setChecked(visibleMessages.filter(m=>!m.id.startsWith('stream-')).map(m=>m.id))}>全选已加载</button><button type="button" onClick={()=>setChecked([])} disabled={deleting||!chosen.length}>取消选择</button></div>
      <p>删除聊天不会删除长期记忆或人格；接下来的对话将从新上下文开始。</p>
      <div><button className="chat-delete-action" type="button" disabled={deleteLocked||!chosen.length} onClick={()=>void remove('selected')}>{deleting?'正在删除…':'删除所选'}</button><button className="chat-delete-action" type="button" disabled={deleteLocked||!messages.length} onClick={()=>void remove('all')}>清空全部聊天</button></div>
      {busy&&<small>请等回复结束，或先停止回复，再删除。</small>}
    </div>}
    {deleteError&&<p className="chat-delete-error" role="alert">{deleteError}</p>}

      {searchOpen&&<div className="conversation-search"><input aria-label="查找已加载的聊天" placeholder="搜索已加载的对话" value={query} onChange={event=>setQuery(event.target.value)}/><small>{term?visibleMessages.length+' 条匹配 · ':''}仅搜索已加载记录</small>{hasOlder&&<button onClick={onOlder} disabled={loadingOlder}>{loadingOlder?'读取中…':'加载更早记录'}</button>}</div>}
    <div className="messages" ref={messagesRef} onScroll={scroll.onScroll}>
      {messages.length?<>{hasOlder&&<button className="load-older" onClick={onOlder} disabled={loadingOlder}>{loadingOlder?'正在读取…':'查看更早的对话'}</button>}{expandableThoughts.length>0&&<div className="thought-bulk-actions"><button type="button" onClick={()=>setAllThoughtsExpanded(!allThoughtsExpanded)}>{allThoughtsExpanded?'全部收起':'全部展开'}</button></div>}{visibleMessages.map((message,index)=>{const thoughtExpanded=expandedThoughts.has(thoughtKey(message));const parts=message.speaker==='assistant'?splitThought(message.text):{dialogue:message.text,thought:''};const sourceIndex=messages.findIndex(m=>m.id===message.id);const previous=messages[sourceIndex-1];return <div className={`message-entry ${message.speaker==='user'?'from-me':'from-him'}`} key={thoughtKey(message)}>
        {(sourceIndex<0||message.createdAt.slice(0,10)!==previous?.createdAt.slice(0,10))&&<div className="conversation-date">{Number.isNaN(Date.parse(message.createdAt))?'':new Date(message.createdAt).toLocaleDateString('zh-CN',{month:'long',day:'numeric'})}</div>}
        <div className="message-line">{managing&&!message.id.startsWith('stream-')&&<label className="chat-message-check"><input type="checkbox" aria-label={'选择消息 '+(index+1)} checked={chosen.includes(message.id)} disabled={deleteLocked} onChange={()=>toggleChecked(message.id)}/></label>}<Avatar subject={message.speaker==='user'?'user':'shenyan'} src={avatars[message.speaker==='user'?'user':'shenyan']} onEdit={()=>onEditAvatar(message.speaker==='user'?'user':'shenyan')} className="message-avatar"/><article className={message.speaker==='user'?'mine':''}
          onContextMenu={event=>{event.preventDefault();setSelected(message.id);}}
          onPointerDown={event=>{if(event.button!==0||message.id.startsWith('stream-')||(event.target as HTMLElement).closest('button,audio'))return;cancelPress();pointerStart.current={x:event.clientX,y:event.clientY};longPress.current=setTimeout(()=>setSelected(message.id),550);}}
          onPointerMove={event=>{if(Math.hypot(event.clientX-pointerStart.current.x,event.clientY-pointerStart.current.y)>10)cancelPress();}} onPointerUp={cancelPress} onPointerCancel={cancelPress} onPointerLeave={cancelPress}>
          {message.kind==='call_event'?<div className="chat-call-card"><span>☎</span><div><b>{message.text.startsWith('通话')?'语音通话':message.text}</b>{message.text.includes('·')&&<small>{message.text.split('·').slice(1).join('·').trim()}</small>}<em>{message.text.startsWith('通话')?'通话已结束':'来电记录'}</em></div></div>:message.kind==='voice'||message.voiceStatus?<div className="voice-message">{message.voiceStatus==='generating'?<span>正在生成语音…</span>:message.voiceStatus==='failed'?<><span>语音生成失败</span><button onClick={()=>onRetryVoice(message.id)}>重新生成</button></>:<audio controls preload="metadata" src={message.audioUrl} onPlay={event=>{event.currentTarget.volume=volume/100;}}/>}<button onClick={()=>onTranscript(message.id)}>{transcripts.includes(message.id)?'收起文字':'转文字'}</button>{transcripts.includes(message.id)&&<p>{parts.dialogue}</p>}</div>:<>{parts.dialogue}{message.id.startsWith('stream-')&&<i className="typing-caret"/>}</>}
        </article></div><div className="message-meta">{message.speaker==='assistant'&&message.kind!=='call_event'?<><button className="message-thought-toggle" type="button" aria-expanded={openThoughts.has(thoughtKey(message))} aria-controls={'thought-'+message.id} onClick={()=>toggleThought(message)} onKeyDown={event=>{if(event.key==='Escape'&&openThoughts.has(thoughtKey(message))){event.preventDefault();closeThought(message);}}}>思绪</button><small className="message-time">· {messageTime(message.createdAt,previous?.createdAt)}</small></>:<small className="message-time">{message.speaker==='assistant'?companionName:'你'} · {messageTime(message.createdAt,previous?.createdAt)}</small>}{!message.id.startsWith('stream-')&&<button className="message-more" type="button" aria-label={'消息操作 '+(index+1)} aria-expanded={selected===message.id} onClick={()=>setSelected(selected===message.id?'':message.id)}>···</button>}</div>{message.speaker==='assistant'&&openThoughts.has(thoughtKey(message))&&<div id={'thought-'+message.id} className={'message-thought'+(collapsedThoughts.has(thoughtKey(message))?' thought-collapsed':'')} role="region" aria-label="这条回复的思绪" tabIndex={-1} onKeyDown={event=>{if(event.key==='Escape'){event.preventDefault();closeThought(message);(event.currentTarget.parentElement?.querySelector('.message-thought-toggle') as HTMLElement|null)?.focus();}}}><div className="thought-head"><small>思绪</small><button className="thought-collapse" type="button" aria-expanded={!collapsedThoughts.has(thoughtKey(message))} aria-label={collapsedThoughts.has(thoughtKey(message))?'展开这条思绪':'收起这条思绪'} onClick={()=>toggleCollapsedThought(message)}>{collapsedThoughts.has(thoughtKey(message))?'展开':'收起'}</button><button className="thought-nav" type="button" aria-label="查看上一条思绪" disabled={expandableThoughts.findIndex(item=>thoughtKey(item)===thoughtKey(message))<=0} onClick={()=>jumpThought(message,-1)}>上一条</button><button className="thought-nav" type="button" aria-label="查看下一条思绪" disabled={expandableThoughts.findIndex(item=>thoughtKey(item)===thoughtKey(message))>=expandableThoughts.length-1} onClick={()=>jumpThought(message,1)}>下一条</button><button className="thought-close" type="button" aria-label="关闭这条思绪" onClick={()=>closeThought(message)}>关闭</button></div>{!collapsedThoughts.has(thoughtKey(message))&&<><p aria-live="polite" className={thoughtExpanded?'thought-expanded':''} onClick={()=>{if(!parts.thought&&thoughts[message.id]?.thought)toggleExpandedThought(message);}} style={{cursor:!parts.thought&&thoughts[message.id]?.thought?'pointer':undefined}} title={!parts.thought&&thoughts[message.id]?.thought?(thoughtExpanded?'点击收起全文':'点击展开全文'):undefined}>{parts.thought||thoughts[message.id]?.thought||(message.id.startsWith('stream-')?'正在写下这一刻的心里话…':thoughts[message.id]?.error||'正在生成这句话的心里话…')}</p>{!parts.thought&&thoughts[message.id]?.thought&&!thoughtExpanded&&<button className="thought-more" type="button" aria-expanded={false} onClick={()=>toggleExpandedThought(message)}>展开全文</button>}{thoughtExpanded&&<button className="thought-more" type="button" aria-expanded={true} onClick={()=>toggleExpandedThought(message)}>收起全文</button>}{thoughts[message.id]?.error&&<button type="button" onClick={()=>retryThought(message)}>重试思绪</button>}{thoughts[message.id]?.generated&&<small>根据这条回复当时的对话生成</small>}</>}</div>}{selected===message.id&&<div className="message-actions" role="group" aria-label="消息操作" onKeyDown={event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();setSelected('');(event.currentTarget.parentElement?.querySelector('.message-more') as HTMLElement|null)?.focus();}}}><button type="button" autoFocus onClick={()=>void copyMessage(message)}>复制文字</button><button type="button" onClick={()=>void copyFullMessage(message)}>复制全文</button><button type="button" onClick={()=>quoteMessage(message)}>引用回复</button><button type="button" onClick={()=>{setManaging(true);setChecked([message.id]);setSelected('');}}>多选</button>{onDelete&&<button type="button" className="chat-delete-action" disabled={deleteLocked} onClick={()=>void remove('selected',[message.id])}>删除</button>}<button type="button" onClick={()=>setSelected('')}>收起</button></div>}
      </div>})}</>:<div className="chat-empty"><div className="correspondence-seal"><Avatar subject="shenyan" src={avatars.shenyan} onEdit={()=>onEditAvatar('shenyan')}/><i><QuietIcon name="heart"/></i></div><small>A LITTLE CLOSER</small><b>把今天，说给我听。</b><p>那些小事，那些突然的念头。<br/>都可以从这里开始。</p><div className="chips"><button onClick={()=>{setInput('你在干嘛？');textarea.current?.focus();}}>你在干嘛？</button><button onClick={()=>{setInput('来陪我一会儿');textarea.current?.focus();}}>陪我一会儿</button></div></div>}
      {term&&!visibleMessages.length&&<p className="search-empty">已加载的对话里没有找到这段文字。</p>}
    </div>
    {!term&&scroll.away&&<button className="return-latest" type="button" onClick={scroll.toLatest}>{scroll.unread?'有新消息 · 回到底部':'回到最新消息'} ↓</button>}
    </div>
    <div className="chat-feedback" aria-live="polite">{actionStatus&&<span className="message-action-status">{actionStatus}</span>}{draftRestored&&<small className="draft-status">已恢复上次未发送的草稿</small>}{draftStatus&&<small className="draft-status">{draftStatus}</small>}{error?<p className="error">{error}{retry&&!busy&&<button className="retry-inline" onClick={onRetry}>重试</button>}</p>:busy?<span className="reply-status">陪伴对象正在回复<span>···</span></span>:null}</div>
    <form className="correspondence-composer" onSubmit={event=>{if(!busy&&!deleting&&input.trim()){setQuery('');scroll.follow.current=true;setActionStatus('');writeDraft(draftScope,'');}if(deleting){event.preventDefault();return;}onSubmit(event);}}><button type="button" className="round" aria-label="打开相册" onClick={onGallery}><QuietIcon name="photo"/></button><textarea ref={textarea} rows={1} aria-label="聊天消息" value={input} onChange={event=>{setInput(event.target.value);if(draftRestored)setDraftRestored(false);}} placeholder="想和他说点什么…" onKeyDown={event=>{if(event.key==='Enter'&&!event.shiftKey&&!event.nativeEvent.isComposing){event.preventDefault();event.currentTarget.form?.requestSubmit();}}}/>{busy?<button type="button" className="stop-send" onClick={onStop}>停止</button>:<button className="send-message" aria-label="发送消息" disabled={deleting||!input.trim()}><QuietIcon name="send"/></button>}</form>
  </section>;
}
