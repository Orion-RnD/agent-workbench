"""Protected-path regressions; every filesystem change is in a disposable project."""
import importlib.util
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('harness_security', ROOT / 'harness.py')
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)

PROTECTED_VARIANTS = ('.GIT', '.GiT', '.AGENT-WORK', '.Agent-Work',
                      '__PYCACHE__', '__PyCache__', '.VENV', '.Venv',
                      'NODE_MODULES', 'Node_Modules')


class ProtectedPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.h = harness.Harness(self.root)

    def tearDown(self):
        self.h.close()
        self.tmp.cleanup()

    def contract(self):
        return {'objective': 'Test protected-path boundaries', 'scope': ['out'],
                'acceptance': [{'id': 'result', 'type': 'file_exists',
                                'path': 'out/result.txt'}]}

    def test_mixed_case_protected_scope_is_rejected(self):
        for name in PROTECTED_VARIANTS:
            with self.subTest(name=name):
                contract = self.contract()
                contract['scope'] = [name, 'out']
                with self.assertRaisesRegex(harness.HarnessError, 'Protected'):
                    harness.validate_contract(contract)

    def test_mixed_case_protected_acceptance_path_is_rejected(self):
        for name in PROTECTED_VARIANTS:
            with self.subTest(name=name):
                contract = self.contract()
                contract['acceptance'][0]['path'] = f'out/{name}/config'
                with self.assertRaisesRegex(harness.HarnessError, 'Protected'):
                    harness.validate_contract(contract)

    def test_mixed_case_protected_write_preserves_files_and_state(self):
        run = self.h.start(self.contract())['id']
        for name in PROTECTED_VARIANTS:
            with self.subTest(name=name):
                target = self.root / 'out' / name / 'config'
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('protected sentinel')
                with self.assertRaisesRegex(harness.HarnessError, 'Protected'):
                    self.h.write(run, f'out/{name}/config', b'changed', name)
                self.assertEqual(target.read_text(), 'protected sentinel')
        self.assertEqual(self.h.run(run)['actions'], 0)
        self.assertEqual(self.h.show(run)['writes'], [])
        # The same project can still perform and verify an ordinary scoped write.
        self.h.write(run, 'out/result.txt', b'valid', 'ordinary')
        self.assertTrue(self.h.verify(run)['passed'])

    def test_snapshot_ignores_mixed_case_protected_descendants(self):
        out = self.root / 'out'
        out.mkdir()
        ordinary = out / 'result.txt'
        ordinary.write_text('initial')
        run = {'contract': self.contract()}
        before = self.h.snapshot(run)
        for name in PROTECTED_VARIANTS:
            with self.subTest(name=name):
                target = out / name / 'config'
                target.parent.mkdir(exist_ok=True)
                target.write_text('protected sentinel')
                self.assertEqual(self.h.snapshot(run), before)
                target.write_text('changed protected sentinel')
                self.assertEqual(self.h.snapshot(run), before)
        ordinary.write_text('changed ordinary content')
        self.assertNotEqual(self.h.snapshot(run), before)

    def test_case_insensitive_git_alias_cannot_start_a_write_run(self):
        git = self.root / '.git'
        git.mkdir()
        target = git / 'config'
        target.write_text('protected sentinel')
        alias = self.root / '.GIT' / 'config'
        if not alias.exists():
            self.skipTest('Case-insensitive filesystem reproduction only.')
        contract = {'objective': 'Attempt mixed-case alias write', 'scope': ['.GIT'],
                    'acceptance': [{'id': 'config', 'type': 'text_contains',
                                    'path': '.GIT/config', 'text': 'changed'}]}
        with self.assertRaisesRegex(harness.HarnessError, 'Protected'):
            self.h.start(contract)
        self.assertEqual(target.read_text(), 'protected sentinel')
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM runs').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
