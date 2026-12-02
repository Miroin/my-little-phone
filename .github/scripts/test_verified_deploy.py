import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('release',Path(__file__).with_name('deploy_verified.py'))
r=importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


class ReleaseGuards(unittest.TestCase):
    def setUp(self):
        self.remote='a'*40
        self.checks=[{'id':i,'name':name,'app':{'slug':'github-actions'},'status':'completed','conclusion':'success'}
                     for i,name in enumerate(('backend','frontend','backend-image'))]

    def api(self,path):
        return {'object':{'sha':self.remote}} if '/git/ref/' in path else {'check_runs':self.checks}

    def verify(self):
        with patch.object(r,'github',self.api):
            r.check_revision('a'*40)

    def test_verified_revision_allowed(self):
        self.verify()

    def test_changed_revision_refused(self):
        self.remote='b'*40
        with self.assertRaises(ValueError):self.verify()

    def test_new_failure_not_hidden_by_older_success(self):
        self.checks.append({**self.checks[0],'id':100,'conclusion':'failure'})
        with self.assertRaises(ValueError):self.verify()

    def test_missing_or_running_check_refused(self):
        self.checks[1]['status']='in_progress'
        with self.assertRaises(ValueError):self.verify()
        self.checks.pop(1)
        with self.assertRaises(ValueError):self.verify()


if __name__=='__main__':unittest.main()
