import json
import math
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

test_db = Path(__file__).parent / 'data' / 'test-companion-life.db'
test_db.parent.mkdir(exist_ok=True)
test_db.unlink(missing_ok=True)
os.environ['MLP_DATABASE_PATH'] = str(test_db)
from fastapi.testclient import TestClient
from app import main
from app.companion_life import BASE, CAP, PHASES, circadian, overnight_factor, record_life_event, advance_morning, life_snapshot

start = datetime(2026, 12, 1, tzinfo=timezone.utc)
base = dict(BASE)
for key, (peak, amp) in PHASES.items():
    for hour in range(24):
        v = circadian(base, start + timedelta(hours=hour))
        assert abs(v['circadian']['offsets'][key]) <= CAP * amp + 1e-12
    assert math.isclose(circadian(base, start + timedelta(hours=peak))['circadian']['offsets'][key], CAP * amp, abs_tol=1e-12)
    assert math.isclose(circadian(base, start + timedelta(hours=(peak+12)%24))['circadian']['offsets'][key], -CAP * amp, abs_tol=1e-12)
assert base == BASE
assert circadian(base, start) == circadian(base, start + timedelta(days=1))
assert circadian(base, start, False)['drive_display'] == base
assert overnight_factor(None, start) == 0
for ago in (-1, 2, 14, 20):
    assert overnight_factor((start-timedelta(hours=ago)).isoformat(), start) == 0
assert 0 < overnight_factor((start-timedelta(hours=9)).isoformat(), start) <= .6

with main.db() as c:
    record_life_event(c, start.isoformat(), 'message-1', 'affection')
with main.db() as c:
    before = dict(c.execute('SELECT * FROM companion_life').fetchone())
    record_life_event(c, start.isoformat(), 'message-1', 'affection')
    assert before == dict(c.execute('SELECT * FROM companion_life').fetchone())
    for _ in range(5): life_snapshot(c, start.isoformat())
    assert before == dict(c.execute('SELECT * FROM companion_life').fetchone())
    # 00:00 UTC is morning in Shanghai. One pulse per local date only.
    advance_morning(c, start.isoformat())
    once = dict(c.execute('SELECT * FROM companion_life').fetchone())
    advance_morning(c, (start+timedelta(minutes=5)).isoformat())
    assert once == dict(c.execute('SELECT * FROM companion_life').fetchone())
client = TestClient(main.app)
off = client.put('/api/companion/life-clock', json={'enabled':False})
assert off.status_code == 200 and off.json()['drive'] == off.json()['drive_display']
assert client.get('/api/companion/life-state').json()['circadian']['enabled'] is False
payload = client.get('/api/backups/export').json()['payload']['tables']
assert payload['companion_life'][0]['last_intimacy_at'] == start.isoformat()
assert len(payload['companion_life_events']) == 1
print('life clock boundaries, idempotency, persistence and backup passed')
