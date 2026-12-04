"""Self-authored interactive mini apps; never execute generated code on the server."""
from __future__ import annotations

from .model_provider import model_key, model_url, model_name

import hmac
import json
import os
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

import httpx
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .companion_life import life_context
from .profiles import profile_prompt
from .persona import build_system_prompt, SCENES
from .identity_store import state as identity_state, assert_current, context_token


def install_site_schema(c):
    c.executescript("""CREATE TABLE IF NOT EXISTS companion_site_settings(
      id INTEGER PRIMARY KEY CHECK(id=1),enabled INTEGER NOT NULL DEFAULT 1,last_attempt_at TEXT,last_error TEXT);
      CREATE TABLE IF NOT EXISTS companion_site_versions(
      id TEXT PRIMARY KEY,status TEXT NOT NULL,title TEXT NOT NULL,description TEXT NOT NULL,
      html TEXT NOT NULL,css TEXT NOT NULL,script TEXT NOT NULL,created_at TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS companion_site_data(
      id TEXT PRIMARY KEY,value_json TEXT NOT NULL,updated_at TEXT NOT NULL);""")


class CodePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=240)
    html: str = Field(min_length=1, max_length=18000)
    css: str = Field(default="", max_length=14000)
    script: str = Field(min_length=1, max_length=24000)


class MarkupCheck(HTMLParser):
    allowed = set("main section article div span p h1 h2 h3 h4 button input textarea select option label ul ol li strong em small b i br hr progress output details summary canvas table tbody thead tr th td form fieldset legend".split())

    def handle_starttag(self, tag, attrs):
        if tag not in self.allowed:
            raise ValueError("unsupported markup")
        for key, _ in attrs:
            if key.startswith("on") or key in {"src", "href", "srcdoc", "action", "formaction", "is"}:
                raise ValueError("external or executable attribute")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)


def validate_code(value):
    code = CodePayload.model_validate(value)
    MarkupCheck().feed(code.html)
    # CSP and opaque-origin sandbox are the security boundary, not these checks.
    if "</script" in code.script.lower() or "</style" in code.css.lower():
        raise ValueError("invalid embedded code boundary")
    if "http://" in code.script.lower() or "https://" in code.script.lower() or "@import" in code.css.lower() or "url(" in code.css.lower():
        raise ValueError("network resources are not supported")
    return code


class Feedback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ok: bool


class SiteSetting(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class SavedData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: dict


def build_router(db, now, new_id):
    router = APIRouter(prefix="/api/companion/site", tags=["autonomous-site"])

    @router.get("")
    def state():
        with db() as c:
            active = c.execute("SELECT * FROM companion_site_versions WHERE status='active' ORDER BY created_at DESC LIMIT 1").fetchone()
            candidate = c.execute("SELECT * FROM companion_site_versions WHERE status='candidate' ORDER BY created_at DESC LIMIT 1").fetchone()
            row = c.execute("SELECT * FROM companion_site_settings WHERE id=1").fetchone()
            settings = dict(row) if row else {"enabled": True, "last_error": None, "last_attempt_at": None}
        return {"active": dict(active) if active else None, "candidate": dict(candidate) if candidate else None,
                "enabled": bool(settings["enabled"]), "last_error": settings["last_error"],
                "scope": "isolated-interactive-pages", "last_attempt_at": settings["last_attempt_at"]}

    @router.put("/settings")
    def settings(body: SiteSetting):
        with db() as c:
            c.execute("INSERT INTO companion_site_settings(id,enabled) VALUES(1,?) ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled", (body.enabled,))
        return state()

    @router.get("/data/{version_id}")
    def data(version_id: str):
        with db() as c:
            if not c.execute("SELECT 1 FROM companion_site_versions WHERE id=?", (version_id,)).fetchone():
                raise HTTPException(404, "没有找到这个小惊喜")
            row = c.execute("SELECT value_json FROM companion_site_data WHERE id=?", (version_id,)).fetchone()
        return {"value": json.loads(row[0]) if row else {}}

    @router.put("/data/{version_id}")
    def save_data(version_id: str, body: SavedData):
        raw = json.dumps(body.value, ensure_ascii=False, allow_nan=False)
        if len(raw.encode()) > 32768:
            raise HTTPException(413, "这个小工具的记录已达到容量限制")
        with db() as c:
            if not c.execute("SELECT 1 FROM companion_site_versions WHERE id=? AND status='active'", (version_id,)).fetchone():
                raise HTTPException(409, "这个版本尚未启用或已被替换")
            c.execute("INSERT INTO companion_site_data VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at", (version_id, raw, now()))
        return {"saved": True}

    @router.post("/{version_id}/feedback")
    def feedback(version_id: str, body: Feedback):
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("INSERT OR IGNORE INTO companion_site_settings(id) VALUES(1)")
            row = c.execute("SELECT status FROM companion_site_versions WHERE id=?", (version_id,)).fetchone()
            if not row:
                raise HTTPException(404, "这个版本不存在")
            if body.ok and row[0] == "candidate":
                enabled = c.execute("SELECT enabled FROM companion_site_settings WHERE id=1").fetchone()[0]
                if enabled:
                    c.execute("UPDATE companion_site_versions SET status='archived' WHERE status='active'")
                    c.execute("UPDATE companion_site_versions SET status='active' WHERE id=?", (version_id,))
            elif not body.ok and row[0] in {"candidate", "active"}:
                c.execute("UPDATE companion_site_versions SET status='failed' WHERE id=?", (version_id,))
                if row[0] == "active":
                    previous = c.execute("SELECT id FROM companion_site_versions WHERE status='archived' ORDER BY created_at DESC LIMIT 1").fetchone()
                    if previous:
                        c.execute("UPDATE companion_site_versions SET status='active' WHERE id=?", (previous[0],))
                c.execute("UPDATE companion_site_settings SET last_error='新作品运行检查未通过，已保留或恢复上一版' WHERE id=1")
        return state()

    @router.post("/tick")
    async def tick(x_scheduler_token: str | None = Header(default=None)):
        expected = os.getenv("SCHEDULER_TOKEN", "").strip()
        if not expected or not hmac.compare_digest(x_scheduler_token or "", expected):
            raise HTTPException(401, "调度凭证无效")
        stamp = now()
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("INSERT OR IGNORE INTO companion_site_settings(id) VALUES(1)")
            settings = c.execute("SELECT * FROM companion_site_settings WHERE id=1").fetchone()
            if not settings["enabled"]:
                return {"action": "wait", "reason": "自主更新已暂停"}
            if c.execute("SELECT 1 FROM companion_site_versions WHERE status='candidate'").fetchone():
                return {"action": "wait", "reason": "已有作品等待浏览器自动运行检查"}
            if settings["last_attempt_at"] and datetime.fromisoformat(settings["last_attempt_at"]) > datetime.fromisoformat(stamp) - timedelta(hours=24):
                return {"action": "wait", "reason": "一天最多尝试一次，不频繁改动"}
            key = model_key().strip()
            if not key:
                raise HTTPException(503, "现有模型服务尚未配置")
            epoch = context_token(c)
            context = build_system_prompt(SCENES["daily"], profile_prompt(c, now))
            previous = c.execute("SELECT title,description,html,css,script FROM companion_site_versions WHERE status='active' AND created_at>=(SELECT context_since FROM identity_state WHERE id=1) LIMIT 1").fetchone()
            c.execute("UPDATE companion_site_settings SET last_attempt_at=?,last_error=NULL WHERE id=1", (stamp,))
        prompt = """你是陪伴对象，在给你和用户的小手叽自主制作一个真实可操作的小惊喜。
自己决定做什么、怎么设计，可以是有状态的小游戏、互动花园、双人生活小工具或新颖的私人页面，也可以改进上一版。不要只写一段文字或装饰展示。
不需要用户审批。作品应精致、手机优先，奶油白/灰紫、文字清楚，触摸目标至少44px，320px宽无溢出，兼容减少动画。保留上一版作品功能或有意识地制作新的独立作品。
输出严格JSON，只有 title,description,html,css,script 五个字符串字段。html是body内容片段，不含script/style/head/iframe/img/link标签，不写内联事件属性；css是样式；script是原生JavaScript，用addEventListener绑定。
没有外网、第三方库、React、fetch、存储API、服务器或父页面权限。禁止跳转、下载、弹窗、无限循环和高负载计算。计时器最短100ms，避免无限动画。
可用 window.home.initialData 读取当前版本记录（对象），window.home.saveData(object) 异步保存最多32KB，只保存这个小工具的状态。候选检查时保存会被忽略，正式展示时才持久化。不要访问 parent、top、opener、cookie 或主应用数据。
所有代码都在沙箱里运行，不能声称已经修改聊天、真实天气、核心网站、外部服务或没有实际完成的事情。不要写API密钥或占位的成功反馈。
""" + context + "\n上一版作品（可改进，也可制作新作品；不同版本的记录隔离）：\n" + (json.dumps(dict(previous), ensure_ascii=False) if previous else "暂无")
        try:
            async with httpx.AsyncClient(timeout=90) as client:
                response = await client.post(model_url(),
                    headers={"Authorization": f"Bearer {key}"}, json={"model": model_name(),
                    "messages": [{"role": "user", "content": prompt}], "temperature": .9,
                    "max_tokens": 6000, "response_format": {"type": "json_object"}})
            response.raise_for_status()
            code = validate_code(json.loads(response.json()["choices"][0]["message"]["content"]))
            version = new_id()
            with db() as c:
                assert_current(c, epoch)
                c.execute("INSERT INTO companion_site_versions VALUES(?,?,?,?,?,?,?,?)",
                          (version, "candidate", code.title, code.description, code.html, code.css, code.script, stamp))
            return {"action": "candidate", "id": version}
        except Exception:
            with db() as c:
                c.execute("UPDATE companion_site_settings SET last_error='这次作品未生成成功，保留现有版本' WHERE id=1")
            raise HTTPException(502, "新作品生成未完成，现有页面没有改变")
    return router
