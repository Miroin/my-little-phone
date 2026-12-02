"""Exercise selective rollback against real Git histories, without user data."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('controller',Path(__file__).with_name('autonomous_site.py'))
c=importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


class SourceRollback(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        c.ROOT=self.root
        c.git('init')
        c.git('config','user.name','Test')
        c.git('config','user.email','test@example.invalid')
        self.file=self.root/'v2/frontend/src/example.ts'
        self.file.parent.mkdir(parents=True)
        self.file.write_text('const first = 1;\n'+('// spacer\n'*12)+'const last = 1;\n')
        self.data=self.root/'v2/backend/data/messages.db'
        self.data.parent.mkdir(parents=True)
        self.data.write_bytes(b'chat and thoughts must survive')
        self.asset=self.root/'v2-preview/index.html'
        self.asset.parent.mkdir(parents=True)
        self.asset.write_text('original build')
        self.commit('Original')
        self.file.write_text(self.file.read_text().replace('first = 1','first = 2'))
        self.asset.write_text('autonomous build')
        self.target=self.commit('Shenyan: example change')

    def commit(self, message):
        c.git('add','.')
        c.git('commit','-m',message)
        return c.git('rev-parse','HEAD')

    def undo(self):
        c.apply_plan({'action':'rollback','commit_sha':self.target,'base_sha':c.git('rev-parse','HEAD')})

    def test_later_fix_and_data_survive(self):
        self.file.write_text(self.file.read_text().replace('last = 1','last = 3'))
        self.asset.write_text('newer build to rebuild, not restore')
        self.commit('Later independent fix')
        self.undo()
        self.assertIn('first = 1',self.file.read_text())
        self.assertIn('last = 3',self.file.read_text())
        self.assertEqual(self.asset.read_text(),'newer build to rebuild, not restore')
        self.assertEqual(self.data.read_bytes(),b'chat and thoughts must survive')
        self.assertEqual(c.git('diff','--cached','--name-only'),'v2/frontend/src/example.ts')

    def test_conflicting_later_fix_stops_publication(self):
        self.file.write_text(self.file.read_text().replace('first = 2','first = 99'))
        self.commit('Conflicting human fix')
        with self.assertRaises(subprocess.CalledProcessError): self.undo()
        self.assertTrue(c.git('diff','--name-only','--diff-filter=U'))
        self.assertEqual(self.data.read_bytes(),b'chat and thoughts must survive')

    def test_protected_file_change_cannot_be_undone(self):
        self.data.write_bytes(b'new persisted conversation')
        self.target=self.commit('Shenyan: invalid data change')
        with self.assertRaises(ValueError): self.undo()
        self.assertEqual(self.data.read_bytes(),b'new persisted conversation')


if __name__=='__main__': unittest.main()
