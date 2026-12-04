import os
import asyncio
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from pathlib import Path

db_path = Path(__file__).parent / "data" / "test-chat-run.db"
if db_path.exists():
    db_path.unlink()
os.environ["MLP_DATABASE_PATH"] = str(db_path)

from app import main
from app.chat_thoughts import THOUGHT_PROMPT, split_thought

body = main.ChatRequest(text="我今天有点难过，只想让你陪陪我", request_id="fixed-request-001")
user, _, selected, payload, run_id, cached = main.prepare_chat(body)
assert run_id == "fixed-request-001"
assert cached == ""
assert payload["stream"] is True
assert "[[心绪]]" in payload["messages"][0]["content"]
assert THOUGHT_PROMPT in payload["messages"][0]["content"]
assert "其余回复不要出现任何格式标记" not in payload["messages"][0]["content"]
assert "认真听取具体感受" in payload["messages"][0]["content"]

assistant = main.finish_chat(run_id, "嗯，不讲道理。你靠过来，我陪你待着。", selected)
same_user, _, _, same_payload, _, cached = main.prepare_chat(body)
assert same_user["id"] == user["id"]
assert same_payload is None
assert cached == assistant["text"]

with main.db() as connection:
    assert connection.execute("SELECT COUNT(*) FROM messages WHERE speaker='user'").fetchone()[0] == 1
    assert connection.execute("SELECT status FROM chat_runs WHERE id=?", (run_id,)).fetchone()[0] == "complete"

# 消息接口从最新一页开始，并能继续向前读取，不再卡在固定 500 条。
base = datetime(2030, 1, 1, tzinfo=timezone.utc)
with main.db() as connection:
    for index in range(120):
        connection.execute(
            "INSERT INTO messages VALUES(?,?,?,?,?,?)",
            (f"history-{index:03d}", "user", "text", f"历史消息 {index}", (base + timedelta(seconds=index)).isoformat(), None),
        )
recent = main.messages(limit=100, offset=0)
older = main.messages(limit=100, offset=100)
assert recent[0]["id"] == "history-020"
assert recent[-1]["id"] == "history-119"
assert {item["id"] for item in recent}.isdisjoint({item["id"] for item in older})
assert any(item["id"] == user["id"] for item in older)

print("chat run idempotency test passed")

# Both chat entry points must request and preserve the same per-message monologue.
# Stub the provider: this tests wiring/persistence, not subjective model quality.
reply = "这件事我记住了。\n[[心绪]]她连这个小细节都记得，我心里有点暖。[[/心绪]]"
captured = []

class FakeResponse:
    is_error = False

    def json(self):
        return {"choices": [{"message": {"content": reply}}]}

class FakeClient:
    def __init__(self, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def post(self, url, **kwargs):
        captured.append(kwargs["json"])
        return FakeResponse()

with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-only"}), patch.object(main.httpx, "AsyncClient", FakeClient):
    result = asyncio.run(main.chat(main.ChatRequest(text="我记得你喜欢这个")))
assert THOUGHT_PROMPT in captured[0]["messages"][0]["content"]
assert result["assistant"]["text"] == reply
with main.db() as connection:
    saved = connection.execute("SELECT text FROM messages WHERE id=?", (result["assistant"]["id"],)).fetchone()["text"]
assert split_thought(saved) == ("这件事我记住了。", "她连这个小细节都记得，我心里有点暖。")
main.prepare_chat(main.ChatRequest(text="测试思绪", request_id="thought-roundtrip"))
stream_saved = main.finish_chat("thought-roundtrip", reply, [])
assert split_thought(stream_saved["text"]) == split_thought(saved)
print("chat monologue contract and persistence tests passed")

# Independent saved replies keep their own monologues when history is reloaded.
second_reply='那就一起去。[[心绪]]我也很期待这次散步。[[/心绪]]'
main.prepare_chat(main.ChatRequest(text='第二条思绪',request_id='thought-second-roundtrip'))
second_saved=main.finish_chat('thought-second-roundtrip',second_reply,[])
reloaded=main.messages(limit=200,offset=0)
by_id={row['id']:row['text'] for row in reloaded}
assert split_thought(by_id[stream_saved['id']])[1]=='她连这个小细节都记得，我心里有点暖。'
assert split_thought(by_id[second_saved['id']])[1]=='我也很期待这次散步。'
assert split_thought(by_id[assistant['id']])[1]=='', 'Old replies must not receive invented thoughts'
print('Independent per-message thoughts survive history reload without fabricating old thoughts')
