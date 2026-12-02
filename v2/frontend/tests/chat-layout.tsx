// Development-only fixture: real chat component, synthetic messages, no production API.
import React,{useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {PrivateChat} from '../src/chat/PrivateChat';
import {useChatViewport} from '../src/chat/useChatViewport';
import type {Message} from '../src/types';
import '../src/design-system.css';import '../src/styles.css';import '../src/settings.css';
import '../src/phase3.css';import '../src/phase4.css';import '../src/phase5.css';
import '../src/berry-theme.css';import '../src/usability.css';import '../src/quiet-spaces.css';
let attempts=0;
async function fixtureThoughtLoader(id:string){
  if(id==='fixture-39'&&++attempts===1)throw new Error('测试：生成失败，可重试');
  return {thought:`${id} 的当下心里话，不需要先保存。`,generated:true};
}
function Fixture(){
  useChatViewport();
  const [input,setInput]=useState(''),[messages,setMessages]=useState<Message[]>(()=>Array.from({length:40},(_,i)=>({
    id:`fixture-${i}`,speaker:i%2?'assistant':'user',kind:'text',createdAt:new Date(2026,11,1,12,i).toISOString(),
    text:i===39?'这条回复漏写了思绪。':i%2?`测试回复 ${i}，一起慢慢说。[[心绪]]这是第 ${i} 条独立的测试思绪。[[/心绪]]`:`测试消息 ${i}：长聊天记录不能挡住输入栏。`,
  })));
  const messagesRef=useRef<HTMLDivElement>(null);
  return <main className="phone-shell theme-berry page-chat"><header><span>思绪验收 · 测试消息</span><button onClick={()=>setMessages(current=>[...current,{id:'stream-test',speaker:'assistant',kind:'text',text:'正在回复。',createdAt:new Date().toISOString()}])}>模拟回复</button><button onClick={()=>setMessages(current=>current.map(m=>m.id==='stream-test'?{...m,id:'final-test',uiId:'stream-test',text:'正在回复。[[心绪]]刚刚展开的心里话，结束后仍然可见。[[/心绪]]'}:m))}>完成回复</button></header><PrivateChat thoughtLoader={fixtureThoughtLoader}
    avatars={{user:'',shenyan:''}} onEditAvatar={()=>{}} messages={messages} messagesRef={messagesRef}
    input={input} setInput={setInput} busy={false} error="" retry={false} onRetry={()=>{}} onStop={()=>{}}
    onSubmit={event=>{event.preventDefault();if(!input.trim())return;setMessages([...messages,{id:`sent-${Date.now()}`,speaker:'user',kind:'text',text:input,createdAt:new Date().toISOString()}]);setInput('');}}
    onGallery={()=>{}} hasOlder={false} loadingOlder={false} onOlder={()=>{}} volume={70}
    transcripts={[]} onTranscript={()=>{}} onRetryVoice={()=>{}}/></main>;
}
createRoot(document.getElementById('root')!).render(<Fixture/>);
