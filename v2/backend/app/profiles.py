from __future__ import annotations

import json
import base64
import binascii
import sqlite3
from typing import Callable, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from .identity_store import confirmed_context, display_name, state

ProfileSubject = Literal["companion", "shenyan", "user"]
PROFILE_CATEGORIES = ("identity", "appearance", "personality", "relationship", "habits", "life")


class ProfileUpdate(BaseModel):
    display_name: str = Field(min_length=1, max_length=40)
    categories: dict[str, str]


class AvatarUpdate(BaseModel):
    image: str = Field(max_length=350000)


def install_profile_schema(connection: sqlite3.Connection, now: Callable[[], str], seed: bool = True) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS character_profiles(
        subject TEXT PRIMARY KEY,display_name TEXT NOT NULL,categories_json TEXT NOT NULL,updated_at TEXT NOT NULL)"""
    )
    if seed:
        empty = json.dumps({key: "" for key in PROFILE_CATEGORIES}, ensure_ascii=False)
        connection.execute("INSERT OR IGNORE INTO character_profiles VALUES('companion','',?,?)", (empty, now()))
        connection.execute("INSERT OR IGNORE INTO character_profiles VALUES('user','',?,?)", (empty, now()))


def profile_dict(row: sqlite3.Row) -> dict:
    categories = json.loads(row["categories_json"])
    avatar = categories.pop("_avatar", "")
    return {"subject": row["subject"], "displayName": row["display_name"], "categories": categories, "avatarUrl": avatar, "updatedAt": row["updated_at"]}


def profile_prompt(connection: sqlite3.Connection, now: Callable[[], str]) -> list[str]:
    install_profile_schema(connection, now)
    output: list[str] = []
    labels = {"identity": "身份基础", "appearance": "外貌形象", "personality": "性格内核", "relationship": "关系相处", "habits": "习惯偏好", "life": "生活背景"}
    output.extend(confirmed_context(connection))
    for row in connection.execute("SELECT * FROM character_profiles WHERE subject='user'"):
        categories = json.loads(row['categories_json'])
        if row['display_name']:
            output.append('[用户名字] ' + row['display_name'])
        for key in PROFILE_CATEGORIES:
            # Preserve user data in storage, but do not silently import old relationship claims.
            if key == 'relationship':
                continue
            if categories.get(key) and not any(name in str(categories[key]) for name in ('沈砚','Shen Yan','Shenyan')):
                output.append(f"[用户资料/{labels[key]}] {categories[key]}")
    return output


def build_router(db_factory: Callable[[], sqlite3.Connection], now: Callable[[], str]) -> APIRouter:
    router = APIRouter(prefix="/api/profiles", tags=["profiles"])

    @router.get("")
    def list_profiles() -> list[dict]:
        with db_factory() as connection:
            install_profile_schema(connection, now)
            items = [profile_dict(row) for row in connection.execute("SELECT * FROM character_profiles ORDER BY subject")]
            for item in items:
                if item['subject'] == 'companion':
                    item['displayName'] = display_name(connection)
                    item['identityEpoch'] = state(connection)['epoch']
            return items

    @router.put("/{subject}")
    def update_profile(subject: ProfileSubject, body: ProfileUpdate) -> dict:
        unknown = set(body.categories) - set(PROFILE_CATEGORIES)
        if unknown:
            raise HTTPException(status_code=400, detail=f"未知档案分类：{', '.join(sorted(unknown))}")
        if subject != "user":
            raise HTTPException(409, "请到人格管理提出修改，双方确认后生效")
        categories = {key: str(body.categories.get(key) or "").strip()[:3000] for key in PROFILE_CATEGORIES}
        with db_factory() as connection:
            install_profile_schema(connection, now)
            previous = connection.execute("SELECT categories_json FROM character_profiles WHERE subject=?", (subject,)).fetchone()
            if previous:
                categories["_avatar"] = json.loads(previous[0]).get("_avatar", "")
            connection.execute(
                "UPDATE character_profiles SET display_name=?,categories_json=?,updated_at=? WHERE subject=?",
                (body.display_name.strip(), json.dumps(categories, ensure_ascii=False), now(), subject),
            )
            row = connection.execute("SELECT * FROM character_profiles WHERE subject=?", (subject,)).fetchone()
        return profile_dict(row)

    @router.put("/{subject}/avatar")
    def update_avatar(subject: ProfileSubject, body: AvatarUpdate) -> dict:
        subject = "companion" if subject == "shenyan" else subject
        # Store alongside the existing profile JSON so full/cloud backups keep it.
        if body.image:
            prefix = "data:image/jpeg;base64,"
            try:
                if not body.image.startswith(prefix):
                    raise ValueError()
                decoded = base64.b64decode(body.image[len(prefix):], validate=True)
                if not decoded.startswith(b"\xff\xd8\xff") or not decoded.endswith(b"\xff\xd9"):
                    raise ValueError()
            except (ValueError, binascii.Error):
                raise HTTPException(status_code=400, detail="头像格式无效，请重新选择图片")
        with db_factory() as connection:
            install_profile_schema(connection, now)
            row = connection.execute("SELECT * FROM character_profiles WHERE subject=?", (subject,)).fetchone()
            categories = json.loads(row["categories_json"])
            categories["_avatar"] = body.image
            connection.execute("UPDATE character_profiles SET categories_json=?,updated_at=? WHERE subject=?", (json.dumps(categories, ensure_ascii=False), now(), subject))
            return profile_dict(connection.execute("SELECT * FROM character_profiles WHERE subject=?", (subject,)).fetchone())

    return router
