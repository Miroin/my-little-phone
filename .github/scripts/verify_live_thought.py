"""Explicit live check using existing credentials; never log private dialogue."""
import json
import os
import re
import sys
import urllib.parse
import urllib.request


def request(path, method='GET'):
    req = urllib.request.Request(os.environ['BACKEND_URL'].rstrip('/')+path,
        method=method, headers={'X-Scheduler-Token':os.environ['SCHEDULER_TOKEN']})
    with urllib.request.urlopen(req, timeout=60) as response:
        return json.load(response)


def verify():
    messages = request('/api/messages?limit=100')
    candidates = [m for m in messages if m['speaker']=='assistant'
                  and m['kind']!='call_event' and m['text'].strip()
                  and not re.search(r'\[\[(?:心绪|思绪)\]\]|【(?:心绪|思绪)】', m['text'])]
    if not candidates:
        raise ValueError('No existing message available for generation check')
    target = candidates[-1]
    result = request('/api/messages/'+urllib.parse.quote(target['id'], safe='')+'/thought', 'POST')
    assert result.get('generated') is True and len(result.get('thought','').strip()) >= 8
    after = request('/api/messages?limit=100')
    restored = next(m for m in after if m['id']==target['id'])
    assert restored['text']==target['text'], 'Original dialogue changed'
    print('Live monologue generation verified; original conversation unchanged.')


if __name__=='__main__':
    try:
        verify()
    except Exception as error:
        print('Live monologue check failed: '+type(error).__name__, file=sys.stderr)
        raise SystemExit(1)
