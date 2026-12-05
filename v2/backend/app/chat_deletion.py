"""Explicit chat deletion, independent of personality and long-term memory."""
import json
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field


def install(c):
    c.executescript('''
    CREATE TABLE IF NOT EXISTS message_tombstones(id TEXT PRIMARY KEY,deleted_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS chat_run_tombstones(id TEXT PRIMARY KEY,deleted_at TEXT NOT NULL);
    CREATE TRIGGER IF NOT EXISTS prevent_deleted_message BEFORE INSERT ON messages
      WHEN EXISTS(SELECT 1 FROM message_tombstones WHERE id=NEW.id)
      BEGIN SELECT RAISE(IGNORE); END;
    CREATE TRIGGER IF NOT EXISTS prevent_deleted_chat_run BEFORE INSERT ON chat_runs
      WHEN EXISTS(SELECT 1 FROM chat_run_tombstones WHERE id=NEW.id)
      BEGIN SELECT RAISE(IGNORE); END;
    ''')


class DeleteChat(BaseModel):
    scope: Literal['selected', 'all'] = 'selected'
    ids: list[str] = Field(default_factory=list, max_length=5000)
    confirm: Literal[True]


def build_router(db, now, audio_root: Path):
    router = APIRouter(prefix='/api/messages', tags=['chat'])

    @router.get('/deleted')
    def deleted_ids():
        with db() as c:
            return [r[0] for r in c.execute('SELECT id FROM message_tombstones')]

    @router.post('/delete')
    def delete_chat(body: DeleteChat):
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute("SELECT 1 FROM calls WHERE status IN ('active','ringing')").fetchone():
                raise HTTPException(409, '请先结束或拒绝当前通话，再删除聊天记录')
            c.execute('CREATE TEMP TABLE deleting_messages(id TEXT PRIMARY KEY)')
            if body.scope == 'all':
                c.execute('INSERT INTO deleting_messages SELECT id FROM messages')
            else:
                ids = list(dict.fromkeys(body.ids))
                if not ids:
                    raise HTTPException(400, '请先选择要删除的消息')
                c.executemany('INSERT INTO deleting_messages VALUES(?)', [(i,) for i in ids])
                if c.execute('SELECT COUNT(*) FROM messages WHERE id IN (SELECT id FROM deleting_messages)').fetchone()[0] != len(ids):
                    raise HTTPException(409, '部分消息已被删除，请刷新后重新选择')
            count = c.execute('SELECT COUNT(*) FROM deleting_messages').fetchone()[0]
            if not count:
                return {'deleted': 0}
            timestamp = now()
            c.execute('INSERT OR IGNORE INTO message_tombstones SELECT id,? FROM deleting_messages', (timestamp,))
            c.execute('INSERT OR IGNORE INTO chat_run_tombstones SELECT id,? FROM chat_runs WHERE user_message_id IN (SELECT id FROM deleting_messages) OR assistant_message_id IN (SELECT id FROM deleting_messages)', (timestamp,))
            c.execute("DELETE FROM notification_outbox WHERE body IN (SELECT text FROM proactive_events WHERE message_id IN (SELECT id FROM deleting_messages))")
            # Remove message copies, without deleting a saved memory or a personality entry.
            c.execute('DELETE FROM chat_runs WHERE id IN (SELECT id FROM chat_run_tombstones)')
            for table in ('memory_usage', 'memory_feedback', 'proactive_events'):
                c.execute(f'DELETE FROM {table} WHERE message_id IN (SELECT id FROM deleting_messages)')
            for call in c.execute('SELECT id,turns_json FROM calls').fetchall():
                turns = json.loads(call['turns_json'])
                kept = [t for t in turns if not c.execute('SELECT 1 FROM deleting_messages WHERE id=?', (t.get('messageId'),)).fetchone()]
                if len(kept) != len(turns):
                    c.execute('UPDATE calls SET turns_json=? WHERE id=?', (json.dumps(kept, ensure_ascii=False), call['id']))
                    c.execute("INSERT OR IGNORE INTO blocked_memory_sources VALUES('call',?)", (call['id'],))
            assets = c.execute('SELECT path FROM audio_assets WHERE message_id IN (SELECT id FROM deleting_messages)').fetchall()
            for asset in assets:
                path = Path(asset['path']).resolve()
                if not path.is_relative_to(audio_root.resolve()):
                    raise HTTPException(409, '语音文件位置异常，未删除聊天记录')
            for asset in assets:
                try:
                    Path(asset['path']).unlink(missing_ok=True)
                except OSError as exc:
                    raise HTTPException(503, '语音文件暂时无法清理，请稍后重试') from exc
            c.execute('DELETE FROM audio_assets WHERE message_id IN (SELECT id FROM deleting_messages)')
            c.execute('DELETE FROM messages WHERE id IN (SELECT id FROM deleting_messages)')
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='restore_sessions'").fetchone():
                c.execute('DELETE FROM restore_sessions')
            # In-flight model/extraction requests cannot write replies derived from deleted text.
            c.execute('UPDATE identity_state SET context_since=? WHERE id=1', (timestamp,))
        return {'deleted': count}

    return router
