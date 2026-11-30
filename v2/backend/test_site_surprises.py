import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

test_db = Path(__file__).parent / 'data' / 'test-site-surprises.db'
test_db.parent.mkdir(exist_ok=True)
test_db.unlink(missing_ok=True)
os.environ['MLP_DATABASE_PATH'] = str(test_db)
os.environ['SCHEDULER_TOKEN'] = 'test-scheduler'
from fastapi.testclient import TestClient
from app import main
from app.site_surprises import validate_code

client = TestClient(main.app)
code = dict(title='测试计数器', description='点击累计次数', html='<button id="count">0</button>', css='button{padding:20px}', script="document.getElementById('count').onclick=()=>{};")
validate_code(code)
for html in ('<iframe></iframe>', '<script>alert(1)</script>', '<button onclick="bad()">按钮</button>', '<img src="https://example.com/x">'):
    try:
        validate_code(code | {'html':html})
        raise AssertionError('unsafe markup accepted')
    except ValueError: pass
assert client.get('/api/companion/site').json()['active'] is None
assert client.post('/api/companion/site/tick').status_code == 401
headers={'X-Scheduler-Token':'test-scheduler'}

class FakeResponse:
    def raise_for_status(self): pass
    def json(self): return {'choices':[{'message':{'content':json.dumps(code)}}]}
class FakeClient:
    def __init__(self,**kwargs): pass
    async def __aenter__(self): return self
    async def __aexit__(self,*args): pass
    async def post(self,*args,**kwargs): return FakeResponse()

with patch.dict(os.environ,{'DEEPSEEK_API_KEY':'test-only'}), patch.object(main.httpx,'AsyncClient',FakeClient):
    result=client.post('/api/companion/site/tick',headers=headers)
    assert result.status_code==200, result.text
    version=result.json()['id']
    assert client.post('/api/companion/site/tick',headers=headers).json()['action']=='wait'
    assert client.put('/api/companion/site/data/'+version,json={'value':{'count':1}}).status_code==409
    assert client.post('/api/companion/site/'+version+'/feedback',json={'ok':True}).json()['active']['id']==version
    assert client.put('/api/companion/site/data/'+version,json={'value':{'count':7}}).status_code==200
    assert client.get('/api/companion/site/data/'+version).json()['value']=={'count':7}
    assert client.put('/api/companion/site/data/'+version,json={'value':{'x':'a'*33000}}).status_code==413
    assert client.post('/api/companion/site/tick',headers=headers).json()['action']=='wait'
    # Fresh candidate fails; working old version and data remain intact.
    with main.db() as c:
        c.execute("INSERT INTO companion_site_versions VALUES('bad','candidate','bad','bad',?,?,?,?)",(code['html'],code['css'],code['script'],main.now()))
    assert client.post('/api/companion/site/bad/feedback',json={'ok':False}).json()['active']['id']==version
    with main.db() as c:
        c.execute("INSERT INTO companion_site_versions VALUES('new','candidate','new','new',?,?,?,?)",(code['html'],code['css'],code['script'],main.now()))
    assert client.post('/api/companion/site/new/feedback',json={'ok':True}).json()['active']['id']=='new'
    assert client.post('/api/companion/site/new/feedback',json={'ok':False}).json()['active']['id']==version
    assert client.get('/api/companion/site/data/'+version).json()['value']=={'count':7}
    client.put('/api/companion/site/settings',json={'enabled':False})
    assert client.post('/api/companion/site/tick',headers=headers).json()['reason']=='自主更新已暂停'
tables=client.get('/api/backups/export').json()['payload']['tables']
assert tables['companion_site_data'][0]['value_json']=='{"count": 7}'
assert tables['companion_site_settings'][0]['enabled']==0
assert tables['messages']==[]
print('autonomous candidate, rate limit, isolated persistence, activation, rollback and pause passed')
