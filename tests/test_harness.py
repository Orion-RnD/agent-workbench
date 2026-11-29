import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('harness', ROOT / 'harness.py')
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.h = harness.Harness(self.root)

    def tearDown(self):
        self.h.close()
        self.tmp.cleanup()

    def contract(self, **budgets):
        return {'objective': 'Write a validated result', 'scope': ['out'],
                'constraints': ['No network'],
                'acceptance': [{'id': 'json', 'type': 'json_equals', 'path': 'out/result.json', 'value': {'ok': True}}],
                'budgets': {**harness.DEFAULT_BUDGETS, **budgets}}

    def start(self, **budgets):
        return self.h.start(self.contract(**budgets))['id']

    def write(self, run, key='first'):
        return self.h.write(run, 'out/result.json', b'{"ok":true}', key)

    def test_success_receipt_and_restart(self):
        run = self.start()
        self.write(run)
        self.h.note(run, 'decisions', 'Use a JSON result.')
        self.h.close()
        self.h = harness.Harness(self.root)
        self.assertTrue(self.h.verify(run)['passed'])
        self.assertEqual(self.h.transition(run, 'finish')['status'], 'complete')
        receipt = self.h.receipt(run)
        self.assertIn('json: PASS', receipt)
        self.assertIn('Use a JSON result.', receipt)
        self.assertIn('Other app or agent usage is not measured', receipt)

    def test_failure_is_not_completion(self):
        run = self.start()
        self.assertFalse(self.h.verify(run)['passed'])
        with self.assertRaises(harness.HarnessError):
            self.h.transition(run, 'finish')

    def test_stale_other_scoped_file_invalidates(self):
        run = self.start()
        self.write(run)
        self.assertTrue(self.h.verify(run)['passed'])
        (self.root / 'out/unrelated.txt').write_text('new source')
        self.assertFalse(self.h.show(run)['evidence_current'])
        with self.assertRaisesRegex(harness.HarnessError, 'changed'):
            self.h.transition(run, 'finish')

    def test_idempotency_no_rewrite(self):
        run = self.start()
        self.write(run)
        before = self.h.run(run)['actions']
        self.assertTrue(self.write(run)['replayed'])
        self.assertEqual(self.h.run(run)['actions'], before)
        with self.assertRaisesRegex(harness.HarnessError, 'different'):
            self.h.write(run, 'out/result.json', b'new', 'first')
        (self.root / 'out/result.json').write_text('newer user change')
        with self.assertRaisesRegex(harness.HarnessError, 'refusing automatic replay'):
            self.write(run)
        self.assertEqual((self.root / 'out/result.json').read_text(), 'newer user change')

    def test_stop_resume_forces_reverification(self):
        run = self.start()
        self.write(run)
        self.h.verify(run)
        self.h.transition(run, 'stop')
        with self.assertRaises(harness.HarnessError):
            self.write(run, key='second')
        self.h.transition(run, 'resume')
        with self.assertRaises(harness.HarnessError):
            self.h.transition(run, 'finish')
        self.assertTrue(self.h.verify(run)['passed'])

    def test_budget_and_abandon(self):
        run = self.start(max_attempts=1)
        self.assertFalse(self.h.verify(run)['passed'])
        with self.assertRaisesRegex(harness.HarnessError, 'attempt budget'):
            self.h.verify(run)
        self.h.transition(run, 'stop')
        self.h.transition(run, 'resume')
        with self.assertRaisesRegex(harness.HarnessError, 'attempt budget'):
            self.h.verify(run)
        self.h.transition(run, 'abandon', 'Revise acceptance scope after diagnosis.')
        self.assertNotEqual(self.start(), run)

    def test_expired_budget_is_not_reset(self):
        run = self.start(max_seconds=1)
        self.h.db.execute('UPDATE runs SET started=? WHERE id=?', (time.time() - 2, run))
        self.h.transition(run, 'stop')
        with self.assertRaisesRegex(harness.HarnessError, 'Elapsed'):
            self.h.transition(run, 'resume')

    def test_action_budget_limits_work_but_not_stop(self):
        run = self.start(max_actions=1)
        self.write(run)
        with self.assertRaisesRegex(harness.HarnessError, 'Action budget'):
            self.h.verify(run)
        self.assertEqual(self.h.transition(run, 'stop')['status'], 'stopped')

    def test_reject_escape_secret_symlink_and_scope(self):
        run = self.start()
        for path in ['../escape', '/tmp/escape', '.env', 'out/.env.local', 'out/id_rsa', 'out/thing.key', 'out/node_modules/source.js', 'out/.venv/result.txt', 'out/__pycache__/x.pyc', 'other.txt']:
            with self.subTest(path=path), self.assertRaises(harness.HarnessError):
                self.h.write(run, path, b'hello', path)
        (self.root / 'out').symlink_to(self.root.parent, target_is_directory=True)
        with self.assertRaises(harness.HarnessError):
            self.write(run)

    def test_intent_survives_failure_before_file_change(self):
        run = self.start()
        with patch.object(harness.os, 'replace', side_effect=OSError('simulated interruption')):
            with self.assertRaises(OSError):
                self.write(run)
        self.assertEqual(self.h.show(run)['writes'][0]['status'], 'pending')
        with self.assertRaisesRegex(harness.HarnessError, 'refusing automatic replay'):
            self.write(run)
        with self.assertRaisesRegex(harness.HarnessError, 'Uncertain'):
            self.h.verify(run)

    def test_reconcile_intent_after_file_landed(self):
        run = self.start()
        self.write(run)
        # Simulate the exact persisted state after replace succeeds but before
        # marking the write done. Reopen to establish durable recovery.
        self.h.db.execute("UPDATE writes SET status='pending' WHERE run=?", (run,))
        self.h.close()
        self.h = harness.Harness(self.root)
        self.assertTrue(self.write(run)['replayed'])
        self.assertEqual(self.h.show(run)['writes'][0]['status'], 'done')
        self.assertEqual(self.h.show(run)['events'][-1]['kind'], 'write_reconciled')

    def test_json_true_is_not_number_one(self):
        run = self.start()
        self.h.write(run, 'out/result.json', b'{"ok":1}', 'wrong')
        self.assertFalse(self.h.verify(run)['passed'])

    def test_all_predicates(self):
        c = self.contract()
        content = b'hello world'
        c['acceptance'] = [
            {'id': 'exists', 'type': 'file_exists', 'path': 'out/a.txt'},
            {'id': 'hash', 'type': 'sha256', 'path': 'out/a.txt', 'expected': harness.digest(content)},
            {'id': 'contains', 'type': 'text_contains', 'path': 'out/a.txt', 'text': 'world'}]
        run = self.h.start(c)['id']
        self.h.write(run, 'out/a.txt', content, 'a')
        self.assertTrue(self.h.verify(run)['passed'])

    def test_init_preserves_existing_files(self):
        (self.root / 'PROJECT_MAP.md').write_text('my map')
        result = harness.init_project(self.h)
        self.assertEqual(result['created'], ['contract.example.json'])
        self.assertEqual((self.root / 'PROJECT_MAP.md').read_text(), 'my map')

    def test_contract_rejects_empty_checks_and_unknown_fields(self):
        c = self.contract()
        c['acceptance'] = []
        with self.assertRaises(harness.HarnessError):
            self.h.start(c)
        c = self.contract()
        c['approval_override'] = True
        with self.assertRaises(harness.HarnessError):
            self.h.start(c)

    def test_secret_input_refused_and_completed_evidence_is_historical(self):
        env = self.root / '.env'
        env.write_text('SECRET=example')
        with self.assertRaises(harness.HarnessError):
            harness.read_small(env)
        run = self.start()
        self.write(run)
        self.h.verify(run)
        self.h.transition(run, 'finish')
        (self.root / 'out/result.json').write_text('changed')
        with self.assertRaisesRegex(harness.HarnessError, 'historical'):
            self.h.transition(run, 'finish')


if __name__ == '__main__':
    unittest.main()
