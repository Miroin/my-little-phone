import {useEffect,useRef,useState} from 'react';
import type {Message} from '../types';
import {loadMessageThought} from '../api';
import {splitThought} from './chatThoughts';

type Thought={thought?:string;generated?:boolean;error?:string;loading?:boolean};
export const thoughtKey=(message:Message)=>message.uiId||message.id;
const OPEN_THOUGHTS_KEY='mlp_v2_open_message_thoughts';
const EXPANDED_THOUGHTS_KEY='mlp_v2_expanded_message_thoughts';
const COLLAPSED_THOUGHTS_KEY='mlp_v2_collapsed_message_thoughts';
const AUTO_THOUGHTS_KEY='mlp_v2_auto_message_thoughts';
function readAutoThoughts(){try{return localStorage.getItem(AUTO_THOUGHTS_KEY)!=='off';}catch{return true;}}
function writeAutoThoughts(enabled:boolean){try{if(enabled)localStorage.removeItem(AUTO_THOUGHTS_KEY);else localStorage.setItem(AUTO_THOUGHTS_KEY,'off');}catch{}}
function readCollapsedThoughts(){try{const saved=JSON.parse(localStorage.getItem(COLLAPSED_THOUGHTS_KEY)||'[]');return new Set<string>(Array.isArray(saved)?saved.filter((value):value is string=>typeof value==='string'):[]);}catch{return new Set<string>();}}
function writeCollapsedThoughts(values:Set<string>){try{if(values.size)localStorage.setItem(COLLAPSED_THOUGHTS_KEY,JSON.stringify([...values]));else localStorage.removeItem(COLLAPSED_THOUGHTS_KEY);}catch{}}
function readExpandedThoughts(){try{const saved=JSON.parse(localStorage.getItem(EXPANDED_THOUGHTS_KEY)||'[]');return new Set<string>(Array.isArray(saved)?saved.filter((value):value is string=>typeof value==='string'):[]);}catch{return new Set<string>();}}
function writeExpandedThoughts(values:Set<string>){try{if(values.size)localStorage.setItem(EXPANDED_THOUGHTS_KEY,JSON.stringify([...values]));else localStorage.removeItem(EXPANDED_THOUGHTS_KEY);}catch{}}
function readOpenThoughts(){try{const saved=JSON.parse(localStorage.getItem(OPEN_THOUGHTS_KEY)||'[]');return new Set<string>(Array.isArray(saved)?saved.filter((value):value is string=>typeof value==='string'):[]);}catch{return new Set<string>();}}
function writeOpenThoughts(values:Set<string>){try{if(values.size)localStorage.setItem(OPEN_THOUGHTS_KEY,JSON.stringify([...values]));else localStorage.removeItem(OPEN_THOUGHTS_KEY);}catch{}}
export function useMessageThoughts(messages:Message[],loader=loadMessageThought){
  const [openThoughts,setOpenThoughts]=useState<Set<string>>(readOpenThoughts);
  const [expandedThoughts,setExpandedThoughts]=useState<Set<string>>(readExpandedThoughts);
  const [collapsedThoughts,setCollapsedThoughts]=useState<Set<string>>(readCollapsedThoughts);
  const [thoughts,setThoughts]=useState<Record<string,Thought>>({});
  const [autoThoughts,setAutoThoughts]=useState<boolean>(readAutoThoughts);
  const pending=useRef(new Set<string>()),mounted=useRef(true);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;};},[]);
  useEffect(()=>{writeOpenThoughts(openThoughts);},[openThoughts]);
  useEffect(()=>{writeExpandedThoughts(expandedThoughts);},[expandedThoughts]);
  useEffect(()=>{writeCollapsedThoughts(collapsedThoughts);},[collapsedThoughts]);
  useEffect(()=>{writeAutoThoughts(autoThoughts);},[autoThoughts]);
  useEffect(()=>{const keys=new Set(messages.map(thoughtKey));setOpenThoughts(current=>{let changed=false;const next=new Set<string>();for(const key of current){if(keys.has(key))next.add(key);else changed=true;}return changed?next:current;});},[messages]);
  function toggleThought(message:Message){const id=thoughtKey(message);setOpenThoughts(current=>{const next=new Set(current);if(next.has(id))next.delete(id);else next.add(id);return next;});}
  function skipThought(message:Message){const id=thoughtKey(message);setOpenThoughts(current=>{if(!current.has(id))return current;const next=new Set(current);next.delete(id);return next;});setThoughts(current=>{if(!current[message.id]?.loading)return current;const next={...current};delete next[message.id];return next;});pending.current.delete(message.id);}
  function toggleAutoThoughts(){setAutoThoughts(value=>!value);}
  function closeThought(message:Message){const id=thoughtKey(message);setOpenThoughts(current=>{if(!current.has(id))return current;const next=new Set(current);next.delete(id);return next;});}
  function retryThought(message:Message){setThoughts(current=>{const next={...current};delete next[message.id];return next;});}
  function toggleExpandedThought(message:Message){const id=thoughtKey(message);setExpandedThoughts(current=>{const next=new Set(current);if(next.has(id))next.delete(id);else next.add(id);return next;});}
  function setThoughtExpanded(message:Message,expanded:boolean){const id=thoughtKey(message);setExpandedThoughts(current=>{const has=current.has(id);if(has===expanded)return current;const next=new Set(current);if(expanded)next.add(id);else next.delete(id);return next;});}
  function toggleCollapsedThought(message:Message){const id=thoughtKey(message);setCollapsedThoughts(current=>{const next=new Set(current);if(next.has(id))next.delete(id);else next.add(id);return next;});}
  function setAllThoughtsExpanded(expanded:boolean){const ids=messages.filter(message=>message.speaker==='assistant'&&message.kind!=='call_event'&&!message.id.startsWith('stream-')&&(splitThought(message.text).thought||thoughts[message.id]?.thought)).map(thoughtKey);setExpandedThoughts(current=>{const next=new Set(current);for(const id of ids){if(expanded)next.add(id);else next.delete(id);}return next;});}
  useEffect(()=>{
    if(!autoThoughts)return;
    for(const message of messages){
      if(!openThoughts.has(thoughtKey(message))||message.id.startsWith('stream-')||message.kind==='call_event'||splitThought(message.text).thought||thoughts[message.id]||pending.current.has(message.id))continue;
      pending.current.add(message.id);
      setThoughts(current=>({...current,[message.id]:{loading:true}}));
      loader(message.id).then(value=>{if(mounted.current)setThoughts(current=>({...current,[message.id]:value}));},error=>{if(mounted.current)setThoughts(current=>({...current,[message.id]:{error:error instanceof Error?error.message:'思绪暂时没生成出来，请重试'}}));}).finally(()=>pending.current.delete(message.id));
    }
  },[messages,openThoughts,thoughts,loader,autoThoughts]);
  return {openThoughts,expandedThoughts,collapsedThoughts,thoughts,autoThoughts,toggleAutoThoughts,skipThought,toggleThought,closeThought,retryThought,toggleExpandedThought,setThoughtExpanded,toggleCollapsedThought,setAllThoughtsExpanded};
}
