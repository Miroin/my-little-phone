import {useLayoutEffect,useRef,useState} from 'react';
import type {RefObject} from 'react';
import type {Message} from '../types';

export function useConversationScroll(messages:Message[],container:RefObject<HTMLDivElement|null>,searching:boolean){
  const follow=useRef(true),previous=useRef<{first?:string;last?:string;text?:string}>({});
  const [away,setAway]=useState(false),[unread,setUnread]=useState(false);
  function toLatest(){follow.current=true;setAway(false);setUnread(false);const node=container.current;if(node)node.scrollTop=node.scrollHeight;}
  function onScroll(){const node=container.current;if(!node)return;const near=node.scrollHeight-node.scrollTop-node.clientHeight<90;follow.current=near;setAway(!near);if(near)setUnread(false);}
  useLayoutEffect(()=>{
    const first=messages[0]?.id,last=messages.at(-1),before=previous.current;
    const prepended=before.first&&before.first!==first&&before.last===last?.id;
    const changed=before.last!==last?.id||before.text!==last?.text;
    if(!searching&&!prepended){if(follow.current)toLatest();else if(changed)setUnread(true);}
    previous.current={first,last:last?.id,text:last?.text};
  },[messages,searching]);
  return {onScroll,toLatest,away,unread,follow};
}
