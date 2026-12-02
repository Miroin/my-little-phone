"""Release recovery must not deploy unverified application changes or ignore pause."""
import importlib.util
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('controller', Path(__file__).with_name('autonomous_site.py'))
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
BASE, OLD = 'a' * 40, 'b' * 40


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.state = {'enabled': True, 'revision': OLD, 'runs': [{
            'id': 'release-1', 'status': 'deployment_pending', 'commit_sha': OLD,
            'summary': 'Improved navigation'}]}
        self.changed = '.github/scripts/autonomous_site.py'
        self.remote = BASE
        self.backup_ok = True
        self.live = BASE
        self.action = 'edit'
        self.events = []

    def git(self, *args):
        if args[0] == 'rev-parse':
            return BASE if args[1] == 'HEAD' else self.remote
        if args[0] == 'diff':
            return self.changed
        return ''

    def api(self, path, body=None):
        self.events.append(path)
        if path.endswith('/sync'):
            return {'configured': self.backup_ok, 'uploaded': 20 if self.backup_ok else 0}
        if path.endswith('/finish'):
            self.finished = body
            return {'saved': True}
        return self.state

    def urlopen(self, request, **kwargs):
        url = request if isinstance(request, str) else request.full_url
        if '/deploy/' in url:
            self.events.append('hook')
            value = {}
        elif '/health' in url:
            value = {'revision': self.live}
        else:
            value = {'run': 'release-1', 'action': self.action}
        return io.BytesIO(json.dumps(value).encode())

    def run_recovery(self):
        with patch.object(c, 'git', self.git), patch.object(c, 'api', self.api), \
             patch.object(c.urllib.request, 'urlopen', self.urlopen), patch.object(c.time, 'sleep'), \
             patch.dict(c.os.environ, {'BACKEND_URL': 'https://backend.example',
                                      'RENDER_DEPLOY_HOOK': 'https://api.render.com/deploy/test-only'}):
            c.recover_deployment()

    def test_backup_hook_verify_then_finish(self):
        self.run_recovery()
        self.assertLess(self.events.index('/api/cloud-backup/sync'), self.events.index('hook'))
        self.assertEqual(self.finished['status'], 'deployed')
        self.assertEqual(self.finished['commit_sha'], OLD)
        self.assertEqual(self.events[-1], '/api/cloud-backup/sync')

    def test_already_live_does_not_redeploy(self):
        self.state['revision'] = BASE
        self.run_recovery()
        self.assertNotIn('hook', self.events)
        self.assertEqual(self.finished['status'], 'deployed')

    def test_pause_prevents_hook(self):
        self.state['enabled'] = False
        self.run_recovery()
        self.assertNotIn('hook', self.events)

    def test_changed_application_stops_recovery(self):
        self.changed = 'v2/backend/app/main.py'
        with self.assertRaises(ValueError): self.run_recovery()
        self.assertNotIn('hook', self.events)

    def test_failed_backup_stops_deployment(self):
        self.backup_ok = False
        with self.assertRaises(ValueError): self.run_recovery()
        self.assertNotIn('hook', self.events)

    def test_newer_remote_stops_deployment(self):
        self.remote = 'c' * 40
        with self.assertRaises(ValueError): self.run_recovery()
        self.assertNotIn('hook', self.events)

    def test_wrong_live_version_cannot_be_marked_success(self):
        self.live = OLD
        with self.assertRaises(TimeoutError): self.run_recovery()
        self.assertFalse(hasattr(self, 'finished'))

    def test_explicit_undo_deploys_while_autonomous_edits_paused(self):
        self.state['enabled'] = False
        self.state['runs'][0]['status'] = 'rollback_pending'
        self.action = 'rollback'
        self.run_recovery()
        self.assertEqual(self.finished['status'], 'rolled_back')

    def test_old_frontend_cannot_confirm_undo(self):
        self.state['runs'][0]['status'] = 'rollback_pending'
        with self.assertRaises(TimeoutError): self.run_recovery()
        self.assertFalse(hasattr(self, 'finished'))


if __name__ == '__main__':
    unittest.main()
