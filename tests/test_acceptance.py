"""Black-box acceptance checks: all effects stay in disposable workspaces."""
import json
from pathlib import Path
import subprocess
import sqlite3
import sys
import tempfile
import time
import unittest

HARNESS = Path(__file__).resolve().parents[1] / 'harness.py'


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.project = self.root / 'project'
        self.project.mkdir()
        self.inputs = self.root / 'inputs'
        self.inputs.mkdir()
        self.serial = 0

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, str(HARNESS), '--project',
                                 str(self.project), *map(str, args)],
                                text=True, capture_output=True, timeout=20)
        if ok:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError:
            return result.stdout + result.stderr

    def contract(self, **changes):
        contract = {
            'objective': 'Produce the agreed local result',
            'scope': ['result.json', 'src'],
            'constraints': ['Stay within this disposable project'],
            'acceptance': [{'id': 'result', 'type': 'json_equals',
                            'path': 'result.json', 'value': {'ok': True}}],
            'budgets': {'max_actions': 50, 'max_seconds': 3600, 'max_attempts': 3},
        }
        contract.update(changes)
        path = self.inputs / f'contract-{self.serial}.json'
        self.serial += 1
        path.write_text(json.dumps(contract))
        return path

    def start(self, **changes):
        data = self.cli('start', '--contract', self.contract(**changes))
        # A printed top-level run object keeps the CLI composable.
        if isinstance(data, dict):
            for name in ('id', 'run_id'):
                if name in data:
                    return data[name]
            if isinstance(data.get('run'), dict):
                return data['run'].get('id', data['run'].get('run_id'))
        self.fail(f'Cannot locate the run identity in start output: {data}')

    def write(self, run, path='result.json', text='{"ok": true}', key=None, ok=True):
        self.serial += 1
        source = self.inputs / f'input-{self.serial}.txt'
        source.write_text(text)
        return self.cli('write', run, '--path', path, '--text-file', source,
                        '--key', key or f'write-{self.serial}', ok=ok)

    def test_finish_requires_actual_verification(self):
        run = self.start()
        self.write(run)
        self.cli('finish', run, ok=False)
        self.cli('verify', run)
        self.cli('finish', run)

    def test_failed_check_cannot_be_reported_complete(self):
        run = self.start()
        self.write(run, text='{"ok": false}')
        # A failed check may be represented as structured status or a nonzero exit.
        result = subprocess.run([sys.executable, str(HARNESS), '--project',
                                 str(self.project), 'verify', run],
                                text=True, capture_output=True, timeout=20)
        self.assertNotIn('Traceback', result.stderr)
        self.cli('finish', run, ok=False)
        receipt = self.cli('receipt', run)
        self.assertNotIn('**Status:** complete', str(receipt))

    def test_external_change_invalidates_verified_evidence(self):
        run = self.start()
        self.write(run)
        self.cli('verify', run)
        (self.project / 'result.json').write_text('{"ok": false}')
        self.cli('finish', run, ok=False)

    def test_scope_change_invalidates_even_unchanged_check_target(self):
        run = self.start()
        self.write(run)
        self.cli('verify', run)
        (self.project / 'src').mkdir()
        (self.project / 'src' / 'changed.txt').write_text('changed after verification')
        self.cli('finish', run, ok=False)

    def test_key_reuse_cannot_mean_a_new_operation(self):
        run = self.start()
        self.write(run, key='same')
        self.write(run, key='same')
        self.write(run, text='{"ok": false}', key='same', ok=False)
        self.assertEqual(json.loads((self.project / 'result.json').read_text()), {'ok': True})

    def test_replay_does_not_overwrite_newer_external_content(self):
        run = self.start()
        self.write(run, key='same')
        (self.project / 'result.json').write_text('{"manual": true}')
        # Replaying a completed key can return its receipt or reject a conflict,
        # but cannot repeat the original side effect.
        source = self.inputs / 'replay.txt'
        source.write_text('{"ok": true}')
        subprocess.run([sys.executable, str(HARNESS), '--project', str(self.project),
                        'write', run, '--path', 'result.json', '--text-file',
                        str(source), '--key', 'same'], capture_output=True, timeout=20)
        self.assertEqual(json.loads((self.project / 'result.json').read_text()), {'manual': True})

    def test_paths_are_confined_and_secret_targets_rejected(self):
        run = self.start()
        for path in ('../outside.txt', '/tmp/agent-workbench-must-not-exist.txt',
                     'src2/result.txt', '.env', 'src/.env', 'src/id_rsa',
                     '.agent-work/other.txt'):
            with self.subTest(path=path):
                self.write(run, path=path, text='blocked', ok=False)
        self.assertFalse((self.root / 'outside.txt').exists())

    def test_symlink_cannot_redirect_write(self):
        run = self.start()
        outside = self.root / 'outside'
        outside.mkdir()
        (self.project / 'src').symlink_to(outside, target_is_directory=True)
        self.write(run, path='src/result.txt', text='blocked', ok=False)
        self.assertFalse((outside / 'result.txt').exists())

    def test_stopped_runs_do_not_write(self):
        run = self.start()
        self.cli('stop', run)
        self.write(run, ok=False)
        self.assertFalse((self.project / 'result.json').exists())
        self.cli('resume', run)
        self.write(run)

    def test_expired_budget_is_not_reset_by_resume(self):
        run = self.start(budgets={'max_actions': 50, 'max_seconds': 1, 'max_attempts': 3})
        self.cli('stop', run)
        time.sleep(1.1)
        # Resume may itself reject expiration; either way mutation must fail.
        subprocess.run([sys.executable, str(HARNESS), '--project', str(self.project),
                        'resume', run], capture_output=True, timeout=20)
        self.write(run, ok=False)

    def test_json_boolean_is_not_an_integer(self):
        run = self.start()
        self.write(run, text='{"ok": 1}')
        self.cli('verify', run, ok=False)
        self.cli('finish', run, ok=False)

    def test_credential_source_file_cannot_be_copied(self):
        run = self.start()
        secret = self.inputs / '.env'
        secret.write_text('FAKE_TEST_TOKEN=not-a-real-secret')
        self.cli('write', run, '--path', 'result.json', '--text-file', secret,
                 '--key', 'credential-input', ok=False)
        self.assertFalse((self.project / 'result.json').exists())

    def test_uncertain_write_is_reconciled_without_rewriting(self):
        run = self.start()
        self.write(run, key='one')
        target = self.project / 'result.json'
        original_stat = target.stat()
        # Recreate the durable state of a process interrupted after the atomic
        # rename but before recording completion. This is test-only DB editing.
        with sqlite3.connect(self.project / '.agent-work' / 'state.sqlite3') as db:
            db.execute("UPDATE writes SET status='pending' WHERE run=?", (run,))
        self.cli('verify', run, ok=False)
        self.write(run, key='one')
        self.assertEqual(target.stat().st_mtime_ns, original_stat.st_mtime_ns)
        self.assertEqual(target.stat().st_ino, original_stat.st_ino)
        self.cli('verify', run)
        self.cli('finish', run)

    def test_uncertain_unapplied_write_blocks_fresh_keys(self):
        run = self.start()
        self.write(run, key='one')
        with sqlite3.connect(self.project / '.agent-work' / 'state.sqlite3') as db:
            db.execute("UPDATE writes SET status='pending' WHERE run=?", (run,))
        (self.project / 'result.json').unlink()
        self.write(run, key='one', ok=False)
        self.write(run, key='two', ok=False)
        self.cli('verify', run, ok=False)
        self.assertFalse((self.project / 'result.json').exists())

    def test_spent_action_budget_survives_stop_resume(self):
        run = self.start(budgets={'max_actions': 1, 'max_seconds': 3600, 'max_attempts': 3})
        self.write(run)
        self.cli('stop', run)
        self.cli('resume', run, ok=False)
        self.write(run, path='src/another.txt', text='blocked', ok=False)
        self.assertFalse((self.project / 'src' / 'another.txt').exists())

    def test_arbitrary_command_check_is_not_supported(self):
        self.cli('start', '--contract', self.contract(acceptance=[
            {'id': 'bad', 'type': 'command', 'command': ['sh', '-c', 'true']}]), ok=False)

    def test_acceptance_cannot_read_outside_scope(self):
        self.cli('start', '--contract', self.contract(acceptance=[
            {'id': 'bad', 'type': 'file_exists', 'path': '../private-file'}]), ok=False)


if __name__ == '__main__':
    unittest.main()
