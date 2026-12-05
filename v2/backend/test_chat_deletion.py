"""Destructive operations tested only against a disposable local database."""
import os
import tempfile
import unittest
import json
from pathlib import Path
from unittest.mock import patch, AsyncMock

temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
root = Path(temporary.name)
os.environ.update(MLP_DATABASE_PATH=str(root/'test.db'), MLP_AUDIO_PATH=str(root/'audio'),
                  MLP_MEDIA_PATH=str(root/'media'), MLP_ACCESS_TOKEN='', SUPABASE_URL='', SUPABASE_SERVICE_ROLE_KEY='')
from fastapi.testclient import TestClient
from fastapi import HTTPException
from app import main


class ChatDeletionTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        with main.db() as c:
            for table in ('messages','chat_runs','message_tombstones','chat_run_tombstones','audio_assets','calls'):
                c.execute(f'DELETE FROM {table}')

    def seed(self, id, text='hello', speaker='user'):
        with main.db() as c:
            c.execute('INSERT INTO messages VALUES(?,?,?,?,?,NULL)', (id,speaker,'text',text,main.now()))

    def delete(self, ids=None, scope='selected'):
        return self.client.post('/api/messages/delete',json={'scope':scope,'ids':ids or [],'confirm':True})

    def test_confirmation_atomic_validation_and_preservation(self):
        self.seed('one');self.seed('two')
        memory=main.create_memory(main.MemoryCreate(layer='event',content='A saved memory '+main.new_id(),status='active'))
        before=self.client.get('/api/identity').json()['entries']
        self.assertEqual(self.client.post('/api/messages/delete',json={'ids':['one']}).status_code,422)
        self.assertEqual(self.delete(['one','missing']).status_code,409)
        self.assertEqual(len(self.client.get('/api/messages').json()),2)
        self.assertEqual(self.delete(['one','one']).json(),{'deleted':1})
        self.assertEqual([m['id'] for m in self.client.get('/api/messages').json()],['two'])
        self.assertEqual(self.client.get('/api/messages/deleted').json(),['one'])
        self.assertEqual(self.client.get('/api/identity').json()['entries'],before)
        with main.db() as c:self.assertIsNotNone(c.execute('SELECT id FROM memory_items WHERE id=?',(memory['id'],)).fetchone())

    def test_clear_all_includes_unloaded_and_new_messages_work(self):
        with main.db() as c:
            c.executemany('INSERT INTO messages VALUES(?,?,?,?,?,NULL)',[(str(i),'user','text','old',main.now()) for i in range(520)])
        self.assertEqual(len(self.client.get('/api/messages').json()),100)
        self.assertEqual(self.delete(scope='all').json(),{'deleted':520})
        self.assertEqual(self.client.get('/api/messages').json(),[])
        run=main.prepare_chat(main.ChatRequest(text='new chat',request_id='new-after-clear'))
        reply=main.finish_chat(run[4],'new reply',[])
        self.assertIn(reply['id'],[m['id'] for m in self.client.get('/api/messages').json()])

    def test_old_backup_and_retry_cannot_resurrect(self):
        run=main.prepare_chat(main.ChatRequest(text='secret',request_id='deleted-request'))
        backup=self.client.get('/api/backups/export').content
        self.assertEqual(self.delete([run[0]['id']]).status_code,200)
        with self.assertRaises(HTTPException):main.finish_chat(run[4],'late reply',[])
        with self.assertRaises(HTTPException):main.prepare_chat(main.ChatRequest(text='secret',request_id='deleted-request'))
        preview=self.client.post('/api/backups/restore-preview',files={'file':('backup.json',backup,'application/json')})
        restored=self.client.post('/api/backups/restore-confirm',json={'token':preview.json()['token']})
        self.assertEqual(restored.status_code,200,restored.text)
        self.assertEqual(self.client.get('/api/messages').json(),[])

    def test_audio_and_call_copy_removed_but_call_kept(self):
        self.seed('voice','voice message','assistant')
        file=main.AUDIO_PATH/'voice.mp3';file.write_bytes(b'test')
        with main.db() as c:
            c.execute('INSERT INTO audio_assets VALUES(?,?,?,?,?,?,?,?,?,?)',('audio','voice',str(file),'audio/mpeg',20,'voice message','ready',None,main.now(),main.now()))
            c.execute("INSERT INTO calls(id,direction,status,started_at,turns_json) VALUES('call','outgoing','ended',?,?)",(main.now(),json.dumps([{'messageId':'voice','text':'voice message'},{'messageId':'keep','text':'kept'}])))
        backup=self.client.get('/api/backups/export').content
        self.assertEqual(self.delete(['voice']).status_code,200)
        self.assertFalse(file.exists())
        with main.db() as c:self.assertEqual(len(json.loads(c.execute("SELECT turns_json FROM calls WHERE id='call'").fetchone()[0])),1)
        preview=self.client.post('/api/backups/restore-preview',files={'file':('backup.json',backup,'application/json')})
        self.assertEqual(self.client.post('/api/backups/restore-confirm',json={'token':preview.json()['token']}).status_code,200)
        self.assertEqual(self.client.get('/api/voice/messages/voice').status_code,404)
        self.assertFalse((main.AUDIO_PATH/'audio.mp3').exists())

    def test_voice_generation_cannot_write_after_deletion(self):
        self.seed('inflight','[语音]hello','assistant')
        async def synth(_):
            self.assertEqual(self.delete(['inflight']).status_code,200)
            return b'audio',100
        with patch('app.voice.voice_text',return_value=(True,'hello')),patch('app.voice._minimax_synthesize',new=AsyncMock(side_effect=synth)):
            response=self.client.post('/api/voice/messages/inflight')
        self.assertGreaterEqual(response.status_code,400)
        self.assertEqual(self.client.get('/api/messages').json(),[])
        self.assertFalse(list(main.AUDIO_PATH.glob('*.mp3')))


if __name__=='__main__':unittest.main()
