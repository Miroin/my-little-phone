"""Trusted release controller. Generated source never runs in the publishing job."""
from __future__ import annotations
import ast
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
PROTECTED = {'v2/frontend/src/api.ts', 'v2/backend/app/backup.py',
    'v2/backend/app/cloud_snapshot.py', 'v2/backend/app/repository_autonomy.py',
    'v2/frontend/src/companion/RepositoryAutonomy.tsx'}


def git(*args, env=None):
    return subprocess.run(['git', *args], cwd=ROOT, env=env, check=True, capture_output=True, text=True).stdout.strip()


def allowed(path):
    p = PurePosixPath(path)
    return (not p.is_absolute() and '\\' not in path and ':' not in path and '..' not in p.parts
        and path not in PROTECTED and not any(part.startswith('.') for part in p.parts)
        and ((path.startswith('v2/frontend/src/') and p.suffix in {'.ts','.tsx','.css'})
             or (path.startswith('v2/backend/app/') and p.suffix == '.py')))


def source_path(path):
    if not allowed(path):
        raise ValueError('The proposed file is outside application source')
    dest = ROOT / path
    if not dest.resolve().is_relative_to(ROOT.resolve()) or any(p.is_symlink() for p in [dest, *dest.parents]):
        raise ValueError('Symlinks are not editable')
    return dest


def protected_main(text):
    tree = ast.parse(text)
    keep = {'require_private_access', 'db', 'health', 'sync_cloud_backup'}
    result = {n.name: ast.dump(n, include_attributes=False) for n in tree.body
        if isinstance(n, (ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in keep}
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t,ast.Name) and t.id in
            {'ROOT','DB_PATH','AUDIO_PATH','MEDIA_PATH','app'} for t in node.targets):
            result[ast.unparse(node.targets[0])] = ast.dump(node, include_attributes=False)
    return result


def apply_edits(edits, selected):
    if not isinstance(edits,list) or len(edits)>12:
        raise ValueError('Invalid edit count')
    updates, originals = {}, {}
    for edit in edits:
        if set(edit) != {'path','search','replace'} or not all(isinstance(v,str) for v in edit.values()):
            raise ValueError('Invalid edit structure')
        path, search, replacement = edit['path'], edit['search'], edit['replace']
        dest = source_path(path)
        if len(replacement)>60000:
            raise ValueError('Edit too large')
        if path not in originals:
            originals[path] = dest.read_text(encoding='utf-8') if dest.exists() else None
        if dest.exists() and path not in selected:
            raise ValueError('Cannot edit source that was not inspected')
        current = updates.get(path, originals[path])
        if current is None:
            if search or not replacement.strip():
                raise ValueError('Invalid new source file')
            updates[path] = replacement
        else:
            if not search or current.count(search) != 1:
                raise ValueError('Replacement must match exactly once')
            updates[path] = current.replace(search,replacement,1)
    # Validate every file before writing any. This is a scope guard, not a proof of code safety.
    for path, text in updates.items():
        original = originals[path]
        if not text.strip() or (original and len(text)<len(original)*.7):
            raise ValueError('Large deletions are not autonomous changes')
        if path.endswith('.py'):
            ast.parse(text)
        if path == 'v2/backend/app/main.py' and protected_main(text)!=protected_main(original):
            raise ValueError('Authentication, storage and health foundations must remain intact')
        # Reject new obvious secret access/process execution/destructive SQL and external hosts.
        for edit in [e for e in edits if e['path']==path]:
            for pattern in [r'https?://',r'\bos\.(?:getenv|environ)',r'\bsubprocess\b',r'\b(?:eval|exec|__import__)\s*\(',r'\bDROP\s+TABLE\b',r'\bTRUNCATE\b',r'\blocalStorage\.clear\s*\(']:
                if len(re.findall(pattern,edit['replace'],re.I))>len(re.findall(pattern,edit['search'],re.I)):
                    raise ValueError('Change requires capabilities outside ordinary website editing')
    for path, text in updates.items():
        dest = source_path(path)
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_text(text,encoding='utf-8',newline='\n')
    return sorted(updates)


def api(path, body=None):
    base = os.environ['BACKEND_URL'].rstrip('/')
    if not base.startswith('https://'):
        raise ValueError('Release backend must use HTTPS')
    req = urllib.request.Request(base+path, data=json.dumps(body).encode() if body is not None else None,
        headers={'Content-Type':'application/json','X-Scheduler-Token':os.environ['SCHEDULER_TOKEN']})
    with urllib.request.urlopen(req,timeout=130) as response:
        return json.load(response)


def finish(plan,status,summary,commit=None):
    return api('/api/companion/repository/'+plan['run_id']+'/finish',
        {'status':status,'summary':summary[:600],'commit_sha':commit})


def prepare(destination):
    base = git('rev-parse','HEAD')
    state = api('/api/companion/repository')
    for previous in state['runs']:
        if previous['status'] not in {'published','deployment_pending','publishing'}:
            continue
        if previous.get('commit_sha') == base and state.get('revision') == base:
            try:
                with urllib.request.urlopen('https://miroin.github.io/my-little-phone/v2-preview/revision.json?t='+base,timeout=20) as response:
                    live_page = json.load(response)
                if live_page.get('run') == previous['id']:
                    finish({'run_id':previous['id']},'deployed',previous['summary'],base)
                    backup()
            except Exception:
                pass
    plan = api('/api/companion/repository/start',{'base_sha':base}) | {'base_sha':base}
    destination.write_text(json.dumps(plan),encoding='utf-8')
    if plan['action']=='edit':
        try:
            files = [p for p in git('ls-files').splitlines() if allowed(p)]
            catalog = [{'path':p,'characters':len((ROOT/p).read_text(encoding='utf-8'))} for p in files]
            selected = api('/api/companion/repository/'+plan['run_id']+'/plan',
                {'stage':'inspect','context':json.dumps({'project':'小手叽：聊天、通话、音乐、日记、记忆、日历、相册、主题和六个房间的小家。完善现有功能，避免反复更换美术。','files':catalog},ensure_ascii=False)})
            paths = selected.get('files',[])
            if not isinstance(paths,list) or len(paths)>8 or any(p not in files for p in paths):
                raise ValueError('Invalid source selection')
            content = {p:(ROOT/p).read_text(encoding='utf-8') for p in paths}
            context = json.dumps({'goal':str(selected.get('summary',''))[:600],'files':content},ensure_ascii=False)
            if len(context)>185000:
                raise ValueError('Selected source exceeds context budget; nothing was truncated')
            result = api('/api/companion/repository/'+plan['run_id']+'/plan',{'stage':'edit','context':context}) if paths else {'edits':[]}
            edits = result.get('edits',[])
            changed = apply_edits(edits,paths)
            plan.update(edits=edits,selected=paths,changed=changed,summary=str(result.get('summary','自主完善网站'))[:500])
            if not changed:
                plan['action']='wait'
                finish(plan,'unchanged','这次保留原样，没有需要发布的修改。')
        except Exception:
            finish(plan,'failed','代码生成或范围检查未通过，现有网站没有改变。')
            raise
    destination.write_text(json.dumps(plan,ensure_ascii=False),encoding='utf-8')
    with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as output:
        output.write('action='+plan['action']+'\n')


def apply_plan(plan):
    if git('rev-parse','HEAD')!=plan['base_sha']:
        raise ValueError('Source revision changed')
    if plan['action']=='rollback':
        target=plan['commit_sha']
        if not re.fullmatch('[0-9a-f]{40}',target):
            raise ValueError('Invalid rollback revision')
        git('merge-base','--is-ancestor',target,plan['base_sha'])
        if len(git('rev-list','--parents','-n','1',target).split()) != 2:
            raise ValueError('Only a single-parent autonomous change can be undone')
        if not git('log','-1','--format=%s',target).startswith(('Companion: ', 'Shenyan: ')):
            raise ValueError('Not an autonomous commit')
        paths=git('diff-tree','--no-commit-id','--name-only','-r',target).splitlines()
        if any(not (allowed(p) or p.startswith('v2-preview/')) for p in paths):
            raise ValueError('Rollback target includes protected files')
        sources=[p for p in paths if allowed(p)]
        if not sources:
            raise ValueError('No application source to undo')
        # Reverse only this change; retain later edits and rebuild current assets.
        patch=subprocess.check_output(['git','diff','--binary',target+'^',target,'--',*sources],cwd=ROOT)
        subprocess.run(['git','apply','--reverse','--3way'],input=patch,cwd=ROOT,
                       check=True,capture_output=True)
    else:
        apply_edits(plan['edits'],plan['selected'])


def backup():
    value=api('/api/cloud-backup/sync',{})
    if value.get('configured') is not True or value.get('uploaded',0)<=0:
        raise ValueError('No verified fresh backup; release stopped')


def trigger_backend_deploy():
    hook = os.getenv('RENDER_DEPLOY_HOOK', '').strip()
    if not hook.startswith('https://api.render.com/deploy/'):
        raise ValueError('Missing or unexpected deployment hook')
    with urllib.request.urlopen(urllib.request.Request(hook, data=b''), timeout=30) as response:
        response.read()


def recover_deployment():
    """Retry a verified published release, never generate or execute application code."""
    state = api('/api/companion/repository')
    pending = next((r for r in state['runs'] if r['status'] in
                    {'published', 'deployment_pending', 'publishing', 'rollback_publishing', 'rollback_pending'} and r.get('commit_sha')), None)
    undo = bool(pending and pending['status'].startswith('rollback_'))
    if not pending or (not state['enabled'] and not undo):
        print('No active pending deployment.')
        return
    base = git('rev-parse', 'HEAD')
    previous = pending['commit_sha']
    if not re.fullmatch('[0-9a-f]{40}', previous):
        raise ValueError('Invalid pending revision')
    # A release-infrastructure fix may follow the verified application commit.
    # Never redeploy an unrelated or subsequently changed application on its behalf.
    git('merge-base', '--is-ancestor', previous, base)
    changed = git('diff', '--name-only', previous, base).splitlines()
    if any(not path.startswith('.github/') for path in changed):
        raise ValueError('Application changed after pending release; recovery stopped')
    if state.get('revision') != base:
        if not os.getenv('RENDER_DEPLOY_HOOK', '').strip():
            print('Deployment remains pending: no deployment hook configured.')
            return
        backup()
        fresh = api('/api/companion/repository')
        current = next((r for r in fresh['runs'] if r['id'] == pending['id']), None)
        if (not fresh['enabled'] and not undo) or not current or current['status'] != pending['status']:
            raise ValueError('Deployment paused or changed before recovery')
        git('fetch', 'origin', 'main', 'next-development')
        if any(git('rev-parse', 'origin/'+branch) != base for branch in ['main', 'next-development']):
            raise ValueError('Remote revision changed before recovery')
        trigger_backend_deploy()
        print('Backend deployment requested; checking running revision.')
    for attempt in range(40):
        try:
            with urllib.request.urlopen(os.environ['BACKEND_URL'].rstrip('/')+'/health', timeout=10) as response:
                health = json.load(response)
            with urllib.request.urlopen('https://miroin.github.io/my-little-phone/v2-preview/revision.json?t='+base, timeout=10) as response:
                page = json.load(response)
        except Exception:
            health, page = {}, {}
        if health.get('revision') == base and page.get('run') == pending['id'] and page.get('action','edit') == ('rollback' if undo else 'edit'):
            fresh = api('/api/companion/repository')
            current = next((r for r in fresh['runs'] if r['id'] == pending['id']), None)
            if not current or current['status'] != pending['status']:
                raise ValueError('Release record changed during deployment')
            summary = pending['summary'].split('；代码已推送，尚未确认')[0]
            finish({'run_id': pending['id']}, 'rolled_back' if undo else 'deployed', summary, previous)
            backup()
            print('Verified backend revision '+base+' and matching frontend release; backup saved.')
            return
        if attempt < 39:
            time.sleep(15)
    raise TimeoutError('Deployment not confirmed; existing pending record retained')


def publish(plan,dist):
    # This fresh job has not executed the generated application code.
    git('fetch','origin','main','next-development')
    if any(git('rev-parse','origin/'+branch)!=plan['base_sha'] for branch in ['main','next-development']):
        raise ValueError('Another edit has been published; do not overwrite it')
    if not api('/api/companion/repository/'+plan['run_id']+'/publish-check')['allowed']:
        raise ValueError('Autonomous editing was paused')
    apply_plan(plan)
    if plan['action'] in {'edit','rollback'}:
        for path in dist.rglob('*'):
            if path.is_symlink():
                raise ValueError('Unexpected symlink in verified build')
            if not path.is_file():
                continue
            rel=path.relative_to(dist)
            # Vite public artwork remains unchanged; copy only compiled bundle and entry point.
            if str(rel)=='index.html' or rel.parts[0]=='assets':
                dest=ROOT/'v2-preview'/rel
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(path,dest)
        if not (dist/'index.html').is_file():
            raise ValueError('Missing verified frontend build')
        (ROOT/'v2-preview'/'revision.json').write_text(json.dumps({'run':plan['run_id'],'action':plan['action']}),encoding='utf-8')
    git('config','user.name','Little Phone Companion')
    git('config','user.email','companion@my-little-phone.invalid')
    git('add','v2/frontend/src','v2/backend/app','v2-preview')
    git('commit','-m','Companion: '+('restore previous website' if plan['action']=='rollback' else plan['summary'].replace('\n',' ')[:100]))
    sha=git('rev-parse','HEAD')
    summary='已撤销最近一次网站改动；聊天、思绪和存档保留。' if plan['action']=='rollback' else plan['summary']
    finish(plan,'rollback_publishing' if plan['action']=='rollback' else 'publishing',summary,sha)
    backup()
    # Recheck pause immediately before publication. No force-push; both branches move atomically.
    if not api('/api/companion/repository/'+plan['run_id']+'/publish-check')['allowed']:
        raise ValueError('Paused before publication')
    token=os.environ['GH_TOKEN']
    environment=os.environ.copy()
    environment.update(GIT_CONFIG_COUNT='1',GIT_CONFIG_KEY_0='http.https://github.com/.extraheader',
        GIT_CONFIG_VALUE_0='AUTHORIZATION: basic '+base64.b64encode(('x-access-token:'+token).encode()).decode())
    git('push','--atomic','origin','HEAD:main','HEAD:next-development',env=environment)
    finish(plan,'rollback_pending' if plan['action']=='rollback' else 'published',summary,sha)
    # Persist the published record before an ephemeral Render restart.
    backup()
    # GITHUB_TOKEN pushes do not trigger another Actions run. Attach the result
    # of our separate verification job to the exact published commit for Render.
    check=urllib.request.Request('https://api.github.com/repos/'+os.environ['GITHUB_REPOSITORY']+'/check-runs',
        data=json.dumps({'name':'Autonomous change verification','head_sha':sha,'status':'completed','conclusion':'success',
            'output':{'title':'Verified in isolated job','summary':'Existing backend regression scripts, frontend type/build and chat/frame tests passed before publication.'}}).encode(),
        headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','Content-Type':'application/json','User-Agent':'little-phone-release'})
    with urllib.request.urlopen(check,timeout=30) as response:
        response.read()
    req=urllib.request.Request('https://api.github.com/repos/'+os.environ['GITHUB_REPOSITORY']+'/pages/builds',
        data=b'{}',headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','User-Agent':'little-phone-release'})
    with urllib.request.urlopen(req,timeout=30) as response:
        response.read()
    hook=os.getenv('RENDER_DEPLOY_HOOK','').strip()
    if hook:
        trigger_backend_deploy()
    # A push alone is not proof the website is running this version.
    for _ in range(24):
        try:
            with urllib.request.urlopen(os.environ['BACKEND_URL'].rstrip('/')+'/health',timeout=20) as response:
                health=json.load(response)
            with urllib.request.urlopen('https://miroin.github.io/my-little-phone/v2-preview/revision.json?t='+sha,timeout=20) as response:
                page=json.load(response)
            if health.get('revision')==sha and page.get('run')==plan['run_id'] and page.get('action')==plan['action']:
                finish(plan,'rolled_back' if plan['action']=='rollback' else 'deployed',summary,sha)
                backup()
                return
        except Exception:
            pass
        time.sleep(15)
    finish(plan,'rollback_pending' if plan['action']=='rollback' else 'deployment_pending',summary+'；代码已推送，尚未确认前后端均部署到这一版。',sha)
    backup()


def main():
    command=sys.argv[1]
    if command=='recover':
        recover_deployment()
        return
    path=Path(os.environ['RUNNER_TEMP'])/'autonomy-plan.json'
    if command=='prepare':
        prepare(path)
        return
    plan=json.loads(path.read_text(encoding='utf-8'))
    if command=='apply':
        apply_plan(plan)
    elif command=='publish':
        publish(plan,Path(os.environ['RUNNER_TEMP'])/'verified-dist')
    elif command=='failed' and plan.get('run_id'):
        current=next((r for r in api('/api/companion/repository')['runs'] if r['id']==plan['run_id']),None)
        if current and current['status'] in {'published','deployment_pending','rollback_pending'}:
            finish(plan,'rollback_pending' if plan['action']=='rollback' else 'deployment_pending','代码已经推送，但部署验证未完成；请查看发布任务。',current['commit_sha'])
        elif current and current['status'] in {'publishing','rollback_publishing'}:
            git('fetch','origin','main')
            if git('rev-parse','origin/main')==current['commit_sha']:
                finish(plan,'rollback_pending' if plan['action']=='rollback' else 'deployment_pending','代码已经推送，但后续部署未确认。',current['commit_sha'])
            else:
                finish(plan,'failed','发布前检查未通过，现有网站没有改变。')
        elif current and current['status'] not in {'failed','rolled_back'}:
            finish(plan,'failed','自动测试或发布检查未通过；现有网站未被替换。')


if __name__=='__main__':
    try:
        main()
    except Exception as error:
        # URLs in HTTP errors may contain a deployment-hook secret. Never print exception strings.
        print('Autonomous update stopped: '+type(error).__name__,file=sys.stderr)
        raise SystemExit(1)
