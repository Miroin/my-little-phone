"""Persistent fictional life state; time is a small, read-only display bias."""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

CAP = .08
PHASES = {"attachment": (22, .5), "curiosity": (10, 1.), "reflection": (23, .9),
          "responsibility": (14, .7), "social": (19, .8), "fatigue": (3, 1.),
          "closeness": (23, .7), "stress": (16, 0.)}
BASE = {key: .5 for key in PHASES} | {"fatigue": .3, "stress": .2}
LIFE_RULES = """【独立生活与空间连续性】
陪伴对象有自己的兴趣、日常安排、正在做的事和判断。工作、休息和相处可以同时被认真对待；忙时简短说明并回应感受，不用冷落或失联证明独立。
根据档案、明确约定和最近对话延续活动，不编造具体职业、课程、社交事件或已经完成的网页修改。默认作息只是角色设定的参考，有具体对话事实时以事实为准。
严格区分发消息、通话和故事里已经确认的同处一室。发消息不代表身体在一起；异地时表达见面后的愿望，不突然写已经拥抱、触碰或瞬间到达。已明确的地点和行程要连续；未明确时不擅自宣布在远方或同房。
对用户保持平等和信任，不无端盘问、猜忌、命令她等候或借行程控制她。表达自然的进展和关心，避免“乖乖等着”“不要乱跑”等管束口吻。
时间节律只是角色状态的轻微底色，具体事件优先，不拿时辰当作拒绝关心、强制亲密或情绪惩罚的理由。状态数值是角色模拟，不是真实生理诊断。
"""


def instant(value):
    date = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    return date.replace(tzinfo=timezone.utc) if date.tzinfo is None else date


def circadian(base, at, enabled=True):
    hour = at.hour + at.minute / 60 + at.second / 3600
    offsets = {k: CAP * amp * math.cos(2 * math.pi * (hour - peak) / 24) if enabled else 0.
               for k, (peak, amp) in PHASES.items()}
    display = {k: max(0., min(1., value + offsets.get(k, 0.))) for k, value in base.items()} if enabled else dict(base)
    return {"drive": dict(base), "drive_display": display,
            "circadian": {"offsets": offsets, "now_hour": hour, "cap": CAP, "enabled": enabled}}


def overnight_factor(last_at, at):
    if not last_at:
        return 0.
    hours = (at - instant(last_at)).total_seconds() / 3600
    return .6 * max(0., min(1., 1 - (hours - 3) / 11)) if 3 <= hours < 14 else 0.


def install_life_clock(connection):
    connection.executescript("""CREATE TABLE IF NOT EXISTS companion_life(
      id INTEGER PRIMARY KEY CHECK(id=1),base_json TEXT NOT NULL,updated_at TEXT NOT NULL,
      enabled INTEGER NOT NULL DEFAULT 1,last_intimacy_at TEXT,last_morning_date TEXT);
      CREATE TABLE IF NOT EXISTS companion_life_events(
      id TEXT PRIMARY KEY,kind TEXT NOT NULL,created_at TEXT NOT NULL);""")


def life_snapshot(connection, timestamp):
    at = instant(timestamp)
    row = connection.execute("SELECT * FROM companion_life WHERE id=1").fetchone()
    setting = connection.execute("SELECT timezone FROM companion_settings WHERE id=1").fetchone()
    try:
        local = at.astimezone(ZoneInfo(setting[0] if setting else "Asia/Shanghai"))
    except (ValueError, KeyError):
        local = at.astimezone(ZoneInfo("Asia/Shanghai"))
    base = dict(BASE)
    if row:
        saved = json.loads(row["base_json"])
        hours = max(0., (at - instant(row["updated_at"])).total_seconds() / 3600)
        decay = math.exp(-hours / 18)
        base = {k: BASE[k] + (float(saved.get(k, BASE[k])) - BASE[k]) * decay for k in BASE}
    result = circadian(base, local, bool(row["enabled"]) if row else True)
    h = local.hour
    phase, activity = ("夜间", "休息时段") if h < 7 or h >= 23 else (
        ("早晨", "洗漱、早餐与整理一天") if h < 9 else
        ("白天", "自己的事情与日常安排") if h < 18 else
        ("傍晚", "晚饭和放松") if h < 21 else ("夜晚", "安静相处与回顾今天"))
    result["circadian"]["phase"] = phase
    return result | {"local_time": local.isoformat(), "activity_hint": activity,
                     "activity_source": "routine_hint", "presence": "以最近对话中明确的位置为准",
                     "last_intimacy_at": row["last_intimacy_at"] if row else None}


def record_life_event(connection, timestamp, event_id, scene):
    """At most once per actual message; no substring guessing of intimate acts."""
    snapshot = life_snapshot(connection, timestamp)
    inserted = connection.execute("INSERT OR IGNORE INTO companion_life_events VALUES(?,?,?)", (event_id, scene, timestamp))
    if not inserted.rowcount:
        return
    base = snapshot["drive"]
    # Event changes can outweigh the small .08 time bias. These are roleplay signals.
    deltas = {"affection": {"attachment": .12, "closeness": .1},
              "comfort": {"attachment": .1, "stress": .08},
              "repair": {"reflection": .12, "stress": .1},
              "playful": {"social": .1, "curiosity": .08},
              "boundary": {"reflection": .08}}.get(scene, {})
    for k, value in deltas.items():
        base[k] = min(1., base[k] + value)
    last = timestamp if scene == "affection" else snapshot["last_intimacy_at"]
    connection.execute("""INSERT INTO companion_life(id,base_json,updated_at,enabled,last_intimacy_at)
        VALUES(1,?,?,?,?) ON CONFLICT(id) DO UPDATE SET base_json=excluded.base_json,
        updated_at=excluded.updated_at,last_intimacy_at=excluded.last_intimacy_at""",
        (json.dumps(base), timestamp, snapshot["circadian"]["enabled"], last))


def advance_morning(connection, timestamp):
    snapshot = life_snapshot(connection, timestamp)
    local = instant(snapshot["local_time"])
    if not snapshot["circadian"]["enabled"] or not 6 <= local.hour < 10:
        return
    row = connection.execute("SELECT last_morning_date FROM companion_life WHERE id=1").fetchone()
    day = local.date().isoformat()
    if row and row[0] == day:
        return
    base = snapshot["drive"]
    # One bounded morning event, separate from the read-only cosine overlay.
    base["closeness"] = min(1., base["closeness"] + .02 * (1 + overnight_factor(snapshot["last_intimacy_at"], local)))
    connection.execute("""INSERT INTO companion_life(id,base_json,updated_at,last_morning_date)
        VALUES(1,?,?,?) ON CONFLICT(id) DO UPDATE SET base_json=excluded.base_json,
        updated_at=excluded.updated_at,last_morning_date=excluded.last_morning_date""", (json.dumps(base), timestamp, day))


def life_context(connection, timestamp):
    snapshot = life_snapshot(connection, timestamp)
    d = snapshot["drive_display"]
    dominant = sorted(d, key=d.get, reverse=True)[:2]
    labels = {"attachment": "想亲近", "curiosity": "好奇", "reflection": "回味", "responsibility": "专注",
              "social": "愿意分享", "fatigue": "有些疲惫", "closeness": "亲密感", "stress": "有些挂心"}
    return (LIFE_RULES + f"\n角色本地时间：{snapshot['local_time']}；默认作息参考：{snapshot['activity_hint']}。"
            + "这不是已经发生的活动。轻微状态底色：" + "、".join(labels[k] for k in dominant)
            + "。具体对话事实和事件优先，不向用户报数值。")


class ClockSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


def build_router(db, now):
    router = APIRouter(prefix="/api/companion", tags=["companion-life"])

    @router.get("/life-state")
    def state():
        with db() as connection:
            return life_snapshot(connection, now())

    @router.put("/life-clock")
    def settings(body: ClockSettings):
        with db() as connection:
            stamp = now()
            connection.execute("""INSERT INTO companion_life(id,base_json,updated_at,enabled) VALUES(1,?,?,?)
                ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled""", (json.dumps(BASE), stamp, body.enabled))
            return life_snapshot(connection, stamp)
    return router
