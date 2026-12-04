"""Single companion identity boundary; legacy history remains readable, never implicit context."""
from __future__ import annotations

import json
import sqlite3
import uuid
from fastapi import HTTPException

MIGRATION = "open-identity-2026-12-04"


def tables(c):
    return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def install(c, now):
    # Do not add columns to legacy tables: several clients use positional INSERTs.
    c.executescript("""
    CREATE TABLE IF NOT EXISTS identity_state(id INTEGER PRIMARY KEY CHECK(id=1),epoch TEXT NOT NULL,
      context_since TEXT NOT NULL,memory_since TEXT NOT NULL,migration TEXT NOT NULL,deleted_count INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS identity_entries(id TEXT PRIMARY KEY,epoch TEXT NOT NULL,section TEXT NOT NULL,
      field TEXT NOT NULL,value TEXT NOT NULL,status TEXT NOT NULL,source TEXT NOT NULL,
      ai_agreed INTEGER NOT NULL DEFAULT 0,review TEXT NOT NULL DEFAULT '',replaces_id TEXT,
      created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS identity_history(id TEXT PRIMARY KEY,epoch TEXT NOT NULL,entry_id TEXT,
      action TEXT NOT NULL,before_json TEXT,after_json TEXT,source TEXT NOT NULL,created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS identity_dialogue(id TEXT PRIMARY KEY,epoch TEXT NOT NULL,role TEXT NOT NULL,
      content TEXT NOT NULL,created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS memory_tombstones(id TEXT PRIMARY KEY,source_hash TEXT,source_id TEXT,deleted_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS blocked_memory_sources(kind TEXT NOT NULL,id TEXT NOT NULL,PRIMARY KEY(kind,id));
    CREATE TABLE IF NOT EXISTS identity_archives(kind TEXT NOT NULL,id TEXT NOT NULL,payload TEXT NOT NULL,
      archived_at TEXT NOT NULL,PRIMARY KEY(kind,id));
    CREATE VIEW IF NOT EXISTS current_messages AS SELECT * FROM messages
      WHERE created_at >= (SELECT context_since FROM identity_state WHERE id=1);
    CREATE VIEW IF NOT EXISTS current_memories AS SELECT * FROM memory_items
      WHERE created_at >= (SELECT memory_since FROM identity_state WHERE id=1)
      AND layer != 'personality';
    CREATE TRIGGER IF NOT EXISTS prevent_forgotten_memory BEFORE INSERT ON memory_items
    WHEN EXISTS(SELECT 1 FROM memory_tombstones t WHERE t.id=NEW.id OR t.source_hash=NEW.source_hash
      OR (t.source_id IS NOT NULL AND t.source_id=NEW.source_id))
      OR NEW.created_at < (SELECT memory_since FROM identity_state WHERE id=1)
    BEGIN SELECT RAISE(IGNORE); END;
    """)
    if c.execute("SELECT 1 FROM identity_state WHERE id=1").fetchone():
        return
    timestamp = now()
    c.execute("INSERT INTO identity_state VALUES(1,?,?,?,?,0)", (str(uuid.uuid4()), timestamp, timestamp, MIGRATION))
    existing = tables(c)
    # This migration implements the project owner's explicit request to delete ALL old memories.
    count = c.execute("SELECT COUNT(*) FROM memory_items WHERE status!='deleted'").fetchone()[0]
    c.execute("INSERT OR IGNORE INTO memory_tombstones SELECT id,source_hash,source_id,? FROM memory_items", (timestamp,))
    for table in ('memory_usage', 'memory_evidence', 'memory_items', 'memories', 'memory_feedback',
                  'memory_candidate_conflicts', 'memory_candidates'):
        if table in existing:
            c.execute(f"DELETE FROM {table}")
    c.execute("UPDATE identity_state SET deleted_count=? WHERE id=1", (count,))
    for kind, table in [('batch', 'import_batches'), ('call', 'calls')]:
        if table in existing:
            c.execute(f"INSERT OR IGNORE INTO blocked_memory_sources SELECT ?,id FROM {table}", (kind,))
    for table in ('character_profiles', 'worldbook_entries', 'companion_life', 'companion_life_events'):
        if table not in existing:
            continue
        where = " WHERE subject='shenyan'" if table == 'character_profiles' else ''
        for row in c.execute(f"SELECT * FROM {table}{where}").fetchall():
            data = dict(row)
            c.execute("INSERT OR IGNORE INTO identity_archives VALUES(?,?,?,?)",
                      (table, str(data.get('id', data.get('subject', '1'))), json.dumps(data, ensure_ascii=False), timestamp))
    c.execute("DELETE FROM character_profiles WHERE subject='shenyan'")
    c.execute("UPDATE worldbook_entries SET enabled=0")
    for table in ('companion_life', 'companion_life_events', 'memory_jobs'):
        if table in existing:
            c.execute(f"DELETE FROM {table}")
    if 'extraction_jobs' in existing:
        c.execute("UPDATE extraction_jobs SET status='paused'")
    if 'proactive_events' in existing:
        c.execute("UPDATE proactive_events SET status='archived' WHERE status='sent'")
    if 'notification_outbox' in existing:
        c.execute("UPDATE notification_outbox SET status='cancelled' WHERE status='pending'")
    if 'calls' in existing:
        c.execute("UPDATE calls SET status='missed',ended_at=? WHERE status IN ('ringing','active')", (timestamp,))
    if 'repository_autonomy_runs' in existing:
        c.execute("UPDATE repository_autonomy_runs SET status='cancelled' WHERE status NOT IN ('deployed','failed','cancelled')")


def state(c):
    return dict(c.execute("SELECT * FROM identity_state WHERE id=1").fetchone())


def context_token(c):
    info=state(c)
    return (info['epoch'],info['context_since'])


def assert_current(c, epoch):
    current=context_token(c) if isinstance(epoch,tuple) else state(c)['epoch']
    if current != epoch:
        raise HTTPException(409, "人格已更新，请重新发起这次操作")


def assert_source(c, kind, source_id):
    if c.execute("SELECT 1 FROM blocked_memory_sources WHERE kind=? AND id=?", (kind, source_id)).fetchone():
        raise HTTPException(409, "这份旧资料已与当前人格解绑，仅可查阅，不再自动提取记忆")


def confirmed_context(c):
    epoch = state(c)['epoch']
    rows = c.execute("SELECT section,field,value FROM identity_entries WHERE epoch=? AND status='confirmed' ORDER BY created_at", (epoch,)).fetchall()
    return [f"[双方确认/{r['section']}/{r['field']}] {r['value']}" for r in rows]


def display_name(c):
    row = c.execute("SELECT value FROM identity_entries WHERE epoch=? AND section='identity' AND field='name' AND status='confirmed' ORDER BY updated_at DESC LIMIT 1", (state(c)['epoch'],)).fetchone()
    return row[0] if row else '未命名'


def forget(c, ids, now):
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise HTTPException(400, '请先选择记忆')
    placeholders = ','.join('?' for _ in ids)
    rows = c.execute(f"SELECT * FROM memory_items WHERE id IN ({placeholders})", ids).fetchall()
    if len(rows) != len(ids):
        raise HTTPException(409, '部分记忆已发生变化，请刷新后重新选择')
    timestamp = now()
    for row in rows:
        c.execute("INSERT OR IGNORE INTO memory_tombstones VALUES(?,?,?,?)", (row['id'], row['source_hash'], row['source_id'], timestamp))
        if row['source_type']=='call' and row['source_id']:
            c.execute("INSERT OR IGNORE INTO blocked_memory_sources VALUES('call',?)", (row['source_id'],))
        if row['source_id']:
            candidate=c.execute('SELECT batch_id FROM memory_candidates WHERE id=?',(row['source_id'],)).fetchone()
            if candidate:
                c.execute("INSERT OR IGNORE INTO blocked_memory_sources VALUES('batch',?)",(candidate[0],))
                c.execute('DELETE FROM memory_candidate_conflicts WHERE candidate_id=? OR other_candidate_id=?',(row['source_id'],row['source_id']))
                c.execute('DELETE FROM memory_candidates WHERE id=?',(row['source_id'],))
        for table in ('memory_usage', 'memory_evidence'):
            c.execute(f"DELETE FROM {table} WHERE memory_id=?", (row['id'],))
        c.execute("DELETE FROM memory_items WHERE id=?", (row['id'],))
    if 'restore_sessions' in tables(c):
        c.execute('DELETE FROM restore_sessions')
    # A forgotten memory may already be quoted in recent dialogue. Keep history readable,
    # but advance the context boundary so it cannot silently re-enter a model request.
    c.execute('UPDATE identity_state SET context_since=? WHERE id=1',(timestamp,))
    c.execute("INSERT OR IGNORE INTO blocked_memory_sources SELECT 'call',id FROM calls WHERE status IN ('active','ringing')")
    c.execute("UPDATE calls SET status='missed',ended_at=? WHERE status IN ('active','ringing')",(timestamp,))
    # Stop re-extracting the same settled conversation after a user forgets its summaries.
    c.execute("INSERT INTO memory_jobs VALUES('recent-chat-memory','recent_chat_extract','done',?,0,NULL,'{}',?,?) ON CONFLICT(id) DO UPDATE SET cursor=excluded.cursor,status='done',updated_at=excluded.updated_at",
              (json.dumps({'createdAt': timestamp, 'id': ''}), timestamp, timestamp))
    return len(rows)
