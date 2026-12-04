import os
from pathlib import Path

db_path = Path(__file__).parent / "data" / "test-profiles.db"
if db_path.exists():
    db_path.unlink()
os.environ["MLP_DATABASE_PATH"] = str(db_path)

from app import main
from app.profiles import profile_prompt
from fastapi.testclient import TestClient

client = TestClient(main.app)
profiles = client.get("/api/profiles").json()
assert {item["subject"] for item in profiles} == {"companion", "user"}
denied = client.put('/api/profiles/shenyan', json={'display_name':'旧角色','categories':{'relationship':'旧恋人'}})
assert denied.status_code == 409
saved = client.put('/api/profiles/user', json={'display_name':'用户名字','categories':{'habits':'喜欢花草'}})
assert saved.status_code == 200
with main.db() as connection:
    prompt = profile_prompt(connection, main.now)
assert any('喜欢花草' in item for item in prompt)
assert not any('旧恋人' in item for item in prompt)
print("profile prompt test passed")

# Avatar metadata survives ordinary profile edits and never enters persona prompts.
import base64
avatar = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xfftest\xff\xd9").decode()
response = client.put("/api/profiles/shenyan/avatar", json={"image": avatar})
assert response.status_code == 200, response.text
assert response.json()["avatarUrl"] == avatar
assert "_avatar" not in response.json()["categories"]
client.put("/api/profiles/shenyan", json={"display_name": "沈砚", "categories": {"personality": "温和"}})
assert next(item for item in client.get("/api/profiles").json() if item["subject"] == "companion")["avatarUrl"] == avatar
with main.db() as connection:
    assert all("base64" not in text for text in profile_prompt(connection, main.now))
for invalid in ["https://example.com/a.jpg", "data:image/jpeg;base64,not-valid", "data:image/svg+xml;base64,abc"]:
    assert client.put("/api/profiles/shenyan/avatar", json={"image": invalid}).status_code == 400
assert client.put("/api/profiles/shenyan/avatar", json={"image": ""}).json()["avatarUrl"] == ""
assert client.put("/api/profiles/unknown/avatar", json={"image": ""}).status_code == 422
