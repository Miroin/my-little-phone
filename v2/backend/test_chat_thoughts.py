"""Missing monologues are generated immediately or on click, never gated by saving."""
import asyncio
import os
from pathlib import Path
from unittest.mock import AsyncMock, patch

path=Path(__file__).parent/'data/test-chat-thoughts.db'
if path.exists():path.unlink()
os.environ['MLP_DATABASE_PATH']=str(path)
os.environ['MLP_ACCESS_TOKEN']='thought-test-token'
from fastapi.testclient import TestClient
from app import main, chat_thoughts as thoughts

context=[{'role':'user','content':'今天一起散步吧'}]
with patch.object(thoughts,'generate_thought',AsyncMock(return_value='我也想多和她待一会儿。')) as generate:
    completed=asyncio.run(thoughts.complete_thought('好，一起去。',context))
    assert thoughts.split_thought(completed)==('好，一起去。','我也想多和她待一会儿。')
    generate.assert_awaited_once_with(context,'好，一起去。')
with patch.object(thoughts,'generate_thought',AsyncMock()) as generate:
    assert asyncio.run(thoughts.complete_thought(completed,context))==completed
    generate.assert_not_called()
with patch.object(thoughts,'generate_thought',AsyncMock(side_effect=RuntimeError('provider down'))):
    assert asyncio.run(thoughts.complete_thought('成功的正文',context))=='成功的正文'

with main.db() as c:
    c.execute("UPDATE identity_state SET context_since='2026-12-01' WHERE id=1")
    for id,speaker,text,stamp in [('before','user','今天一起散步吧','2026-12-03T01:00:00Z'),
                                  ('target','assistant','好，一起去。','2026-12-03T01:01:00Z'),
                                  ('future','user','后来的话不能影响之前的思绪','2026-12-03T01:02:00Z'),
                                  ('already','assistant',completed,'2026-12-03T01:03:00Z')]:
        c.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',(id,speaker,'text',text,stamp,None))
client=TestClient(main.app)
headers={'X-MLP-Access-Token':'thought-test-token'}
assert client.post('/api/messages/target/thought').status_code==401
with patch.object(main,'generate_thought',AsyncMock(return_value='我也想多和她待一会儿。')) as generate:
    response=client.post('/api/messages/target/thought',headers=headers)
    assert response.status_code==200 and response.json()['thought']=='我也想多和她待一会儿。'
    supplied=generate.await_args.args[0]
    assert any(m['content']=='今天一起散步吧' for m in supplied)
    assert all('后来的话不能影响' not in m['content'] for m in supplied)
    assert client.post('/api/messages/before/thought',headers=headers).status_code==404
    assert client.post('/api/messages/missing/thought',headers=headers).status_code==404
with patch.object(main,'generate_thought',AsyncMock()) as generate:
    assert client.post('/api/messages/already/thought',headers=headers).json()['thought']=='我也想多和她待一会儿。'
    generate.assert_not_called()
with patch.object(main,'generate_thought',AsyncMock(side_effect=RuntimeError())):
    assert client.post('/api/messages/target/thought',headers=headers).status_code==502
with main.db() as c:
    assert c.execute('SELECT text FROM messages WHERE id=?',('target',)).fetchone()['text']=='好，一起去。'
    assert c.execute('SELECT COUNT(*) FROM messages').fetchone()[0]==4
print('Immediate monologue fallback, no-save viewing, historical context, retry and authentication passed')

# Verify the streaming route actually emits generated thoughts before done.
class StreamResponse:
    is_error=False
    async def __aenter__(self):return self
    async def __aexit__(self,*args):pass
    async def aiter_lines(self):
        yield 'data: {"choices":[{"delta":{"content":"好，一起去。"}}]}'
        yield 'data: [DONE]'
class StreamClient:
    def __init__(self,**kwargs):pass
    async def __aenter__(self):return self
    async def __aexit__(self,*args):pass
    def stream(self,*args,**kwargs):return StreamResponse()
class ConnectedRequest:
    async def is_disconnected(self):return False
async def stream_result():
    response=await main.chat_stream(main.ChatRequest(text='测试散步',request_id='live-thought-fixture'),ConnectedRequest())
    return ''.join([chunk async for chunk in response.body_iterator])
with patch.dict(os.environ,{'DEEPSEEK_API_KEY':'test-only'}), patch.object(main.httpx,'AsyncClient',StreamClient), \
     patch.object(thoughts,'generate_thought',AsyncMock(return_value='我也想多和她待一会儿。')):
    streamed=asyncio.run(stream_result())
    assert '[[心绪]]我也想多和她待一会儿。[[/心绪]]' in streamed
    assert streamed.index('[[心绪]]') < streamed.index('event: done')
print('Streaming response includes the generated monologue before completion')
