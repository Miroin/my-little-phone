import {useEffect,useRef,useState} from 'react';
import type {Message} from '../types';
import {loadMessageThought} from '../api';
import {splitThought} from './chatThoughts';

type Thought={thought?:string;generated?:boolean;error?:string;loading?:boolean};
export const thoughtKey=(message:Message)=>message.uiId||message.id;
const OPEN_THOUGHTS_KEY='mlp_v2_open_message_thoughts';
function readOpenThoughts(){try{const saved=JSON.parse(localStorage.getItem(OPEN_THOUGHTS_KEY)||'[]');return new Set<string>(Array.isArray(saved)?saved.filter((value):value is string=>typeof value==='string'):[]);}catch{return new Set<string>();}}
function writeOpenThoughts(values:Set<string>){try{if(values.size)localStorage.setItem(OPEN_THOUGHTS_KEY,JSON.stringify([...values]));else localStorage.removeItem(OPEN_THOUGHTS_KEY);}catch{}}
export function useMessageThoughts(messages:Message[],loader=loadMessageThought){
  const [openThoughts,setOpenThoughts]=useState<Set<string>>(readOpenThoughts);
  const [thoughts,setThoughts]=useState<Record<string,Thought>>({});
  const pending=useRef(new Set<string>()),mounted=useRef(true);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;};},[]);
  useEffect(()=>{writeOpenThoughts(openThoughts);},[openThoughts]);
  useEffect(()=>{const keys=new Set(messages.map(thoughtKey));setOpenThoughts(current=>{let changed=false;const next=new Set<string>();for(const key of current){if(keys.has(key))next.add(key);else changed=true;}return changed?next:current;});},[messages]);
  function toggleThought(message:Message){const id=thoughtKey(message);setOpenThoughts(current=>{const next=new Set(current);if(next.has(id))next.delete(id);else next.add(id);return next;});}
  function closeThought(message:Message){const id=thoughtKey(message);setOpenThoughts(current=>{if(!current.has(id))return current;const next=new Set(current);next.delete(id);return next;});}
  function retryThought(message:Message){setThoughts(current=>{const next={...current};delete next[message.id];return next;});}
  useEffect(()=>{
    for(const message of messages){
      if(!openThoughts.has(thoughtKey(message))||message.id.startsWith('stream-')||message.kind==='call_event'||splitThought(message.text).thought||thoughts[message.id]||pending.current.has(message.id))continue;
      pending.current.add(message.id);
      setThoughts(current=>({...current,[message.id]:{loading:true}}));
      loader(message.id).then(value=>{if(mounted.current)setThoughts(current=>({...current,[message.id]:value}));},error=>{if(mounted.current)setThoughts(current=>({...current,[message.id]:{error:error instanceof Error?error.message:'思绪暂时没生成出来，请重试'}}));}).finally(()=>pending.current.delete(message.id));
    }
  },[messages,openThoughts,thoughts,loader]);
  return {openThoughts,thoughts,toggleThought,closeThought,retryThought};
}
