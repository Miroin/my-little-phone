import json
import os
from pathlib import Path

db_path = Path(__file__).parent / "data" / "test-backup.db"
audio_dir = Path(__file__).parent / "data" / "test-backup-audio"
media_dir = Path(__file__).parent / "data" / "test-backup-media"
if db_path.exists():
    db_path.unlink()
os.environ["MLP_DATABASE_PATH"] = str(db_path)
os.environ["MLP_AUDIO_PATH"] = str(audio_dir)
os.environ["MLP_MEDIA_PATH"] = str(media_dir)

from fastapi.testclient import TestClient
from app import main

client = TestClient(main.app)
main.create_memory(main.MemoryCreate(layer="relationship", content="难过时先陪伴", status="active", importance=9))
client.put("/api/profiles/user", json={"display_name":"用户", "categories":{"habits":"喜欢花草"}})
import base64
avatar = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xffavatar\xff\xd9").decode()
assert client.put("/api/profiles/shenyan/avatar", json={"image": avatar}).status_code == 200
with main.db() as connection:
    connection.execute("INSERT INTO messages VALUES(?,?,?,?,?,?)", ("saved-thought", "assistant", "text", "过来坐。\n[[心绪]]希望她放松一点。[[/心绪]]", main.now(), None))
connection.close()
client.post("/api/life/notes", json={"kind": "home", "title": "周末", "content": "一起吃火锅"})
client.put("/api/life/home-state", json={"version": 1, "scene": "ground", "actors": {"chenyu": {"x": 8, "y": 7, "facing": 0}}, "pet_names": {"dog": "团子", "cat": "阿比"}, "furniture": {}})
photo = client.post("/api/life/media", files={"file": ("photo.png", b"fake-png-data", "image/png")}, data={"title": "合照"})
assert photo.status_code == 201

# Life state and self-authored tools must survive a full restore, not just export.
assert client.put('/api/companion/life-clock', json={'enabled': False}).status_code == 200
from app.companion_life import record_life_event
with main.db() as connection:
    record_life_event(connection, main.now(), 'backup-life-event', 'affection')
    connection.execute("INSERT INTO companion_site_settings(id,enabled) VALUES(1,0)")
    connection.execute("INSERT INTO companion_site_versions VALUES(?,?,?,?,?,?,?,?)",
        ('backup-tool', 'active', 'Test tool', 'Backup test', '<button>Count</button>', '', 'void 0;', main.now()))
    connection.execute("INSERT INTO companion_site_data VALUES(?,?,?)", ('backup-tool', '{"count":7}', main.now()))
    connection.execute("INSERT INTO repository_autonomy_settings(id,enabled) VALUES(1,0)")
    connection.execute("INSERT INTO repository_autonomy_runs(id,base_sha,status,summary,created_at,updated_at) VALUES(?,?,?,?,?,?)", ('backup-release','a'*40,'failed','Test release record',main.now(),main.now()))
connection.close()

exported = client.get("/api/backups/export")
assert exported.status_code == 200
envelope = exported.json()
assert envelope["format"] == "my-little-phone-v2-backup"
assert len(envelope["checksum"]) == 64
assert len(envelope["payload"]["tables"]["memory_items"]) == 1
assert envelope["payload"]["tables"]["home_game_state"][0]["id"] == "home"

preview = client.post("/api/backups/restore-preview", files={"file": ("backup.json", exported.content, "application/json")})
assert preview.status_code == 201, preview.text
assert preview.json()["counts"]["memory_items"] == 1
confirmed = client.post("/api/backups/restore-confirm", json={"token": preview.json()["token"], "mode": "merge"})
assert confirmed.status_code == 200, confirmed.text
assert confirmed.json()["inserted"]["memory_items"] == 0

tampered = json.loads(exported.content)
tampered["payload"]["tables"]["memory_items"][0]["content"] = "被篡改"
invalid = client.post("/api/backups/restore-preview", files={"file": ("bad.json", json.dumps(tampered).encode(), "application/json")})
assert invalid.status_code == 400

# 在全新空数据库中恢复，扩展表和相册文件也不能丢失。
import gc
gc.collect()  # Release sqlite context-manager connections before unlinking on Windows.
db_path.unlink()
fresh_preview = client.post("/api/backups/restore-preview", files={"file": ("backup.json", exported.content, "application/json")})
assert fresh_preview.status_code == 201, fresh_preview.text
fresh_confirmed = client.post("/api/backups/restore-confirm", json={"token": fresh_preview.json()["token"], "mode": "merge"})
assert fresh_confirmed.status_code == 200, fresh_confirmed.text
assert fresh_confirmed.json()["inserted"]["character_profiles"] == 2
assert fresh_confirmed.json()["inserted"]["life_notes"] == 1
assert fresh_confirmed.json()["inserted"]["media_assets"] == 1
assert fresh_confirmed.json()["inserted"]["home_game_state"] == 1
assert next(item for item in client.get("/api/profiles").json() if item["subject"]=="user")["categories"]["habits"] == "喜欢花草"
assert len(client.get("/api/life/media").json()) == 1
assert next(item for item in client.get("/api/profiles").json() if item["subject"] == "companion")["avatarUrl"] == avatar
assert "希望她放松一点" in next(item for item in client.get("/api/messages").json() if item["id"] == "saved-thought")["text"]
assert client.get('/api/companion/life-state').json()['circadian']['enabled'] is False
assert client.get('/api/companion/life-state').json()['last_intimacy_at']
restored_site = client.get('/api/companion/site').json()
assert restored_site['enabled'] is False
assert restored_site['active']['id'] == 'backup-tool'
assert client.get('/api/companion/site/data/backup-tool').json()['value'] == {'count': 7}
assert client.get('/api/companion/repository').json()['enabled'] is False
assert client.get('/api/companion/repository').json()['runs'][0]['id'] == 'backup-release'
with main.db() as connection:
    assert connection.execute("SELECT count(*) FROM companion_life_events WHERE id='backup-life-event'").fetchone()[0] == 1
connection.close()

print("backup validation test passed")
