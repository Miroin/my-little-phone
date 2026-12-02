"""Deploy an already verified main revision using existing repository secrets."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import time
import urllib.request

spec = importlib.util.spec_from_file_location('controller', Path(__file__).with_name('autonomous_site.py'))
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


def github(path):
    request = urllib.request.Request('https://api.github.com/repos/Miroin/my-little-phone'+path,
        headers={'Authorization': 'Bearer '+os.environ['GH_TOKEN'],
                 'Accept': 'application/vnd.github+json', 'User-Agent': 'little-phone-release'})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def check_revision(sha):
    if any(github('/git/ref/heads/'+branch)['object']['sha'] != sha for branch in ('main','next-development')):
        raise ValueError('Branches changed; deployment stopped')
    runs = github('/commits/'+sha+'/check-runs?per_page=100')['check_runs']
    # Only GitHub Actions checks from this repository's verification workflow qualify.
    for name in ('backend', 'frontend', 'backend-image'):
        matches = [r for r in runs if r['name'] == name and r['app']['slug'] == 'github-actions']
        latest = max(matches, key=lambda r:r['id'], default=None)
        if not latest or latest['status'] != 'completed' or latest['conclusion'] != 'success':
            raise ValueError('Verification has not passed: '+name)


def deploy():
    sha = c.git('rev-parse','HEAD')
    check_revision(sha)
    expected = json.loads((c.ROOT/'v2-preview/revision.json').read_text(encoding='utf-8'))
    c.backup()
    check_revision(sha)
    c.trigger_backend_deploy()
    for attempt in range(40):
        try:
            with urllib.request.urlopen(os.environ['BACKEND_URL'].rstrip('/')+'/health', timeout=10) as response:
                health = json.load(response)
            with urllib.request.urlopen('https://miroin.github.io/my-little-phone/v2-preview/revision.json?t='+sha, timeout=10) as response:
                page = json.load(response)
        except Exception:
            health, page = {}, None
        if health.get('revision') == sha and page == expected:
            c.backup()
            print('Verified backend revision '+sha+' and matching frontend release; backup saved.')
            return
        if attempt < 39:
            time.sleep(15)
    raise TimeoutError('Deployment not confirmed')


if __name__ == '__main__':
    try:
        deploy()
    except Exception as error:
        # Deployment hook URLs are credentials; never print exception details.
        print('Verified deployment stopped: '+type(error).__name__, file=sys.stderr)
        raise SystemExit(1)
