// Development-only fixture: real chat component, synthetic messages, no production API.
import React,{useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {PrivateChat} from '../src/chat/PrivateChat';
import {useChatViewport} from '../src/chat/useChatViewport';
import type {Message} from '../src/types';
import '../src/design-system.css';import '../src/styles.css';import '../src/settings.css';
import '../src/phase3.css';import '../src/phase4.css';import '../src/phase5.css';
import '../src/berry-theme.css';import '../src/usability.css';import '../src/quiet-spaces.css';
function Fixture(){
  useChatViewport();
  const [input,setInput]=useState(''),[messages,setMessages]=useState<Message[]>(()=>Array.from({length:40},(_,i)=>({
    id:`fixture-${i}`,speaker:i%2?'assistant':'user',kind:'text',createdAt:new Date(2026,11,1,12,i).toISOString(),
    text:i%2?`测试回复 ${i}，一起慢慢说。[[心绪]]这是第 ${i} 条独立的测试思绪。[[/心绪]]`:`测试消息 ${i}：长聊天记录不能挡住输入栏。`,
  })));
  const messagesRef=useRef<HTMLDivElement>(null);
  return <main className="phone-shell theme-berry page-chat"><header><span>布局验收 · 测试消息</span></header><PrivateChat
    avatars={{user:'',shenyan:''}} onEditAvatar={()=>{}} messages={messages} messagesRef={messagesRef}
    input={input} setInput={setInput} busy={false} error="" retry={false} onRetry={()=>{}} onStop={()=>{}}
    onSubmit={event=>{event.preventDefault();if(!input.trim())return;setMessages([...messages,{id:`sent-${Date.now()}`,speaker:'user',kind:'text',text:input,createdAt:new Date().toISOString()}]);setInput('');}}
    onGallery={()=>{}} hasOlder={false} loadingOlder={false} onOlder={()=>{}} volume={70}
    transcripts={[]} onTranscript={()=>{}} onRetryVoice={()=>{}}/></main>;
}
createRoot(document.getElementById('root')!).render(<Fixture/>);
