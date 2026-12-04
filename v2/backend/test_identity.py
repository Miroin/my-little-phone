"""Run against an isolated database; never read or change production data."""
import os
import tempfile
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

temporary = Path(__file__).parent / 'data' / 'identity-tests'
temporary.mkdir(parents=True, exist_ok=True)
os.environ['MLP_DATABASE_PATH'] = str(temporary/'test.db')
os.environ['MLP_AUDIO_PATH'] = str(temporary/'audio')
os.environ['MLP_MEDIA_PATH'] = str(temporary/'media')
os.environ['MLP_ACCESS_TOKEN'] = ''
os.environ['SUPABASE_URL'] = ''
os.environ['SUPABASE_SERVICE_ROLE_KEY'] = ''
from fastapi.testclient import TestClient
from app import main, identity_store

class IdentityTests(unittest.TestCase):
    def setUp(self):
        import gc
        gc.collect()
        if main.DB_PATH.exists(): main.DB_PATH.unlink()
        with main.db(): pass
        self.client = TestClient(main.app)

    def test_legacy_migration_preserves_user_and_home(self):
        with main.db() as c:
            c.execute('DROP TRIGGER prevent_forgotten_memory')
            c.execute('DELETE FROM identity_state')
            c.execute("INSERT INTO character_profiles VALUES('shenyan','沈砚',?,?)", (json.dumps({'identity':'26岁','relationship':'恋人'}),'2026-01-01'))
            c.execute("INSERT INTO character_profiles VALUES('user','陈钰',?,?)", (json.dumps({'habits':'不吃辣'}),'2026-01-01'))
            c.execute("INSERT INTO home_game_state VALUES('home',?,?)", (json.dumps({'pets':{'abi':{'mood':90}},'furniture':{'sofa':1}}),'2026-01-01'))
            c.execute("INSERT INTO messages VALUES('old','assistant','text','我是沈砚，你的男朋友','2026-01-01',NULL)")
            c.execute("INSERT INTO memory_items(id,layer,content,created_at,updated_at,source_hash,status) VALUES('old-m','relationship','旧关系','2026-01-01','2026-01-01','old-hash','active')")
            c.execute("INSERT INTO worldbook_entries VALUES('world','旧规则','旧角色规则','[]',1,'hash','2026-01-01','2026-01-01')")
        with main.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM memory_items').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM current_messages').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM messages').fetchone()[0],1)
            self.assertEqual(c.execute("SELECT display_name FROM character_profiles WHERE subject='user'").fetchone()[0],'陈钰')
            self.assertEqual(json.loads(c.execute('SELECT state_json FROM home_game_state').fetchone()[0])['pets']['abi']['mood'],90)
            self.assertEqual(c.execute('SELECT enabled FROM worldbook_entries').fetchone()[0],0)
            self.assertEqual(identity_store.state(c)['deleted_count'],1)
        payload=main.prepare_chat(main.ChatRequest(text='你好'))[3]
        serialized=json.dumps(payload,ensure_ascii=False)
        self.assertNotIn('沈砚',serialized)
        self.assertNotIn('旧关系',serialized)
        self.assertIn('不吃辣',serialized)

    def test_proposal_requires_both_confirmations_and_reset_retains_memory(self):
        item=self.client.post('/api/identity/proposals',json={'section':'identity','field':'name','value':'松雨'}).json()
        self.assertEqual(self.client.post(f"/api/identity/entries/{item['id']}/confirm",json={'updated_at':item['updated_at']}).status_code,409)
        with patch('app.identity.structured_reply',new=AsyncMock(return_value={'agree':True,'reply':'我认同这个名字。'})):
            reviewed=self.client.post(f"/api/identity/entries/{item['id']}/review").json()
        result=self.client.post(f"/api/identity/entries/{item['id']}/confirm",json={'updated_at':reviewed['updated_at']})
        self.assertEqual(result.status_code,200,result.text)
        with main.db() as c: self.assertIn('松雨',''.join(identity_store.confirmed_context(c)))
        memory=main.create_memory(main.MemoryCreate(layer='user',content='喜欢橘子',status='active'))
        self.assertEqual(self.client.post('/api/identity/reset',json={'confirmation':'重置人格'}).status_code,200)
        self.assertEqual(self.client.get('/api/identity').json()['entries'],[])
        with main.db() as c:
            self.assertIsNotNone(c.execute('SELECT id FROM memory_items WHERE id=?',(memory['id'],)).fetchone())

    def test_exploration_does_not_auto_confirm(self):
        with patch('app.identity.structured_reply',new=AsyncMock(return_value={'reply':'我想试试这个名字。','proposals':[{'section':'identity','field':'name','value':'松雨'}]})):
            response=self.client.post('/api/identity/explore',json={'text':'聊聊你自己'})
        self.assertEqual(response.status_code,200,response.text)
        with main.db() as c: self.assertEqual(identity_store.confirmed_context(c),[])
        snapshot=self.client.get('/api/identity').json()
        self.assertEqual(len(snapshot['dialogue']),2)
        self.assertEqual(snapshot['entries'][0]['status'],'ai_proposed')

    def test_forget_atomic_and_backup_cannot_revive(self):
        memory=main.create_memory(main.MemoryCreate(layer='user',content='喜欢橘子',status='active'))
        run=main.prepare_chat(main.ChatRequest(text='这条记忆出现在之前的对话里',request_id='before-forget'))
        backup=self.client.get('/api/backups/export').content
        failed=self.client.post('/api/memories/bulk-delete',json={'ids':[memory['id'],'missing'],'confirm':True})
        self.assertEqual(failed.status_code,409)
        with main.db() as c: self.assertEqual(c.execute('SELECT count(*) FROM memory_items').fetchone()[0],1)
        result=self.client.post('/api/memories/bulk-delete',json={'ids':[memory['id']],'confirm':True})
        self.assertEqual(result.json(),{'deleted':1})
        with main.db() as c:self.assertEqual(c.execute('SELECT count(*) FROM current_messages').fetchone()[0],0)
        from fastapi import HTTPException
        with self.assertRaises(HTTPException): main.finish_chat('before-forget','已经过期的回复',[])
        preview=self.client.post('/api/backups/restore-preview',files={'file':('backup.json',backup,'application/json')})
        restored=self.client.post('/api/backups/restore-confirm',json={'token':preview.json()['token']})
        self.assertEqual(restored.status_code,200,restored.text)
        with main.db() as c: self.assertEqual(c.execute('SELECT count(*) FROM memory_items').fetchone()[0],0)

    def test_reset_rejects_inflight_reply_and_exploration(self):
        main.prepare_chat(main.ChatRequest(text='之前的请求', request_id='before-reset'))
        async def reset_while_waiting(_):
            self.client.post('/api/identity/reset',json={'confirmation':'重置人格'})
            return {'reply':'过期回复','proposals':[]}
        with patch('app.identity.structured_reply',new=reset_while_waiting):
            response=self.client.post('/api/identity/explore',json={'text':'你好'})
        self.assertEqual(response.status_code,409)
        from fastapi import HTTPException
        with self.assertRaises(HTTPException): main.finish_chat('before-reset','旧回复',[])
        self.assertEqual(self.client.get('/api/identity').json()['dialogue'],[])

    def test_concurrent_field_confirmation_does_not_overwrite(self):
        with patch('app.identity.structured_reply',new=AsyncMock(return_value={'reply':'试试这个名字','proposals':[{'section':'identity','field':'name','value':'松雨'}]})):
            self.client.post('/api/identity/explore',json={'text':'你好'})
            self.client.post('/api/identity/explore',json={'text':'再想想'})
        entries=self.client.get('/api/identity').json()['entries']
        for i,entry in enumerate(entries):
            response=self.client.post(f"/api/identity/entries/{entry['id']}/confirm",json={'updated_at':entry['updated_at']})
            self.assertEqual(response.status_code,200 if i==0 else 409)

    def test_credentials_encrypted_and_not_exported(self):
        from app.credentials import save,read
        with patch.dict(os.environ,{'MLP_SECRET_ENCRYPTION_KEY':'test-encryption-only'}):
            with main.db() as c:
                save(c,'qqmusic','test-private-value')
                self.assertEqual(read(c,'qqmusic'),'test-private-value')
                self.assertNotIn('test-private-value',c.execute('SELECT encrypted FROM service_credentials').fetchone()[0])
            backup=self.client.get('/api/backups/export').text
            self.assertNotIn('service_credentials',backup)
            self.assertNotIn('test-private-value',backup)

if __name__=='__main__': unittest.main()
