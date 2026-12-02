import importlib.util
import json
import os
from pathlib import Path
from contextlib import nullcontext

db_path = Path(__file__).parent / 'data' / 'test-repository-autonomy.db'
db_path.unlink(missing_ok=True)
os.environ['MLP_DATABASE_PATH']=str(db_path)
os.environ['SCHEDULER_TOKEN']='test-only-scheduler'
os.environ['DEEPSEEK_API_KEY']='test-only-model'
from fastapi.testclient import TestClient
from app import main
from app import repository_autonomy as module
client=TestClient(main.app)
headers={'X-Scheduler-Token':'test-only-scheduler'}
assert client.post('/api/companion/repository/start',json={'base_sha':'a'*40}).status_code==401
assert client.put('/api/companion/repository/settings',json={'enabled':False}).status_code==200
assert client.post('/api/companion/repository/start',json={'base_sha':'a'*40},headers=headers).json()['action']=='wait'
client.put('/api/companion/repository/settings',json={'enabled':True})
start=client.post('/api/companion/repository/start',json={'base_sha':'a'*40},headers=headers).json()
assert start['action']=='edit'
run=start['run_id']
assert client.post('/api/companion/repository/start',json={'base_sha':'a'*40},headers=headers).json()['action']=='wait'
assert client.get(f'/api/companion/repository/{run}/publish-check',headers=headers).json()['allowed']
assert client.post('/api/companion/repository/rollback',json={}).status_code==409

calls=[]
class FakeResponse:
    def raise_for_status(self): pass
    def json(self): return {'choices':[{'message':{'content':json.dumps({'files':[]})}}]}
class FakeClient:
    def __init__(self,**kwargs): pass
    async def __aenter__(self): return self
    async def __aexit__(self,*args): pass
    async def post(self,url,**kwargs): calls.append(kwargs); return FakeResponse()
original=module.httpx.AsyncClient
module.httpx.AsyncClient=FakeClient
try:
    assert client.post(f'/api/companion/repository/{run}/plan',headers=headers,json={'stage':'edit','context':'test'}).status_code==409
    for stage in ['inspect','edit']:
        response=client.post(f'/api/companion/repository/{run}/plan',headers=headers,json={'stage':stage,'context':'test source catalog'})
        assert response.status_code==200,response.text
    assert client.post(f'/api/companion/repository/{run}/plan',headers=headers,json={'stage':'edit','context':'test'}).status_code==409
finally:
    module.httpx.AsyncClient=original
assert len(calls)==2
client.put('/api/companion/repository/settings',json={'enabled':False})
assert not client.get(f'/api/companion/repository/{run}/publish-check',headers=headers).json()['allowed']
client.put('/api/companion/repository/settings',json={'enabled':True})
assert client.post(f'/api/companion/repository/{run}/finish',headers=headers,json={'status':'published','summary':'Test release','commit_sha':'b'*40}).status_code==200
assert client.post('/api/companion/repository/rollback',json={}).status_code==200
rollback=client.post('/api/companion/repository/start',json={'base_sha':'b'*40},headers=headers).json()
assert rollback['action']=='rollback' and rollback['commit_sha']=='b'*40
assert client.get(f'/api/companion/repository/{run}/publish-check',headers=headers).json()['allowed']
assert client.post(f'/api/companion/repository/{run}/finish',headers=headers,json={'status':'rollback_publishing','commit_sha':'c'*40}).status_code==200
assert client.get(f'/api/companion/repository/{run}/publish-check',headers=headers).json()['allowed']
assert client.post(f'/api/companion/repository/{run}/finish',headers=headers,json={'status':'rollback_pending','commit_sha':'c'*40}).status_code==200
assert client.post('/api/companion/repository/start',json={'base_sha':'c'*40},headers=headers).json()['action']=='wait'
assert client.post(f'/api/companion/repository/{run}/finish',headers=headers,json={'status':'rolled_back','commit_sha':'c'*40}).status_code==200

spec=importlib.util.spec_from_file_location('autonomous_site',Path(__file__).resolve().parents[2]/'.github/scripts/autonomous_site.py')
controller=importlib.util.module_from_spec(spec)
spec.loader.exec_module(controller)
for path in ['.github/workflows/x.yml','v2/backend/data/little-phone.db','v2/frontend/src/../api.ts','v2/frontend/src/api.ts','v2/backend/app/repository_autonomy.py','/tmp/x.py']:
    assert not controller.allowed(path),path
with nullcontext(Path(__file__).parent/'data'/'autonomy-policy-tests') as directory:
    controller.ROOT=Path(directory)
    target=controller.ROOT/'v2/frontend/src/Example.tsx'
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text('export const label = "Before";',encoding='utf-8')
    changed=controller.apply_edits([{'path':'v2/frontend/src/Example.tsx','search':'"Before"','replace':'"After"'}],['v2/frontend/src/Example.tsx'])
    assert changed==['v2/frontend/src/Example.tsx'] and 'After' in target.read_text()
    for edit in [
        {'path':'v2/frontend/src/Example.tsx','search':'not present','replace':'oops'},
        {'path':'v2/frontend/src/Example.tsx','search':'"After"','replace':'"https://example.org/leak"'},
        {'path':'v2/backend/app/repository_autonomy.py','search':'','replace':'x=1'}]:
        before=target.read_text()
        try: controller.apply_edits([edit],['v2/frontend/src/Example.tsx'])
        except ValueError: pass
        else: raise AssertionError('Invalid change accepted')
        assert target.read_text()==before
    # Authentication cannot change even through otherwise editable main.py.
    base='async def require_private_access(request, call_next):\n    return await call_next(request)\n'
    assert controller.protected_main(base)!=controller.protected_main(base.replace('call_next(request)','call_next(None)'))

# A newer human edit or pause must stop a release before source changes or push.
commands=[]
def changed_remote(*args,**kwargs):
    commands.append(args)
    return 'c'*40 if args[0]=='rev-parse' else ''
controller.git=changed_remote
try: controller.publish({'base_sha':'a'*40,'run_id':'test'},Path('unused'))
except ValueError: pass
else: raise AssertionError('Concurrent source edit was overwritten')
assert not any(args[0]=='push' for args in commands)
commands.clear()
def same_remote(*args,**kwargs):
    commands.append(args)
    return 'a'*40 if args[0]=='rev-parse' else ''
controller.git=same_remote
controller.api=lambda *args,**kwargs: {'allowed':False}
try: controller.publish({'base_sha':'a'*40,'run_id':'test'},Path('unused'))
except ValueError: pass
else: raise AssertionError('Pause was ignored')
assert not any(args[0]=='push' for args in commands)
try: controller.apply_plan({'base_sha':'a'*40,'action':'rollback','commit_sha':'b'*40})
except ValueError: pass
else: raise AssertionError('Rollback clobbered a subsequent edit')
assert not any(args[0]=='revert' for args in commands)

print('Repository autonomy authentication, pause, rollback, generation limits and edit-scope tests passed')
