import assert from 'node:assert/strict';
import {createReplyPacer} from '../src/chat/replyPacer.ts';
import {splitThought} from '../src/chat/chatThoughts.ts';
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
assert.deepEqual(splitThought('我在。\n[[心绪]]想陪她。[[/心绪]]'),{dialogue:'我在。',thought:'想陪她。'});
assert.deepEqual(splitThought('[[voice]] 我在。\n【思绪】想陪她。'),{dialogue:'我在。',thought:'想陪她。'});
assert.equal(splitThought('我在。[[心').dialogue,'我在。');
assert.equal(splitThought('普通历史对话').thought,'');
for(const closing of ['[[/心绪]]','[[/思绪]]']){
  for(let length=1;length<closing.length;length++){
    assert.equal(splitThought('我在。[[心绪]]想陪她。'+closing.slice(0,length)).thought,'想陪她。');
  }
}
const output=[],controller=new AbortController();
const paced=createReplyPacer(text=>output.push(text),controller.signal,{initial:70,tick:10});
paced.append('你好');
const complete=paced.finish('你好呀');
await wait(25);assert.equal(output.length,0,'Must not flash an instant full reply');
await complete;assert.equal(output.at(-1),'你好呀');
assert.ok(output.length>1,'Short answers should still appear progressively');
const stop=new AbortController(),stopped=[];
const abortable=createReplyPacer(text=>stopped.push(text),stop.signal,{initial:70,tick:10});
const pending=abortable.finish('这条回复不应该再显示');
stop.abort();await assert.rejects(pending,{name:'AbortError'});
await wait(90);assert.equal(stopped.length,0);
const cached=[];const replay=createReplyPacer(text=>cached.push(text),new AbortController().signal,{initial:0,tick:5});
await replay.finish('已保存的回复');assert.equal(cached.at(-1),'已保存的回复');
console.log('Thought parsing, paced replies, cancellation and cached replies passed');
