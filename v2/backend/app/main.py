from __future__ import annotations

from .chat_deletion import install as install_chat_deletion, build_router as build_chat_deletion_router
from .model_provider import model_key, model_url, model_name

import hashlib
import hmac
import json
import math
import os
import re
import sqlite3
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from .chat_import import build_router as build_chat_import_router, install_schema as install_import_schema
from .backup import build_router as build_backup_router
from .memory_extract import build_router as build_memory_extract_router, install_extraction_schema, parse_candidate_payload
from .identity import build_router as build_identity_router
from .identity_store import install as install_identity, state as identity_state, assert_current, assert_source, forget
from .persona import build_system_prompt, detect_scene
from .chat_thoughts import THOUGHT_PROMPT, split_thought, complete_thought, generate_thought
from .companion_life import install_life_clock, advance_morning, record_life_event, build_router as build_life_clock_router
from .site_surprises import install_site_schema, build_router as build_site_router
from .repository_autonomy import install_repository_schema, build_router as build_repository_router
from .voice import build_router as build_voice_router, install_voice_schema
from .proactive import build_router as build_proactive_router, install_proactive_schema
from .notifications import build_router as build_notification_router, install_notification_schema, vapid_config
from .profiles import build_router as build_profile_router, install_profile_schema, profile_prompt
from .life import build_router as build_life_router, install_life_schema
from .worldbook import build_router as build_worldbook_router, install_worldbook_schema, worldbook_prompt
from .cloud_snapshot import configured as cloud_snapshot_configured
from .cloud_snapshot import restore_if_available, upload as upload_cloud_snapshot
from .qqmusic import build_router as build_qqmusic_router

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.getenv("MLP_DATABASE_PATH", ROOT / "data" / "little-phone.db"))
AUDIO_PATH = Path(os.getenv("MLP_AUDIO_PATH", ROOT / "data" / "audio"))
MEDIA_PATH = Path(os.getenv("MLP_MEDIA_PATH", ROOT / "data" / "media"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
AUDIO_PATH.mkdir(parents=True, exist_ok=True)
MEDIA_PATH.mkdir(parents=True, exist_ok=True)
restore_if_available(DB_PATH, AUDIO_PATH, MEDIA_PATH)

app = FastAPI(title="小手叽 v2 API", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("MLP_ALLOWED_ORIGINS", "http://localhost:5173").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def require_private_access(request: Request, call_next):
    """Protect personal data and paid endpoints when a service token is configured."""
    expected = os.getenv("MLP_ACCESS_TOKEN", "").strip()
    if expected and request.url.path.startswith("/api/") and request.method != "OPTIONS":
        scheduler = os.getenv("SCHEDULER_TOKEN", "").strip()
        scheduler_ok = bool(scheduler and hmac.compare_digest(request.headers.get("X-Scheduler-Token", ""), scheduler))
        supplied = request.headers.get("X-MLP-Access-Token", "")
        bearer = request.headers.get("Authorization", "")
        if bearer.lower().startswith("bearer "):
            supplied = bearer[7:].strip()
        if not scheduler_ok and not hmac.compare_digest(supplied, expected):
            return Response(
                content=json.dumps({"detail": "需要小手叽服务访问口令"}, ensure_ascii=False),
                status_code=401,
                media_type="application/json",
            )
    return await call_next(request)

MemoryLayer = Literal["personality", "relationship", "user", "event", "feeling", "plan", "sample"]
MemoryStatus = Literal["candidate", "active", "archived", "superseded", "deleted"]


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


def content_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def db() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY,speaker TEXT NOT NULL,kind TEXT NOT NULL,text TEXT NOT NULL,created_at TEXT NOT NULL,call_id TEXT);
        CREATE TABLE IF NOT EXISTS memories(id TEXT PRIMARY KEY,category TEXT NOT NULL,text TEXT NOT NULL,created_at TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS calls(id TEXT PRIMARY KEY,direction TEXT NOT NULL,status TEXT NOT NULL,started_at TEXT NOT NULL,ended_at TEXT,duration_seconds INTEGER NOT NULL DEFAULT 0,turns_json TEXT NOT NULL DEFAULT '[]');
        CREATE TABLE IF NOT EXISTS chat_runs(
            id TEXT PRIMARY KEY, user_message_id TEXT NOT NULL, assistant_message_id TEXT,
            status TEXT NOT NULL DEFAULT 'pending', scene TEXT NOT NULL DEFAULT 'daily',
            memory_ids_json TEXT NOT NULL DEFAULT '[]', error TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS memory_items(
            id TEXT PRIMARY KEY, layer TEXT NOT NULL, content TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'candidate', importance REAL NOT NULL DEFAULT 5,
            valence REAL, arousal REAL, confidence REAL NOT NULL DEFAULT 0.5,
            occurred_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, last_reinforced_at TEXT,
            source_type TEXT NOT NULL DEFAULT 'manual', source_id TEXT, source_hash TEXT NOT NULL,
            tags_json TEXT NOT NULL DEFAULT '[]', embedding_status TEXT NOT NULL DEFAULT 'pending'
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_memory_source_hash ON memory_items(layer,source_hash) WHERE status!='deleted';
        CREATE INDEX IF NOT EXISTS idx_memory_lookup ON memory_items(status,layer,importance,updated_at);

        CREATE TABLE IF NOT EXISTS memory_evidence(
            id TEXT PRIMARY KEY, memory_id TEXT NOT NULL REFERENCES memory_items(id) ON DELETE CASCADE,
            conversation_id TEXT, message_start_id TEXT, message_end_id TEXT,
            raw_text TEXT NOT NULL, sha256 TEXT NOT NULL, created_at TEXT NOT NULL,
            UNIQUE(memory_id,sha256)
        );
        CREATE TABLE IF NOT EXISTS memory_jobs(
            id TEXT PRIMARY KEY, job_type TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            cursor TEXT, attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT,
            payload_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_memory_jobs_status ON memory_jobs(status,updated_at);
        CREATE TABLE IF NOT EXISTS memory_feedback(
            id TEXT PRIMARY KEY, message_id TEXT NOT NULL, scene TEXT NOT NULL DEFAULT 'unknown',
            verdict TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS memory_usage(
            message_id TEXT NOT NULL, memory_id TEXT NOT NULL REFERENCES memory_items(id),
            rank INTEGER NOT NULL, score REAL NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY(message_id,memory_id)
        );
        """
    )
    call_columns = {row[1] for row in connection.execute("PRAGMA table_info(calls)")}
    if "answered_at" not in call_columns:
        connection.execute("ALTER TABLE calls ADD COLUMN answered_at TEXT")
        connection.execute("UPDATE calls SET answered_at=started_at WHERE status IN ('active','answered')")
    install_import_schema(connection)
    install_extraction_schema(connection)
    install_voice_schema(connection)
    install_proactive_schema(connection, now, seed=False)
    install_notification_schema(connection)
    install_profile_schema(connection, now, seed=False)
    install_life_schema(connection)
    install_worldbook_schema(connection)
    install_life_clock(connection)
    install_site_schema(connection)
    install_repository_schema(connection)
    install_identity(connection, now)
    install_chat_deletion(connection)
    connection.commit()
    return connection


app.include_router(build_chat_import_router(db, now, new_id))
app.include_router(build_memory_extract_router(db, now, new_id))
app.include_router(build_backup_router(db, now, new_id))
app.include_router(build_voice_router(db, now, new_id, ROOT))
app.include_router(build_proactive_router(db, now, new_id))
app.include_router(build_notification_router(db, now, new_id))
app.include_router(build_profile_router(db, now))
app.include_router(build_identity_router(db, now))
app.include_router(build_chat_deletion_router(db, now, AUDIO_PATH))
app.include_router(build_life_router(db, now, new_id))
app.include_router(build_worldbook_router(db, now, new_id))
app.include_router(build_qqmusic_router(db))
app.include_router(build_life_clock_router(db, now))
app.include_router(build_site_router(db, now, new_id))
app.include_router(build_repository_router(db, now, new_id))


class ChatRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    request_id: str | None = Field(default=None, min_length=8, max_length=100)


class MemoryCreate(BaseModel):
    layer: MemoryLayer
    content: str = Field(min_length=1, max_length=12000)
    summary: str = Field(default="", max_length=2000)
    status: MemoryStatus = "candidate"
    importance: float = Field(default=5, ge=0, le=10)
    valence: float | None = Field(default=None, ge=-1, le=1)
    arousal: float | None = Field(default=None, ge=0, le=1)
    confidence: float = Field(default=0.5, ge=0, le=1)
    occurred_at: str | None = None
    source_type: str = Field(default="manual", max_length=80)
    source_id: str | None = Field(default=None, max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=30)
    evidence: str | None = Field(default=None, max_length=50000)


class MemoryStatusUpdate(BaseModel):
    status: MemoryStatus


class MemoryUpdate(BaseModel):
    layer: MemoryLayer
    content: str = Field(min_length=1, max_length=12000)
    summary: str = Field(default="", max_length=2000)
    importance: float = Field(default=5, ge=0, le=10)
    confidence: float = Field(default=0.5, ge=0, le=1)
    tags: list[str] = Field(default_factory=list, max_length=30)


class MemoryJobCreate(BaseModel):
    job_type: Literal["import", "extract", "embed", "merge", "backup"]
    payload: dict = Field(default_factory=dict)


class FeedbackCreate(BaseModel):
    message_id: str
    scene: str = Field(default="unknown", max_length=80)
    verdict: Literal["like", "dislike"]
    reason: str = Field(default="", max_length=1000)


class CallStart(BaseModel):
    direction: Literal["incoming", "outgoing"] = "outgoing"


class CallTurnCreate(BaseModel):
    speaker: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=4000)


class CallEnd(BaseModel):
    status: Literal["answered", "missed", "declined"] = "answered"


class CallReply(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


def message_dict(row: sqlite3.Row) -> dict:
    result = {"id": row["id"], "speaker": row["speaker"], "kind": row["kind"], "text": row["text"], "createdAt": row["created_at"], "callId": row["call_id"]}
    keys = row.keys()
    if "audio_id" in keys and row["audio_id"]:
        result.update({"audioUrl": f"/api/voice/assets/{row['audio_id']}/audio", "durationMs": row["duration_ms"], "voiceStatus": row["voice_status"]})
    return result


def memory_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "layer": row["layer"], "content": row["content"], "summary": row["summary"],
        "status": row["status"], "importance": row["importance"], "valence": row["valence"],
        "arousal": row["arousal"], "confidence": row["confidence"], "occurredAt": row["occurred_at"],
        "createdAt": row["created_at"], "updatedAt": row["updated_at"],
        "lastReinforcedAt": row["last_reinforced_at"], "sourceType": row["source_type"],
        "sourceId": row["source_id"], "sourceHash": row["source_hash"],
        "tags": json.loads(row["tags_json"] or "[]"), "embeddingStatus": row["embedding_status"],
    }


def call_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "direction": row["direction"], "status": row["status"],
        "startedAt": row["started_at"], "answeredAt": row["answered_at"], "endedAt": row["ended_at"],
        "durationSeconds": row["duration_seconds"], "turns": json.loads(row["turns_json"] or "[]"),
    }


def query_terms(value: str) -> set[str]:
    lowered = value.lower()
    latin = re.findall(r"[a-z0-9_]+", lowered)
    chinese = re.findall(r"[\u4e00-\u9fff]", lowered)
    pairs = ["".join(chinese[index:index + 2]) for index in range(max(0, len(chinese) - 1))]
    return {term for term in [*latin, *chinese, *pairs] if term.strip()}


def ngrams(value: str, size: int = 2) -> dict[str, int]:
    compact = re.sub(r"\s+", "", value.lower())
    grams: dict[str, int] = {}
    for index in range(max(0, len(compact) - size + 1)):
        gram = compact[index:index + size]
        grams[gram] = grams.get(gram, 0) + 1
    return grams


def cosine_similarity(left: dict[str, int], right: dict[str, int]) -> float:
    if not left or not right:
        return 0
    dot = sum(value * right.get(key, 0) for key, value in left.items())
    left_norm = math.sqrt(sum(value * value for value in left.values()))
    right_norm = math.sqrt(sum(value * value for value in right.values()))
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0


def retrieve_memories(connection: sqlite3.Connection, query: str, limit: int = 8) -> list[tuple[sqlite3.Row, float]]:
    terms = query_terms(query)
    query_grams = ngrams(query)
    rows = connection.execute(
        "SELECT * FROM current_memories WHERE status='active' ORDER BY importance DESC,COALESCE(last_reinforced_at,occurred_at,created_at) DESC LIMIT 250"
    ).fetchall()
    scored: list[tuple[sqlite3.Row, float]] = []
    for row in rows:
        haystack = " ".join((row["content"], row["summary"], row["tags_json"])).lower()
        overlap = sum(1 for term in terms if term in haystack)
        semantic = cosine_similarity(query_grams, ngrams(haystack))
        layer_bonus = 0
        score = overlap * 3.2 + semantic * 9 + float(row["importance"]) * 0.55 + float(row["confidence"]) + layer_bonus
        if overlap or semantic >= 0.12:
            scored.append((row, score))
    scored.sort(key=lambda item: item[1], reverse=True)
    return scored[:limit]


def interaction_feedback(connection: sqlite3.Connection, scene: str, limit: int = 6) -> list[str]:
    """Use feedback as bounded scene hints, never as unverified persona facts."""
    rows = connection.execute(
        """SELECT f.verdict,f.reason,m.text,COALESCE(r.scene,f.scene) actual_scene
        FROM memory_feedback f JOIN current_messages m ON m.id=f.message_id
        LEFT JOIN chat_runs r ON r.assistant_message_id=f.message_id
        WHERE COALESCE(r.scene,f.scene)=? OR f.scene='chat'
        ORDER BY CASE WHEN COALESCE(r.scene,f.scene)=? THEN 0 ELSE 1 END,f.created_at DESC LIMIT ?""",
        (scene, scene, limit),
    ).fetchall()
    hints: list[str] = []
    for row in rows:
        reply = re.sub(r"\s+", " ", row["text"]).strip()[:240]
        if row["verdict"] == "like":
            hints.append(f"[同类情境曾被认可] {reply}（学习回应判断与节奏，不照抄句子）")
        else:
            reason = re.sub(r"\s+", " ", row["reason"] or "").strip()[:160]
            suffix = f"；用户指出：{reason}" if reason else ""
            hints.append(f"[同类情境需要避免] {reply}{suffix}（这是修正信号，不是新的角色事实）")
    return hints


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def prepare_chat(body: ChatRequest) -> tuple[dict, list[sqlite3.Row], list[tuple[sqlite3.Row, float]], object, str, str]:
    run_id = body.request_id or new_id()
    with db() as connection:
        if connection.execute("SELECT 1 FROM chat_run_tombstones WHERE id=?", (run_id,)).fetchone():
            raise HTTPException(409, "这次发送对应的聊天已删除，请重新发送")
        old_run = connection.execute("SELECT created_at FROM chat_runs WHERE id=?", (run_id,)).fetchone()
        if old_run and old_run[0] < identity_state(connection)["context_since"]:
            raise HTTPException(409, "这次发送属于旧人格，请重新发起")
        existing = connection.execute("SELECT * FROM chat_runs WHERE id=? AND created_at>=(SELECT context_since FROM identity_state WHERE id=1)", (run_id,)).fetchone()
        if existing and existing["status"] == "complete" and existing["assistant_message_id"]:
            user_row = connection.execute("SELECT * FROM messages WHERE id=?", (existing["user_message_id"],)).fetchone()
            assistant_row = connection.execute("SELECT * FROM messages WHERE id=?", (existing["assistant_message_id"],)).fetchone()
            return message_dict(user_row), [], [], None, run_id, message_dict(assistant_row)["text"]
        if existing:
            user_row = connection.execute("SELECT * FROM messages WHERE id=?", (existing["user_message_id"],)).fetchone()
            user = message_dict(user_row)
        else:
            user = {"id": new_id(), "speaker": "user", "kind": "text", "text": body.text.strip(), "createdAt": now(), "callId": None}
            scene = detect_scene(user["text"])
            connection.execute("INSERT INTO messages VALUES(?,?,?,?,?,?)", (user["id"], "user", "text", user["text"], user["createdAt"], None))
            install_proactive_schema(connection, now)
            connection.execute("UPDATE proactive_events SET status='answered',answered_at=? WHERE status='sent' AND answered_at IS NULL", (user["createdAt"],))
            connection.execute(
                "INSERT INTO chat_runs(id,user_message_id,status,scene,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                (run_id, user["id"], "pending", scene.name, user["createdAt"], user["createdAt"]),
            )
        recent = list(connection.execute("SELECT speaker,text FROM current_messages ORDER BY created_at DESC LIMIT 24"))[::-1]
        scene = detect_scene(user["text"])
        advance_morning(connection, now())
        record_life_event(connection, user["createdAt"], run_id, scene.name)
        selected = retrieve_memories(connection, user["text"], 8)
        profiles = profile_prompt(connection, now)
        worldbook = worldbook_prompt(connection, user["text"])
        feedback = interaction_feedback(connection, scene.name)
        legacy = []
    prompt_memories = [f"[{row['layer']}] {row['summary'] or row['content']}" for row, _ in selected]
    if not prompt_memories:
        prompt_memories = [f"[旧版/{item['category']}] {item['text']}" for item in legacy]
    prompt_memories = [*profiles, *worldbook, *prompt_memories, *feedback]
    payload = {
        "model": model_name(),
        "messages": [{"role": "system", "content": build_system_prompt(scene, prompt_memories) + THOUGHT_PROMPT}, *[
            {"role": "assistant" if item["speaker"] == "assistant" else "user", "content": item["text"]} for item in recent
        ]],
        "temperature": 0.8,
        "stream": True,
    }
    with db() as connection:
        connection.execute(
            "UPDATE chat_runs SET status='streaming',scene=?,memory_ids_json=?,error=NULL,updated_at=? WHERE id=?",
            (scene.name, json.dumps([row["id"] for row, _ in selected]), now(), run_id),
        )
    return user, recent, selected, payload, run_id, ""


def finish_chat(run_id: str, answer: str, selected: list[tuple[sqlite3.Row, float]]) -> dict:
    assistant = {"id": new_id(), "speaker": "assistant", "kind": "text", "text": answer.strip(), "createdAt": now(), "callId": None}
    with db() as connection:
        run = connection.execute("SELECT created_at FROM chat_runs WHERE id=?", (run_id,)).fetchone()
        if not run or run[0] < identity_state(connection)["context_since"]:
            raise HTTPException(409, "人格已更新，请重新发送")
        connection.execute("INSERT INTO messages VALUES(?,?,?,?,?,?)", (assistant["id"], "assistant", "text", assistant["text"], assistant["createdAt"], None))
        connection.execute("UPDATE chat_runs SET assistant_message_id=?,status='complete',updated_at=? WHERE id=?", (assistant["id"], now(), run_id))
        for rank, (row, score) in enumerate(selected, start=1):
            if not connection.execute("SELECT 1 FROM memory_items WHERE id=?",(row["id"],)).fetchone(): continue
            connection.execute("INSERT OR IGNORE INTO memory_usage VALUES(?,?,?,?,?)", (assistant["id"], row["id"], rank, score, now()))
    return assistant


@app.get("/health")
def health() -> dict:
    with db() as connection:
        memory_count = connection.execute("SELECT COUNT(*) FROM memory_items WHERE status!='deleted'").fetchone()[0]
    return {"ok": True, "database": DB_PATH.name, "modelConfigured": bool(model_key()), "memorySchema": 2, "identityMigration": identity_state(connection)["migration"], "deletedLegacyMemories": identity_state(connection)["deleted_count"], "memoryCount": memory_count, "revision": os.getenv("RENDER_GIT_COMMIT", "")}


@app.post("/api/cloud-backup/sync")
def sync_cloud_backup() -> dict:
    try:
        return upload_cloud_snapshot(DB_PATH, AUDIO_PATH, MEDIA_PATH)
    except httpx.HTTPStatusError as exc:
        upstream = exc.response.text.strip().replace("\n", " ")[:300]
        detail = f"Supabase 返回 {exc.response.status_code}"
        if upstream:
            detail = f"{detail}: {upstream}"
        raise HTTPException(status_code=502, detail=detail) from exc
    except (httpx.HTTPError, OSError, sqlite3.Error, zipfile.BadZipFile) as exc:
        raise HTTPException(status_code=502, detail=f"云端数据快照同步失败: {type(exc).__name__}") from exc


@app.get("/api/session")
def private_session() -> dict:
    return {"ok": True, "authenticated": True}


@app.get("/api/readiness")
def service_readiness() -> dict:
    checks = {
        "database": False,
        "deepseek": bool(model_key().strip()),
        "minimax": bool(os.getenv("MINIMAX_API_KEY", "").strip() and os.getenv("MINIMAX_VOICE_ID", "").strip()),
        "scheduler": bool(os.getenv("SCHEDULER_TOKEN", "").strip()),
        "accessProtection": bool(os.getenv("MLP_ACCESS_TOKEN", "").strip()),
        "cloudBackup": cloud_snapshot_configured(),
        "push": False,
        "qqmusic": bool(os.getenv("QQMUSIC_API_KEY", "").strip()),
    }
    try:
        with db() as connection:
            checks["database"] = connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    except sqlite3.Error:
        checks["database"] = False
    try:
        vapid_config()
        checks["push"] = True
    except (OSError, ValueError, KeyError, RuntimeError, ImportError):
        checks["push"] = False
    missing = [name for name, configured in checks.items() if not configured]
    return {"ready": not missing, "checks": checks, "missing": missing}


@app.get("/api/messages")
def messages(limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0)) -> list[dict]:
    with db() as connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS audio_assets(
        id TEXT PRIMARY KEY,message_id TEXT NOT NULL UNIQUE,path TEXT NOT NULL,mime_type TEXT NOT NULL,
        duration_ms INTEGER NOT NULL DEFAULT 0,transcript TEXT NOT NULL,status TEXT NOT NULL,error TEXT,
        created_at TEXT NOT NULL,updated_at TEXT NOT NULL)""")
        rows = connection.execute(
            """SELECT * FROM (
            SELECT m.*,a.id audio_id,a.duration_ms,a.status voice_status FROM messages m
            LEFT JOIN audio_assets a ON a.message_id=m.id
            ORDER BY m.created_at DESC,m.id DESC LIMIT ? OFFSET ?
            ) ORDER BY created_at ASC,id ASC""", (limit, offset),
        ).fetchall()
        return [message_dict(row) for row in rows]


@app.get("/api/memories")
def memories(status: MemoryStatus | None = None, layer: MemoryLayer | None = None, limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0)) -> list[dict]:
    clauses = ["status!='deleted'"]
    values: list[object] = []
    if status:
        clauses.append("status=?")
        values.append(status)
    if layer:
        clauses.append("layer=?")
        values.append(layer)
    values.extend((limit, offset))
    with db() as connection:
        rows = connection.execute(f"SELECT * FROM memory_items WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC LIMIT ? OFFSET ?", values).fetchall()
    return [memory_dict(row) for row in rows]


@app.post("/api/memories", status_code=201)
def create_memory(body: MemoryCreate) -> dict:
    memory_id = new_id()
    normalized, digest = body.content.strip(), content_hash(body.content.strip())
    try:
        with db() as connection:
            timestamp = now()
            connection.execute(
                "INSERT INTO memory_items(id,layer,content,summary,status,importance,valence,arousal,confidence,occurred_at,created_at,updated_at,source_type,source_id,source_hash,tags_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (memory_id, body.layer, normalized, body.summary.strip(), body.status, body.importance, body.valence, body.arousal, body.confidence, body.occurred_at, timestamp, timestamp, body.source_type, body.source_id, digest, json.dumps(body.tags, ensure_ascii=False)),
            )
            if body.evidence:
                raw = body.evidence.strip()
                connection.execute("INSERT INTO memory_evidence VALUES(?,?,?,?,?,?,?,?)", (new_id(), memory_id, body.source_id, None, None, raw, content_hash(raw), timestamp))
            row = connection.execute("SELECT * FROM memory_items WHERE id=?", (memory_id,)).fetchone()
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="相同内容已经存在于这一记忆层") from exc
    if row is None:
        raise HTTPException(409, "这条内容已被遗忘，不能自动重新写入")
    return memory_dict(row)


@app.patch("/api/memories/{memory_id}/status")
def update_memory_status(memory_id: str, body: MemoryStatusUpdate) -> dict:
    with db() as connection:
        if body.status == "deleted":
            row = connection.execute("SELECT * FROM memory_items WHERE id=?",(memory_id,)).fetchone()
            if not row: raise HTTPException(404,"没有找到这条记忆")
            previous=memory_dict(row)
            forget(connection,[memory_id],now)
            return {**previous,"status":"deleted"}
        cursor = connection.execute("UPDATE memory_items SET status=?,updated_at=? WHERE id=?", (body.status, now(), memory_id))
        if not cursor.rowcount:
            raise HTTPException(status_code=404, detail="没有找到这条记忆")
        row = connection.execute("SELECT * FROM memory_items WHERE id=?", (memory_id,)).fetchone()
    return memory_dict(row)


@app.put("/api/memories/{memory_id}")
def update_memory(memory_id: str, body: MemoryUpdate) -> dict:
    normalized, timestamp = body.content.strip(), now()
    try:
        with db() as connection:
            cursor = connection.execute(
                """UPDATE memory_items SET layer=?,content=?,summary=?,importance=?,confidence=?,tags_json=?,
                source_hash=?,updated_at=? WHERE id=? AND status!='deleted'""",
                (body.layer, normalized, body.summary.strip(), body.importance, body.confidence,
                 json.dumps(body.tags, ensure_ascii=False), content_hash(normalized), timestamp, memory_id),
            )
            if not cursor.rowcount:
                raise HTTPException(status_code=404, detail="没有找到这条记忆")
            row = connection.execute("SELECT * FROM memory_items WHERE id=?", (memory_id,)).fetchone()
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="修改后的内容与现有记忆重复") from exc
    return memory_dict(row)


@app.post("/api/memories/{memory_id}/reinforce")
def reinforce_memory(memory_id: str) -> dict:
    timestamp = now()
    with db() as connection:
        cursor = connection.execute(
            "UPDATE memory_items SET last_reinforced_at=?,confidence=MIN(1,confidence+0.05),updated_at=? WHERE id=? AND status='active'",
            (timestamp, timestamp, memory_id),
        )
        if not cursor.rowcount:
            raise HTTPException(status_code=404, detail="只有正在使用的记忆可以加强")
        row = connection.execute("SELECT * FROM memory_items WHERE id=?", (memory_id,)).fetchone()
    return memory_dict(row)


@app.get("/api/memories/{memory_id}/evidence")
def memory_evidence(memory_id: str) -> list[dict]:
    with db() as connection:
        if not connection.execute("SELECT 1 FROM memory_items WHERE id=?", (memory_id,)).fetchone():
            raise HTTPException(status_code=404, detail="没有找到这条记忆")
        rows = connection.execute("SELECT * FROM memory_evidence WHERE memory_id=? ORDER BY created_at", (memory_id,)).fetchall()
    return [dict(row) for row in rows]


class MemoryBulkDelete(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=5000)
    confirm: Literal[True]

@app.post('/api/memories/bulk-delete')
def bulk_delete_memories(body: MemoryBulkDelete):
    with db() as connection:
        count = forget(connection, body.ids, now)
    return {'deleted': count}

@app.delete('/api/memories/{memory_id}')
def delete_memory(memory_id: str):
    with db() as connection:
        forget(connection, [memory_id], now)
    return {'deleted': True}


@app.get("/api/memory-search")
def memory_search(q: str = Query(min_length=1, max_length=1000), limit: int = Query(default=8, ge=1, le=30)) -> list[dict]:
    with db() as connection:
        results = retrieve_memories(connection, q, limit)
    return [{**memory_dict(row), "score": round(score, 3), "retrieval": "keyword-fallback"} for row, score in results]


@app.post("/api/memory-jobs", status_code=201)
def create_memory_job(body: MemoryJobCreate) -> dict:
    job_id, timestamp = new_id(), now()
    with db() as connection:
        connection.execute("INSERT INTO memory_jobs VALUES(?,?,?,?,?,?,?,?,?)", (job_id, body.job_type, "pending", None, 0, None, json.dumps(body.payload, ensure_ascii=False), timestamp, timestamp))
        row = connection.execute("SELECT * FROM memory_jobs WHERE id=?", (job_id,)).fetchone()
    return dict(row)


@app.get("/api/memory-jobs/{job_id}")
def get_memory_job(job_id: str) -> dict:
    with db() as connection:
        row = connection.execute("SELECT * FROM memory_jobs WHERE id=?", (job_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="没有找到这个记忆任务")
    return dict(row)


@app.post("/api/memory-feedback", status_code=201)
def create_feedback(body: FeedbackCreate) -> dict:
    feedback_id, timestamp = new_id(), now()
    with db() as connection:
        run = connection.execute("SELECT scene FROM chat_runs WHERE assistant_message_id=?", (body.message_id,)).fetchone()
        scene = run["scene"] if run else body.scene
        connection.execute("INSERT INTO memory_feedback VALUES(?,?,?,?,?,?)", (feedback_id, body.message_id, scene, body.verdict, body.reason.strip(), timestamp))
        delta = 0.03 if body.verdict == "like" else -0.03
        connection.execute(
            """UPDATE memory_items SET confidence=MAX(0,MIN(1,confidence+?)),updated_at=?
            WHERE layer IN ('sample','relationship') AND id IN (SELECT memory_id FROM memory_usage WHERE message_id=?)""",
            (delta, timestamp, body.message_id),
        )
    return {"id": feedback_id, **body.model_dump(), "scene": scene, "createdAt": timestamp}


@app.get("/api/calls")
def list_calls(limit: int = Query(default=50, ge=1, le=200)) -> list[dict]:
    with db() as connection:
        rows = connection.execute("SELECT * FROM calls ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
    return [call_dict(row) for row in rows]


@app.post("/api/calls", status_code=201)
def start_call(body: CallStart) -> dict:
    call_id, timestamp = new_id(), now()
    with db() as connection:
        connection.execute("INSERT INTO calls(id,direction,status,started_at,ended_at,duration_seconds,turns_json,answered_at) VALUES(?,?,?,?,?,?,?,?)", (call_id, body.direction, "active", timestamp, None, 0, "[]", timestamp))
    return {"id": call_id, "direction": body.direction, "status": "active", "startedAt": timestamp, "answeredAt": timestamp, "durationSeconds": 0, "turns": []}


@app.post("/api/calls/{call_id}/turns", status_code=201)
def add_call_turn(call_id: str, body: CallTurnCreate) -> dict:
    timestamp, message_id = now(), new_id()
    turn = {"speaker": body.speaker, "text": body.text.strip(), "createdAt": timestamp, "messageId": message_id}
    with db() as connection:
        assert_source(connection, "call", call_id)
        row = connection.execute("SELECT * FROM calls WHERE id=? AND status='active'", (call_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="通话不存在或已经结束")
        turns = json.loads(row["turns_json"] or "[]")
        turns.append(turn)
        connection.execute("UPDATE calls SET turns_json=? WHERE id=?", (json.dumps(turns, ensure_ascii=False), call_id))
        connection.execute("INSERT INTO messages VALUES(?,?,?,?,?,?)", (message_id, body.speaker, "text", turn["text"], timestamp, call_id))
    return turn


@app.post("/api/calls/{call_id}/answer")
def answer_call(call_id: str) -> dict:
    answered = now()
    opener = None
    with db() as connection:
        cursor = connection.execute("UPDATE calls SET status='active',answered_at=? WHERE id=? AND status='ringing'", (answered, call_id))
        if not cursor.rowcount:
            raise HTTPException(status_code=404, detail="来电不存在或已经处理")
        event = connection.execute("SELECT text FROM proactive_events WHERE call_id=? ORDER BY created_at DESC LIMIT 1", (call_id,)).fetchone()
        opener = str(event["text"] or "").strip() if event else None
        connection.execute("UPDATE proactive_events SET status='answered',answered_at=? WHERE call_id=?", (now(), call_id))
    if opener:
        add_call_turn(call_id, CallTurnCreate(speaker="assistant", text=opener))
    with db() as connection:
        row = connection.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchone()
    return call_dict(row)


@app.post("/api/calls/{call_id}/opening")
async def open_outgoing_call(call_id: str) -> dict:
    """Let the companion answer an outgoing call once, then reuse that turn after retries."""
    api_key = model_key()
    if not api_key:
        raise HTTPException(status_code=503, detail="服务端尚未配置 DeepSeek API Key")
    with db() as connection:
        call = connection.execute(
            "SELECT * FROM calls WHERE id=? AND direction='outgoing' AND status='active'", (call_id,),
        ).fetchone()
        if not call:
            raise HTTPException(status_code=404, detail="没有找到正在进行的拨出电话")
        turns = json.loads(call["turns_json"] or "[]")
        if turns:
            first = turns[0]
            return {"assistant": {"messageId": first.get("messageId"), "text": first["text"]}, "cached": True}
        recent = connection.execute(
            "SELECT speaker,text FROM current_messages WHERE call_id IS NULL ORDER BY created_at DESC LIMIT 12"
        ).fetchall()[::-1]
        query = "用户刚刚主动给陪伴对象打来电话"
        selected = retrieve_memories(connection, query, 6)
        profiles = profile_prompt(connection, now)
        worldbook = worldbook_prompt(connection, "\n".join(row["text"] for row in recent))
        feedback = interaction_feedback(connection, "daily")
    memories = [*profiles, *worldbook, *[f"[{row['layer']}] {row['summary'] or row['content']}" for row, _ in selected], *feedback]
    system = build_system_prompt(detect_scene(query), memories) + (
        "\n用户刚主动拨通了你的电话。你先自然接电话，说一到两句简短口语。"
        "可以结合最近的事回应，但不要写动作、括号、旁白、标签，也不要解释规则。"
    )
    payload = {
        "model": model_name(),
        "messages": [{"role": "system", "content": system}, *[
            {"role": "user" if row["speaker"] == "user" else "assistant", "content": row["text"]} for row in recent
        ], {"role": "user", "content": "（电话接通）"}],
        "temperature": 0.85,
    }
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            model_url(),
            headers={"Authorization": f"Bearer {api_key}"}, json=payload,
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail="电话接通了，但开场暂时没有生成")
    try:
        answer = response.json()["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=502, detail="电话开场返回格式错误") from exc
    turn = add_call_turn(call_id, CallTurnCreate(speaker="assistant", text=answer))
    return {"assistant": {"messageId": turn["messageId"], "text": answer}, "cached": False}


@app.post("/api/calls/{call_id}/end")
def end_call(call_id: str, body: CallEnd) -> dict:
    ended = datetime.now(timezone.utc)
    with db() as connection:
        row = connection.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="没有找到这次通话")
        if row["status"] not in {"active", "ringing"}:
            return call_dict(row)
        if row["status"] == "ringing" and body.status == "answered":
            raise HTTPException(status_code=409, detail="请先接听来电")
        connected_at = datetime.fromisoformat(row["answered_at"] or row["started_at"])
        duration = max(0, int((ended - connected_at).total_seconds())) if body.status == "answered" else 0
        connection.execute("UPDATE calls SET status=?,ended_at=?,duration_seconds=? WHERE id=?", (body.status, ended.isoformat(), duration, call_id))
        label = "通话" if body.status == "answered" else ("未接来电" if body.status == "missed" else "已拒绝来电")
        event_text = f"{label} · {duration // 60:02d}:{duration % 60:02d}" if duration else label
        connection.execute("INSERT INTO messages VALUES(?,?,?,?,?,?)", (new_id(), "assistant", "call_event", event_text, ended.isoformat(), call_id))
        if body.status in {"missed", "declined"}:
            connection.execute(
                "UPDATE proactive_events SET status=?,answered_at=? WHERE call_id=? AND status='sent'",
                (body.status, ended.isoformat(), call_id),
            )
        updated = connection.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchone()
    return call_dict(updated)


@app.post("/api/calls/{call_id}/reply")
async def reply_in_call(call_id: str, body: CallReply) -> dict:
    api_key = model_key()
    if not api_key:
        raise HTTPException(status_code=503, detail="服务端尚未配置 DeepSeek API Key")
    user_turn = add_call_turn(call_id, CallTurnCreate(speaker="user", text=body.text))
    scene = detect_scene(body.text)
    with db() as connection:
        assert_source(connection, "call", call_id)
        call = connection.execute("SELECT * FROM calls WHERE id=? AND status='active'", (call_id,)).fetchone()
        if not call:
            raise HTTPException(status_code=404, detail="通话已经结束")
        turns = json.loads(call["turns_json"] or "[]")[-20:]
        selected = retrieve_memories(connection, body.text, 7)
        profiles = profile_prompt(connection, now)
        worldbook = worldbook_prompt(connection, body.text)
        feedback = interaction_feedback(connection, scene.name)
    memories = [*profiles, *worldbook, *[f"[{row['layer']}] {row['summary'] or row['content']}" for row, _ in selected], *feedback]
    system = build_system_prompt(scene, memories) + "\n你们正在实时语音通话。说得自然、短一些，像真的电话口语；不要写动作括号、旁白、标签或舞台说明。"
    payload = {
        "model": model_name(),
        "messages": [{"role": "system", "content": system}, *[
            {"role": "assistant" if item["speaker"] == "assistant" else "user", "content": item["text"]} for item in turns
        ]],
        "temperature": 0.82,
        "stream": False,
    }
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            model_url(),
            headers={"Authorization": f"Bearer {api_key}"}, json=payload,
        )
    if response.is_error:
        raise HTTPException(status_code=502, detail="通话回复暂时中断")
    try:
        answer = response.json()["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=502, detail="通话回复格式错误") from exc
    assistant_turn = add_call_turn(call_id, CallTurnCreate(speaker="assistant", text=answer))
    return {"user": user_turn, "assistant": assistant_turn, "memoryIds": [row["id"] for row, _ in selected]}


@app.post("/api/calls/{call_id}/memory-candidates")
async def extract_call_memories(call_id: str) -> dict:
    with db() as connection:
        request_epoch = identity_state(connection)["epoch"]
        extraction_started = now()
    api_key = model_key()
    if not api_key:
        raise HTTPException(status_code=503, detail="服务端尚未配置 DeepSeek API Key")
    job_id = f"call-memory:{call_id}"
    with db() as connection:
        assert_source(connection, "call", call_id)
        call = connection.execute("SELECT * FROM calls WHERE id=? AND status='answered'", (call_id,)).fetchone()
        if not call:
            raise HTTPException(status_code=404, detail="通话尚未正常结束")
        existing = connection.execute("SELECT * FROM memory_jobs WHERE id=?", (job_id,)).fetchone()
        if existing and existing["status"] == "done":
            rows = connection.execute("SELECT * FROM memory_items WHERE source_type='call' AND source_id=? ORDER BY created_at", (call_id,)).fetchall()
            return {"created": 0, "items": [memory_dict(row) for row in rows], "cached": True}
        turns = json.loads(call["turns_json"] or "[]")
        if len(turns) < 2:
            return {"created": 0, "items": [], "cached": False}
        timestamp = now()
        payload = json.dumps({"callId": call_id, "turns": len(turns)}, ensure_ascii=False)
        connection.execute(
            """INSERT INTO memory_jobs VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            status='running',attempts=memory_jobs.attempts+1,last_error=NULL,payload_json=excluded.payload_json,updated_at=excluded.updated_at""",
            (job_id, "call_extract", "running", None, 1, None, payload, timestamp, timestamp),
        )
    transcript = "\n".join(f"{'用户' if turn['speaker']=='user' else '陪伴对象'}：{turn['text']}" for turn in turns)[:50000]
    prompt = f"""从这次真实电话中提取少量值得长期保留的记忆候选。普通寒暄不要提取，不要编造。
分类只能是 relationship、user、event、feeling、plan、sample。
返回严格 JSON：{{"candidates":[{{"layer":"event","summary":"简洁事实","evidence":"支持该事实的电话原文","confidence":0.8}}]}}。
没有值得保留的内容就返回 {{"candidates":[]}}。
电话原文：
{transcript}"""
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                model_url(),
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": model_name(), "messages": [{"role": "user", "content": prompt}], "temperature": 0.15, "response_format": {"type": "json_object"}},
            )
        response.raise_for_status()
        candidates = parse_candidate_payload(response.json()["choices"][0]["message"]["content"])
        created_ids: list[str] = []
        with db() as connection:
            assert_current(connection, request_epoch)
            if connection.execute("SELECT 1 FROM memory_tombstones WHERE deleted_at>=? LIMIT 1",(extraction_started,)).fetchone():
                raise HTTPException(409, "记忆已更新，请重新整理")
            for candidate in candidates:
                memory_id, timestamp = new_id(), now()
                digest = content_hash(candidate["summary"])
                cursor = connection.execute(
                    """INSERT OR IGNORE INTO memory_items(id,layer,content,summary,status,importance,confidence,occurred_at,
                    created_at,updated_at,source_type,source_id,source_hash,tags_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (memory_id, candidate["layer"], candidate["summary"], candidate["summary"], "candidate", 7.0,
                     candidate["confidence"], call["ended_at"], timestamp, timestamp, "call", call_id, digest, "[]"),
                )
                if cursor.rowcount:
                    evidence = candidate["evidence"][:50000]
                    connection.execute(
                        "INSERT INTO memory_evidence VALUES(?,?,?,?,?,?,?,?)",
                        (new_id(), memory_id, call_id, turns[0].get("messageId"), turns[-1].get("messageId"), evidence, content_hash(evidence), timestamp),
                    )
                    created_ids.append(memory_id)
            connection.execute("UPDATE memory_jobs SET status='done',cursor=?,updated_at=? WHERE id=?", (str(len(candidates)), now(), job_id))
            rows = [connection.execute("SELECT * FROM memory_items WHERE id=?", (memory_id,)).fetchone() for memory_id in created_ids]
        return {"created": len(rows), "items": [memory_dict(row) for row in rows], "cached": False}
    except (httpx.HTTPError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        with db() as connection:
            connection.execute("UPDATE memory_jobs SET status='failed',last_error=?,updated_at=? WHERE id=?", (str(exc)[:500], now(), job_id))
        raise HTTPException(status_code=502, detail="通话记忆提取暂时失败，可以稍后重试") from exc


@app.post("/api/memories/extract-recent")
async def extract_recent_chat_memories() -> dict:
    """Turn settled v2 chat into reviewable memory candidates without blocking replies."""
    with db() as connection:
        request_epoch = identity_state(connection)["epoch"]
        extraction_started = now()
    api_key = model_key()
    if not api_key:
        raise HTTPException(status_code=503, detail="服务端尚未配置 DeepSeek API Key")
    job_id = "recent-chat-memory"
    cutoff = (datetime.now(timezone.utc).timestamp() - 600)
    cutoff_iso = datetime.fromtimestamp(cutoff, timezone.utc).isoformat()
    with db() as connection:
        existing = connection.execute("SELECT * FROM memory_jobs WHERE id=?", (job_id,)).fetchone()
        if existing and existing["status"] == "running":
            try:
                age = datetime.now(timezone.utc) - datetime.fromisoformat(existing["updated_at"])
                if age.total_seconds() < 180:
                    return {"created": 0, "items": [], "processed": 0, "waiting": 0, "reason": "最近聊天正在整理"}
            except (TypeError, ValueError):
                pass
        cursor_time = identity_state(connection)["context_since"]
        cursor_id = ""
        if existing and existing["cursor"]:
            try:
                cursor_data = json.loads(existing["cursor"])
                cursor_time, cursor_id = max(cursor_time, str(cursor_data.get("createdAt") or "")), str(cursor_data.get("id") or "")
            except (json.JSONDecodeError, AttributeError):
                cursor_time = str(existing["cursor"])
        rows = connection.execute(
            """SELECT id,speaker,text,created_at FROM current_messages
            WHERE call_id IS NULL AND kind IN ('text','voice') AND created_at<=?
            AND (created_at>? OR (created_at=? AND id>?))
            ORDER BY created_at,id LIMIT 40""",
            (cutoff_iso, cursor_time, cursor_time, cursor_id),
        ).fetchall()
        if len(rows) < 4:
            return {"created": 0, "items": [], "processed": 0, "waiting": len(rows), "reason": "等待形成完整对话片段"}
        timestamp = now()
        payload = json.dumps({"first": rows[0]["id"], "last": rows[-1]["id"], "messages": len(rows)}, ensure_ascii=False)
        connection.execute(
            """INSERT INTO memory_jobs VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            status='running',attempts=memory_jobs.attempts+1,last_error=NULL,payload_json=excluded.payload_json,updated_at=excluded.updated_at""",
            (job_id, "recent_chat_extract", "running", existing["cursor"] if existing else None, 1, None, payload, timestamp, timestamp),
        )
    transcript = "\n".join(f"{'用户' if row['speaker']=='user' else '陪伴对象'}：{row['text']}" for row in rows)[:50000]
    prompt = f"""从这段已经结束一会儿的真实聊天中，提取少量值得长期保留的记忆候选。普通寒暄不要提取，不要把台词改写成人格事实，不要编造。
分类只能是 relationship、user、event、feeling、plan、sample。
返回严格 JSON：{{"candidates":[{{"layer":"event","summary":"简洁事实","evidence":"支持该事实的聊天原文","confidence":0.8}}]}}。
没有值得保留的内容就返回 {{"candidates":[]}}。
聊天原文：
{transcript}"""
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                model_url(),
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": model_name(), "messages": [{"role": "user", "content": prompt}], "temperature": 0.15, "response_format": {"type": "json_object"}},
            )
        response.raise_for_status()
        candidates = parse_candidate_payload(response.json()["choices"][0]["message"]["content"])
        created_ids: list[str] = []
        source_id = f"live-chat:{rows[0]['id']}:{rows[-1]['id']}"
        with db() as connection:
            assert_current(connection, request_epoch)
            if connection.execute("SELECT 1 FROM memory_tombstones WHERE deleted_at>=? LIMIT 1",(extraction_started,)).fetchone():
                raise HTTPException(409, "记忆已更新，请重新整理")
            for candidate in candidates:
                memory_id, timestamp = new_id(), now()
                cursor = connection.execute(
                    """INSERT OR IGNORE INTO memory_items(id,layer,content,summary,status,importance,confidence,occurred_at,
                    created_at,updated_at,source_type,source_id,source_hash,tags_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (memory_id, candidate["layer"], candidate["summary"], candidate["summary"], "candidate", 6.5,
                     candidate["confidence"], rows[-1]["created_at"], timestamp, timestamp, "live_chat", source_id,
                     content_hash(candidate["summary"]), "[]"),
                )
                if cursor.rowcount:
                    evidence = candidate["evidence"][:50000]
                    connection.execute(
                        "INSERT INTO memory_evidence VALUES(?,?,?,?,?,?,?,?)",
                        (new_id(), memory_id, source_id, rows[0]["id"], rows[-1]["id"], evidence, content_hash(evidence), timestamp),
                    )
                    created_ids.append(memory_id)
            next_cursor = json.dumps({"createdAt": rows[-1]["created_at"], "id": rows[-1]["id"]})
            connection.execute("UPDATE memory_jobs SET status='done',cursor=?,updated_at=? WHERE id=?", (next_cursor, now(), job_id))
            items = [connection.execute("SELECT * FROM memory_items WHERE id=?", (memory_id,)).fetchone() for memory_id in created_ids]
        return {"created": len(items), "items": [memory_dict(row) for row in items], "processed": len(rows), "waiting": 0}
    except (httpx.HTTPError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        with db() as connection:
            connection.execute("UPDATE memory_jobs SET status='failed',last_error=?,updated_at=? WHERE id=?", (str(exc)[:500], now(), job_id))
        raise HTTPException(status_code=502, detail="最近聊天记忆整理暂时失败，可以稍后重试") from exc


@app.post("/api/chat/stream")
async def chat_stream(body: ChatRequest, request: Request) -> StreamingResponse:
    api_key = model_key()
    if not api_key:
        raise HTTPException(status_code=503, detail="服务端尚未配置 DeepSeek API Key")
    user, _, selected, payload, run_id, cached_answer = prepare_chat(body)

    async def generate():
        completed = False
        try:
            yield sse("meta", {"requestId": run_id, "user": user, "memoryIds": [row["id"] for row, _ in selected]})
            if cached_answer:
                with db() as connection:
                    run = connection.execute("SELECT assistant_message_id,scene FROM chat_runs WHERE id=?", (run_id,)).fetchone()
                    assistant = message_dict(connection.execute("SELECT * FROM messages WHERE id=?", (run["assistant_message_id"],)).fetchone())
                yield sse("delta", {"text": cached_answer})
                yield sse("done", {"assistant": assistant, "scene": run["scene"]})
                return
            answer = ""
            async with httpx.AsyncClient(timeout=httpx.Timeout(90, connect=15)) as client:
                async with client.stream(
                    "POST",
                    model_url(),
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=payload,
                ) as response:
                    if response.is_error:
                        await response.aread()
                        raise RuntimeError(f"model_http_{response.status_code}")
                    async for line in response.aiter_lines():
                        if await request.is_disconnected():
                            return
                        if not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if raw == "[DONE]":
                            break
                        try:
                            chunk = json.loads(raw)["choices"][0]["delta"].get("content", "")
                        except (KeyError, IndexError, TypeError, json.JSONDecodeError):
                            continue
                        if chunk:
                            answer += chunk
                            yield sse("delta", {"text": chunk})
            if not answer.strip():
                raise RuntimeError("empty_model_response")
            complete_answer = await complete_thought(answer, payload['messages'])
            if await request.is_disconnected():
                return
            if complete_answer.startswith(answer):
                extra = complete_answer[len(answer):]
                if extra:
                    yield sse('delta', {'text':extra})
            answer = complete_answer
            assistant = finish_chat(run_id, answer, selected)
            completed = True
            yield sse("done", {"assistant": assistant, "scene": detect_scene(user["text"]).name})
        except Exception:
            with db() as connection:
                connection.execute("UPDATE chat_runs SET status='failed',error=?,updated_at=? WHERE id=?", ("模型服务暂时不可用", now(), run_id))
            yield sse("error", {"message": "回复中断了，可以原样重试，不会重复保存消息。"})
        finally:
            if not completed and not cached_answer:
                with db() as connection:
                    connection.execute("UPDATE chat_runs SET status=CASE WHEN status='failed' THEN status ELSE 'interrupted' END,updated_at=? WHERE id=?", (now(), run_id))

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post('/api/chat')
async def chat(body: ChatRequest) -> dict:
    if not model_key(): raise HTTPException(503, '服务端尚未配置模型接口')
    user, _, selected, payload, run_id, cached = prepare_chat(body)
    if cached:
        with db() as c:
            row=c.execute('SELECT m.* FROM messages m JOIN chat_runs r ON r.assistant_message_id=m.id WHERE r.id=?',(run_id,)).fetchone()
            return {'user':user,'assistant':message_dict(row),'memoryIds':[],'scene':detect_scene(body.text).name}
    payload['stream']=False
    async with httpx.AsyncClient(timeout=60) as client:
        response=await client.post(model_url(),headers={'Authorization':f'Bearer {model_key()}'},json=payload)
    if response.is_error: raise HTTPException(502, '模型服务暂时不可用')
    answer=await complete_thought(response.json()['choices'][0]['message']['content'].strip(),payload['messages'])
    assistant=finish_chat(run_id,answer,selected)
    return {'user':user,'assistant':assistant,'memoryIds':[r['id'] for r,_ in selected],'scene':detect_scene(body.text).name}


@app.post('/api/messages/{message_id}/thought')
async def message_thought(message_id: str) -> dict:
    with db() as connection:
        row = connection.execute('SELECT rowid AS sequence,* FROM messages WHERE id=?', (message_id,)).fetchone()
        if not row or row['speaker'] != 'assistant' or row['kind'] == 'call_event':
            raise HTTPException(404, '这不是一条可查看思绪的回复')
        dialogue, thought = split_thought(row['text'])
        if thought:
            return {'thought':thought, 'generated':False}
        if row['created_at'] < identity_state(connection)['context_since']:
            return {'thought':'这条旧对话没有保存思绪，不由当前人格补写。','generated':False}
        profiles = profile_prompt(connection, now)
        recent = list(connection.execute(
            'SELECT speaker,text FROM messages WHERE created_at>=(SELECT context_since FROM identity_state WHERE id=1) AND (created_at<? OR (created_at=? AND rowid<?)) ORDER BY created_at DESC,rowid DESC LIMIT 24',
            (row['created_at'], row['created_at'], row['sequence'])))[::-1]
    # Use only context preceding this reply; later conversations cannot leak into its mood.
    context = [{'role':'system','content':build_system_prompt(detect_scene(dialogue), profiles)+THOUGHT_PROMPT},
               *[{'role':item['speaker'], 'content':split_thought(item['text'])[0]} for item in recent]]
    try:
        thought = await generate_thought(context, dialogue)
    except Exception as exc:
        raise HTTPException(502, '思绪暂时没生成出来，点重试即可，不用保存消息。') from exc
    # Viewing is not a save operation and does not rewrite old conversations.
    return {'thought':thought, 'generated':True}
