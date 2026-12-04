"""Read-only production verification: never print private profiles or conversations."""
import json
import os
import sys
import urllib.request

def read(path):
    request=urllib.request.Request(os.environ['BACKEND_URL'].rstrip('/')+path,headers={'X-Scheduler-Token':os.environ['SCHEDULER_TOKEN']})
    with urllib.request.urlopen(request,timeout=45) as response:return json.load(response)

def verify():
    health=read('/health')
    identity=read('/api/identity')
    assert health.get('identityMigration')=='open-identity-2026-12-04'
    assert identity['migration']==health['identityMigration']
    profiles=read('/api/profiles')
    assert {p['subject'] for p in profiles}=={'companion','user'}
    assert all(e['epoch']==identity['epoch'] for e in identity['entries'])
    memories=read('/api/memories?limit=5000')
    assert all(m['createdAt']>=identity['memory_since'] for m in memories)
    print(json.dumps({'identityVerified':True,'deletedLegacyMemories':identity['deleted_count'],'currentMemories':health['memoryCount'],'confirmedEntries':sum(e['status']=='confirmed' for e in identity['entries'])}))

if __name__=='__main__':
    try:verify()
    except Exception as error:
        print('Identity verification failed: '+type(error).__name__,file=sys.stderr)
        raise SystemExit(1)
