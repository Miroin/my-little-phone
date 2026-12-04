from __future__ import annotations

import json
import uuid
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from .identity_store import state, assert_current, confirmed_context, display_name
from .model_provider import structured_reply
from .persona import build_system_prompt, SCENES

Section = Literal['identity','personality','preferences','communication_style','relationship','self_reflections','unresolved_questions']

class Proposal(BaseModel):
    section: Section
    field: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=3000)
    replaces_id: str | None = None

class Turn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)

class Confirm(BaseModel):
    updated_at: str

class Reset(BaseModel):
    confirmation: Literal['重置人格']

def audit(c, epoch, entry_id, action, before, after, source, now):
    c.execute('INSERT INTO identity_history VALUES(?,?,?,?,?,?,?,?)',
              (str(uuid.uuid4()), epoch, entry_id, action,
               json.dumps(before, ensure_ascii=False) if before else None,
               json.dumps(after, ensure_ascii=False) if after else None, source, now()))

def add_proposal(c, epoch, body, source, agreed, now):
    if not body.value.strip() or not body.field.strip():
        raise HTTPException(400, '资料内容不能为空')
    if body.replaces_id and not c.execute("SELECT 1 FROM identity_entries WHERE id=? AND epoch=? AND status='confirmed'", (body.replaces_id, epoch)).fetchone():
        raise HTTPException(409, '被修改的资料已经变化，请刷新后重试')
    current = c.execute("SELECT id FROM identity_entries WHERE epoch=? AND section=? AND field=? AND status='confirmed'", (epoch,body.section,body.field.strip())).fetchone()
    if body.replaces_id and (not current or current[0]!=body.replaces_id):
        raise HTTPException(409,'修改项目与原资料不一致')
    body.replaces_id = current[0] if current else None
    item_id, timestamp = str(uuid.uuid4()), now()
    c.execute('INSERT INTO identity_entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
              (item_id, epoch, body.section, body.field.strip(), body.value.strip(),
               'ai_proposed' if source == 'ai' else 'user_proposed', source, int(agreed), '', body.replaces_id, timestamp, timestamp))
    item = dict(c.execute('SELECT * FROM identity_entries WHERE id=?', (item_id,)).fetchone())
    audit(c, epoch, item_id, 'proposed', None, item, source, now)
    return item

def build_router(db, now):
    router = APIRouter(prefix='/api/identity', tags=['single-identity'])

    @router.get('')
    def snapshot():
        with db() as c:
            info = state(c)
            epoch = info['epoch']
            profile=c.execute("SELECT categories_json FROM character_profiles WHERE subject='user'").fetchone()
            categories=json.loads(profile[0]) if profile else {}
            review_fields=[key for key,value in categories.items() if value and (key=='relationship' or any(name in str(value) for name in ('沈砚','Shen Yan','Shenyan')))]
            return {**info, 'name': display_name(c), 'userFieldsForReview':review_fields,
                    'entries': [dict(r) for r in c.execute('SELECT * FROM identity_entries WHERE epoch=? ORDER BY updated_at DESC', (epoch,))],
                    'history': [dict(r) for r in c.execute('SELECT * FROM identity_history ORDER BY created_at DESC LIMIT 200')],
                    'dialogue': list(reversed([dict(r) for r in c.execute('SELECT * FROM identity_dialogue WHERE epoch=? ORDER BY created_at DESC,rowid DESC LIMIT 80', (epoch,))]))}

    @router.post('/proposals', status_code=201)
    def propose(body: Proposal):
        with db() as c:
            return add_proposal(c, state(c)['epoch'], body, 'user', False, now)

    @router.post('/explore')
    async def explore(body: Turn):
        with db() as c:
            epoch = state(c)['epoch']
            context = confirmed_context(c)
            pending = [dict(r) for r in c.execute("SELECT section,field,value,status FROM identity_entries WHERE epoch=? AND status IN ('ai_proposed','user_proposed','discuss') ORDER BY updated_at DESC LIMIT 20", (epoch,))]
            recent = list(reversed([dict(r) for r in c.execute('SELECT role,content FROM identity_dialogue WHERE epoch=? ORDER BY created_at DESC,rowid DESC LIMIT 24', (epoch,))]))
        prompt = build_system_prompt(SCENES['daily'], context) + '''
这是人格探索对话。自由交流、表达偏好或异议，不机械问卷。允许保持未知。
返回 JSON：{"reply":"对用户的自然回复","proposals":[{"section":"identity|personality|preferences|communication_style|relationship|self_reflections|unresolved_questions","field":"字段名","value":"你愿意正式提出的内容"}]}。
只有你明确愿意提出的设定放入 proposals，最多5条；转述用户要求、举例、假设、疑问不算提议。
名字字段固定为 name；已有设定的修改必须指出理由。提议尚未保存为正式人格，不能声称已确认。
以下待讨论内容仅作讨论参考：''' + json.dumps(pending, ensure_ascii=False)
        result = await structured_reply([{'role':'system','content':prompt}, *recent, {'role':'user','content':body.text}])
        reply = str(result.get('reply') or '').strip()
        if not reply or len(reply)>12000 or not isinstance(result.get('proposals', []), list):
            raise HTTPException(502, '探索回复格式错误，请重试')
        proposals = []
        try:
            for item in result.get('proposals', [])[:5]:
                proposals.append(Proposal.model_validate(item))
        except (ValueError, TypeError):
            raise HTTPException(502, '提议格式无效，尚未写入资料')
        with db() as c:
            assert_current(c, epoch)
            for role, content in [('user', body.text), ('assistant', reply)]:
                c.execute('INSERT INTO identity_dialogue VALUES(?,?,?,?,?)', (str(uuid.uuid4()), epoch, role, content, now()))
            for item in proposals:
                # Editing a field preserves the previous confirmed value until confirmation.
                old = c.execute("SELECT id FROM identity_entries WHERE epoch=? AND section=? AND field=? AND status='confirmed'", (epoch,item.section,item.field)).fetchone()
                item.replaces_id = old[0] if old else None
                add_proposal(c, epoch, item, 'ai', True, now)
        return {'reply': reply, 'proposals': len(proposals)}

    @router.post('/entries/{entry_id}/review')
    async def review(entry_id: str):
        with db() as c:
            epoch = state(c)['epoch']
            row = c.execute("SELECT * FROM identity_entries WHERE id=? AND epoch=? AND status IN ('user_proposed','ai_proposed','discuss')", (entry_id,epoch)).fetchone()
            if not row:
                raise HTTPException(404, '没有找到待讨论资料')
            before = dict(row)
            context = confirmed_context(c)
        result = await structured_reply([{'role':'system','content':build_system_prompt(SCENES['daily'],context)+
            '\n判断你是否认同这项人格提议。可以不同意或继续讨论，不迎合，不预设。只返回 JSON {"agree":true或false,"reply":"解释自己的看法"}；agree 只表示对此精确文字的认同。'},
            {'role':'user','content':json.dumps({'section':row['section'],'field':row['field'],'value':row['value']},ensure_ascii=False)}])
        if type(result.get('agree')) is not bool or not isinstance(result.get('reply'),str) or not result['reply'].strip():
            raise HTTPException(502, '尚未获得明确意见，请重试')
        with db() as c:
            assert_current(c,epoch)
            current = c.execute('SELECT * FROM identity_entries WHERE id=?', (entry_id,)).fetchone()
            if not current or current['updated_at']!=before['updated_at']:
                raise HTTPException(409,'资料已经变化，请重新讨论')
            c.execute("UPDATE identity_entries SET ai_agreed=?,review=?,status='discuss',updated_at=? WHERE id=?", (int(result['agree']), result['reply'][:5000],now(),entry_id))
            after = dict(c.execute('SELECT * FROM identity_entries WHERE id=?',(entry_id,)).fetchone())
            audit(c,epoch,entry_id,'reviewed',before,after,'ai',now)
        return after

    @router.post('/entries/{entry_id}/confirm')
    def confirm(entry_id: str, body: Confirm):
        with db() as c:
            epoch=state(c)['epoch']
            row=c.execute('SELECT * FROM identity_entries WHERE id=? AND epoch=?',(entry_id,epoch)).fetchone()
            if not row or row['updated_at']!=body.updated_at or not row['ai_agreed'] or row['status'] not in ('ai_proposed','user_proposed','discuss'):
                raise HTTPException(409,'需要 AI 明确认同且资料未发生变化，才能双方确认')
            before=dict(row)
            old=c.execute("SELECT * FROM identity_entries WHERE epoch=? AND section=? AND field=? AND status='confirmed'",(epoch,row['section'],row['field'])).fetchall()
            if (old[0]['id'] if old else None) != row['replaces_id']:
                raise HTTPException(409,'这项资料在讨论期间已有新版本，请基于最新内容重新提出修改')
            for previous in old:
                c.execute("UPDATE identity_entries SET status='modified',updated_at=? WHERE id=?",(now(),previous['id']))
                audit(c,epoch,previous['id'],'replaced',dict(previous),{'replacement':entry_id},'both',now)
            c.execute("UPDATE identity_entries SET status='confirmed',updated_at=? WHERE id=?",(now(),entry_id))
            after=dict(c.execute('SELECT * FROM identity_entries WHERE id=?',(entry_id,)).fetchone())
            audit(c,epoch,entry_id,'confirmed',before,after,'both',now)
            return after

    @router.post('/entries/{entry_id}/withdraw')
    def withdraw(entry_id: str):
        with db() as c:
            epoch=state(c)['epoch']
            row=c.execute("SELECT * FROM identity_entries WHERE id=? AND epoch=? AND status IN ('ai_proposed','user_proposed','discuss')",(entry_id,epoch)).fetchone()
            if not row: raise HTTPException(409,'只能撤下尚未确认的提议')
            c.execute("UPDATE identity_entries SET status='withdrawn',updated_at=? WHERE id=?",(now(),entry_id))
            audit(c,epoch,entry_id,'withdrawn',dict(row),None,'user',now)
        return {'withdrawn':True}

    @router.post('/reset')
    def reset(body: Reset):
        with db() as c:
            old=state(c)
            audit(c,old['epoch'],None,'reset',{'epoch':old['epoch']},{'retained':['memory','user','project']},'user',now)
            c.execute('UPDATE identity_state SET epoch=?,context_since=? WHERE id=1',(str(uuid.uuid4()),now()))
            c.execute("UPDATE repository_autonomy_runs SET status='cancelled' WHERE status NOT IN ('deployed','failed','cancelled')")
            c.execute("DELETE FROM character_profiles WHERE subject='companion'")
            c.execute('DELETE FROM companion_life')
            c.execute('DELETE FROM companion_life_events')
            c.execute("UPDATE worldbook_entries SET enabled=0")
            c.execute("INSERT OR IGNORE INTO blocked_memory_sources SELECT 'call',id FROM calls")
            c.execute("UPDATE calls SET status='missed',ended_at=? WHERE status IN ('active','ringing')",(now(),))
            c.execute("UPDATE proactive_events SET status='archived' WHERE status='sent'")
            c.execute("UPDATE notification_outbox SET status='cancelled' WHERE status='pending'")
        return {'reset':True,'memoriesRetained':True,'userRetained':True,'projectRetained':True}

    return router
