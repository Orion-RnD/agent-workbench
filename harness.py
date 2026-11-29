#!/usr/bin/env python3
"""Local task contracts, checked workspace writes, evidence and resumable receipts.

No model calls, network, subprocesses, purchases or deletes. These checks govern
this CLI only: this is NOT an OS security sandbox or a controller of other tools.
Use a trusted project directory; concurrent hostile filesystem actors are outside
the threat model. Acceptance checks prove only their explicitly specified facts.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timezone
from uuid import uuid4

MAX_BYTES = 8 * 1024 * 1024
MAX_FILES = 5000
MAX_SNAPSHOT_BYTES = 128 * 1024 * 1024
EXCLUDED = {'.git', '.agent-work', '__pycache__', '.venv', 'node_modules'}
SECRET_NAMES = {'secrets', '.ssh', '.aws', '.gnupg', 'credentials',
                'credentials.json', 'token.json', 'tokens.json', 'id_rsa', 'id_ed25519'}
DEFAULT_BUDGETS = {'max_actions': 50, 'max_seconds': 3600, 'max_attempts': 3}


class HarnessError(ValueError):
    pass


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def secret(part):
    p = part.lower()
    return (p in SECRET_NAMES or p == '.env' or p.startswith('.env.') or
            p.endswith(('.pem', '.key', '.p12', '.pfx')) or p.startswith('secrets.'))


def relative(value):
    if not isinstance(value, str) or not value or '\\' in value or '\x00' in value:
        raise HarnessError('A nonempty relative project path is required.')
    p = PurePosixPath(value)
    if p.is_absolute() or '..' in p.parts or not p.parts:
        raise HarnessError('Absolute paths and parent traversal are not permitted.')
    if any(x.casefold() in EXCLUDED or secret(x) for x in p.parts):
        raise HarnessError('Protected state, generated dependency and credential paths are excluded.')
    return p.as_posix()


def text(value, label, limit=20000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise HarnessError(label + ' must be nonempty text within the length limit.')
    return value


def read_small(path):
    path = Path(path)
    if any(secret(part) for part in path.parts):
        raise HarnessError('Credential files are excluded from harness reads.')
    if any(p.is_symlink() for p in [path, *path.parents]) or not path.is_file():
        raise HarnessError('Input must be a regular file, not a symlink.')
    if path.stat().st_size > MAX_BYTES:
        raise HarnessError('Input exceeds the 8 MiB limit.')
    data = path.read_bytes()
    if len(data) > MAX_BYTES:
        raise HarnessError('Input exceeds the 8 MiB limit.')
    return data


def validate_contract(data):
    if not isinstance(data, dict):
        raise HarnessError('Contract must be a JSON object.')
    unknown = set(data) - {'objective', 'scope', 'constraints', 'acceptance', 'budgets'}
    if unknown:
        raise HarnessError('Unknown contract fields: ' + ', '.join(sorted(unknown)))
    result = {'objective': text(data.get('objective'), 'Objective')}
    scope = data.get('scope')
    if not isinstance(scope, list) or not scope or len(scope) > 100:
        raise HarnessError('Scope must contain 1–100 project paths.')
    result['scope'] = list(dict.fromkeys(relative(p) for p in scope))
    constraints = data.get('constraints', [])
    if not isinstance(constraints, list) or len(constraints) > 100:
        raise HarnessError('Constraints must be a list of text.')
    result['constraints'] = [text(c, 'Constraint') for c in constraints]
    checks = data.get('acceptance')
    if not isinstance(checks, list) or not checks or len(checks) > 100:
        raise HarnessError('Acceptance must contain 1–100 explicit checks.')
    seen = set()
    for c in checks:
        if not isinstance(c, dict):
            raise HarnessError('Each acceptance check must be an object.')
        check_id = text(c.get('id'), 'Check ID', 100)
        if check_id in seen:
            raise HarnessError('Acceptance check IDs must be unique.')
        seen.add(check_id)
        typ = c.get('type')
        params = {'file_exists': set(), 'sha256': {'expected'},
                  'json_equals': {'value'}, 'text_contains': {'text'}}
        if typ not in params or set(c) != {'id', 'type', 'path'} | params[typ]:
            raise HarnessError('Invalid check type or fields: ' + check_id)
        c['path'] = relative(c['path'])
        if not any(c['path'] == p or c['path'].startswith(p + '/') for p in result['scope']):
            raise HarnessError('Acceptance paths must be within the declared scope.')
        if typ == 'text_contains':
            text(c['text'], 'Expected text')
        if typ == 'sha256':
            s = c['expected']
            if not isinstance(s, str) or len(s) != 64 or any(x not in '0123456789abcdef' for x in s):
                raise HarnessError('Expected SHA-256 must be 64 lowercase hexadecimal characters.')
    result['acceptance'] = checks
    budgets = data.get('budgets', {})
    if not isinstance(budgets, dict) or set(budgets) - set(DEFAULT_BUDGETS):
        raise HarnessError('Unknown budget field.')
    result['budgets'] = {**DEFAULT_BUDGETS, **budgets}
    for name, amount in result['budgets'].items():
        if type(amount) is not int or amount <= 0 or amount > 1000000:
            raise HarnessError(name + ' must be a positive integer, at most 1,000,000.')
    return result


class Harness:
    def __init__(self, project):
        requested = Path(project).expanduser().absolute()
        if not requested.is_dir():
            raise HarnessError('Project directory does not exist.')
        # Refuse even a symlink ancestor: the project identity must be explicit.
        if any(p.is_symlink() for p in [requested, *requested.parents]):
            raise HarnessError('Project path must not pass through a symlink.')
        self.project = requested.resolve()
        self.state = self.project / '.agent-work'
        if self.state.is_symlink():
            raise HarnessError('State directory must not be a symlink.')
        self.state.mkdir(mode=0o700, exist_ok=True)
        self.state.chmod(0o700)
        db_path = self.state / 'state.sqlite3'
        if db_path.is_symlink():
            raise HarnessError('State database must not be a symlink.')
        self.db = sqlite3.connect(db_path, timeout=10, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        db_path.chmod(0o600)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY, contract TEXT NOT NULL, contract_hash TEXT NOT NULL,
            status TEXT NOT NULL, created TEXT NOT NULL, started REAL NOT NULL,
            actions INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
            verified_snapshot TEXT, checks TEXT, finished TEXT);
          CREATE TABLE IF NOT EXISTS events (
            seq INTEGER PRIMARY KEY, run TEXT REFERENCES runs(id), at TEXT NOT NULL,
            kind TEXT NOT NULL, detail TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS writes (
            run TEXT REFERENCES runs(id), key TEXT, path TEXT NOT NULL,
            desired_hash TEXT NOT NULL, status TEXT NOT NULL,
            PRIMARY KEY(run,key));
        ''')

    def close(self):
        self.db.close()

    def event(self, run, kind, detail):
        self.db.execute('INSERT INTO events(run,at,kind,detail) VALUES(?,?,?,?)',
                        (run, stamp(), kind, json.dumps(detail)))

    def path(self, value):
        value = relative(value)
        target = self.project / value
        cursor = self.project
        for part in PurePosixPath(value).parts:
            cursor = cursor / part
            if cursor.is_symlink():
                raise HarnessError('Symlinks are not permitted in workspace paths.')
        if not target.resolve().is_relative_to(self.project):
            raise HarnessError('Path escapes the project.')
        return target

    def run(self, run_id):
        row = self.db.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
        if row is None:
            raise HarnessError('Unknown run.')
        r = dict(row)
        if digest(r['contract'].encode()) != r['contract_hash']:
            raise HarnessError('Stored contract has changed; cannot continue.')
        r['contract'] = json.loads(r['contract'])
        r['checks'] = json.loads(r['checks']) if r['checks'] else None
        return r

    def budget(self, r, verify=False):
        if r['status'] not in {'active', 'verified'}:
            raise HarnessError('Run is ' + r['status'] + '; no work may execute.')
        b = r['contract']['budgets']
        if r['actions'] >= b['max_actions']:
            raise HarnessError('Action budget exhausted; inspect the receipt and start a new bounded task.')
        if time.time() - r['started'] >= b['max_seconds']:
            raise HarnessError('Elapsed-time budget exhausted; start a new bounded task.')
        if verify and r['attempts'] >= b['max_attempts']:
            raise HarnessError('Verification attempt budget exhausted; inspect failures before a new task.')

    def charge(self, run_id):
        self.db.execute('UPDATE runs SET actions=actions+1 WHERE id=?', (run_id,))

    def snapshot(self, r):
        result = {}
        byte_count = 0
        def add(path):
            nonlocal byte_count
            rel = path.relative_to(self.project).as_posix()
            if any(x.casefold() in EXCLUDED or secret(x) for x in PurePosixPath(rel).parts):
                return
            self.path(rel)
            if path.is_dir():
                result[rel + '/'] = 'directory'
                for child in sorted(path.iterdir()):
                    add(child)
            elif path.is_file():
                data = read_small(path)
                byte_count += len(data)
                result[rel] = digest(data)
            elif not path.exists():
                result[rel] = 'missing'
            else:
                raise HarnessError('Only regular files and directories may be in scope.')
            if len(result) > MAX_FILES or byte_count > MAX_SNAPSHOT_BYTES:
                raise HarnessError('Scope is too large; narrow it before continuing.')
        for scope in r['contract']['scope']:
            add(self.path(scope))
        return digest(encoded(result))

    def start(self, contract):
        contract = validate_contract(contract)
        # Inspect scope before recording the run.
        self.snapshot({'contract': contract})
        self.db.execute('BEGIN IMMEDIATE')
        try:
            pending = self.db.execute("SELECT id FROM runs WHERE status NOT IN ('complete','abandoned')").fetchone()
            if pending:
                raise HarnessError('An unresolved run exists. Resume it, or use a separate project.')
            run_id = 'run_' + uuid4().hex[:12]
            raw = encoded(contract).decode()
            self.db.execute('INSERT INTO runs(id,contract,contract_hash,status,created,started) VALUES(?,?,?,?,?,?)',
                            (run_id, raw, digest(raw.encode()), 'active', stamp(), time.time()))
            self.event(run_id, 'started', {'contract_hash': digest(raw.encode())})
            self.db.commit()
            return self.show(run_id)
        except Exception:
            self.db.rollback()
            raise

    def show(self, run_id):
        r = self.run(run_id)
        r['events'] = [dict(e, detail=json.loads(e['detail'])) for e in self.db.execute(
            'SELECT seq,at,kind,detail FROM events WHERE run=? ORDER BY seq', (run_id,))]
        r['writes'] = [dict(w) for w in self.db.execute('SELECT key,path,desired_hash,status FROM writes WHERE run=?', (run_id,))]
        r['elapsed_seconds'] = round(time.time() - r['started'], 3)
        if r['verified_snapshot']:
            try:
                r['evidence_current'] = self.snapshot(r) == r['verified_snapshot']
            except (OSError, HarnessError):
                r['evidence_current'] = False
        else:
            r['evidence_current'] = False
        return r

    def note(self, run_id, kind, value):
        if kind not in {'facts', 'decisions', 'progress', 'lessons'}:
            raise HarnessError('Unknown note category.')
        value = text(value, 'Note')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            self.budget(self.run(run_id))
            self.charge(run_id)
            self.event(run_id, kind, {'text': value})
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {'run': run_id, 'recorded': kind}

    def write(self, run_id, path, data, key):
        text(key, 'Idempotency key', 100)
        if len(data) > MAX_BYTES:
            raise HarnessError('Write exceeds the 8 MiB limit.')
        data.decode('utf-8')
        path = relative(path)
        desired = digest(data)
        self.db.execute('BEGIN IMMEDIATE')
        try:
            r = self.run(run_id)
            if r['status'] not in {'active', 'verified'}:
                raise HarnessError('Run is ' + r['status'] + '; no work may execute.')
            target = self.path(path)
            if not any(path == p or path.startswith(p + '/') for p in r['contract']['scope']):
                raise HarnessError('Write is outside the contract scope.')
            old = self.db.execute('SELECT * FROM writes WHERE run=? AND key=?', (run_id, key)).fetchone()
            if old:
                if old['path'] != path or old['desired_hash'] != desired:
                    raise HarnessError('Idempotency key already belongs to a different write.')
                if target.is_file() and digest(read_small(target)) == desired:
                    if old['status'] != 'done':
                        self.db.execute("UPDATE writes SET status='done' WHERE run=? AND key=?", (run_id, key))
                        self.event(run_id, 'write_reconciled', {'key': key, 'path': path, 'sha256': desired})
                    self.db.commit()
                    return {'run': run_id, 'path': path, 'sha256': desired, 'replayed': True}
                raise HarnessError('Previous write is uncertain or was later changed; refusing automatic replay.')
            if self.db.execute("SELECT 1 FROM writes WHERE run=? AND status='pending'", (run_id,)).fetchone():
                raise HarnessError('An uncertain write must be reconciled before another write.')
            self.budget(r)
            if target.exists() and not target.is_file():
                raise HarnessError('Write destination must be a regular file.')
            self.charge(run_id)
            self.db.execute('INSERT INTO writes VALUES(?,?,?,?,?)', (run_id, key, path, desired, 'pending'))
            self.db.execute("UPDATE runs SET status='active',verified_snapshot=NULL,checks=NULL WHERE id=?", (run_id,))
            self.event(run_id, 'write_intent', {'key': key, 'path': path, 'sha256': desired})
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        # The intent is durable before a file is touched. A crash leaves pending,
        # and the same key only reconciles if the actual destination matches.
        temporary = None
        try:
            target = self.path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            previous_mode = target.stat().st_mode & 0o777 if target.exists() else 0o600
            fd, temporary = tempfile.mkstemp(prefix='.agent-write-', dir=target.parent)
            with os.fdopen(fd, 'wb') as f:
                os.fchmod(f.fileno(), previous_mode)
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            self.path(path)
            os.replace(temporary, target)
            temporary = None
            directory = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
            self.db.execute('BEGIN IMMEDIATE')
            self.db.execute("UPDATE writes SET status='done' WHERE run=? AND key=?", (run_id, key))
            self.event(run_id, 'write_done', {'key': key, 'path': path, 'sha256': desired})
            self.db.commit()
        except Exception:
            if self.db.in_transaction:
                self.db.rollback()
            raise
        finally:
            if temporary:
                Path(temporary).unlink(missing_ok=True)
        return {'run': run_id, 'path': path, 'sha256': desired, 'replayed': False}

    def verify(self, run_id):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            r = self.run(run_id)
            self.budget(r, verify=True)
            if self.db.execute("SELECT 1 FROM writes WHERE run=? AND status='pending'", (run_id,)).fetchone():
                raise HarnessError('Uncertain write exists; evidence cannot be accepted.')
            self.charge(run_id)
            self.db.execute('UPDATE runs SET attempts=attempts+1 WHERE id=?', (run_id,))
            before = self.snapshot(r)
            checks = []
            for c in r['contract']['acceptance']:
                proof = {'id': c['id'], 'type': c['type'], 'path': c['path'], 'passed': False}
                try:
                    file = self.path(c['path'])
                    data = read_small(file)
                    proof['sha256'] = digest(data)
                    typ = c['type']
                    if typ == 'file_exists':
                        passed = True
                    elif typ == 'sha256':
                        passed = proof['sha256'] == c['expected']
                    elif typ == 'json_equals':
                        passed = encoded(json.loads(data)) == encoded(c['value'])
                    else:
                        passed = c['text'] in data.decode('utf-8')
                    proof['passed'] = passed
                    if not passed:
                        proof['reason'] = 'Acceptance condition did not match.'
                except (OSError, ValueError, UnicodeError) as exc:
                    proof['reason'] = str(exc)[:500]
                checks.append(proof)
            after = self.snapshot(r)
            stable = before == after
            success = stable and all(c['passed'] for c in checks)
            self.db.execute('UPDATE runs SET status=?,verified_snapshot=?,checks=? WHERE id=?',
                            ('verified' if success else 'active', after if success else None, json.dumps(checks), run_id))
            self.event(run_id, 'verification', {'passed': success, 'snapshot_stable': stable, 'checks': checks, 'snapshot': after})
            self.db.commit()
            return {'run': run_id, 'passed': success, 'snapshot_stable': stable, 'checks': checks}
        except Exception:
            self.db.rollback()
            raise

    def transition(self, run_id, action, reason=None):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            r = self.run(run_id)
            if action == 'stop':
                if r['status'] in {'complete', 'abandoned'}:
                    raise HarnessError('Terminal run cannot be stopped.')
                status = 'stopped'
                self.db.execute('UPDATE runs SET status=? WHERE id=?', (status, run_id))
            elif action == 'resume':
                if r['status'] != 'stopped':
                    raise HarnessError('Only stopped runs can be resumed.')
                self.budget({**r, 'status': 'active'})
                status = 'active'
                self.db.execute('UPDATE runs SET status=?,verified_snapshot=NULL,checks=NULL WHERE id=?', (status, run_id))
            elif action == 'abandon':
                if r['status'] in {'complete', 'abandoned'}:
                    raise HarnessError('Run is already terminal.')
                reason = text(reason, 'Reason')
                status = 'abandoned'
                self.db.execute('UPDATE runs SET status=?,finished=? WHERE id=?', (status, stamp(), run_id))
            elif action == 'finish':
                if r['status'] == 'complete':
                    if self.snapshot(r) != r['verified_snapshot']:
                        raise HarnessError('Completed evidence is historical; source files have changed.')
                    self.db.commit()
                    return {'run': run_id, 'status': 'complete', 'already_complete': True}
                self.budget(r)
                if (r['status'] != 'verified' or not r['checks'] or
                        not all(c['passed'] for c in r['checks'])):
                    raise HarnessError('Every acceptance check must pass before completion.')
                if self.db.execute("SELECT 1 FROM writes WHERE run=? AND status='pending'", (run_id,)).fetchone():
                    raise HarnessError('Uncertain write exists.')
                if self.snapshot(r) != r['verified_snapshot']:
                    raise HarnessError('Source files changed after verification; verify again.')
                status = 'complete'
                self.charge(run_id)
                self.db.execute('UPDATE runs SET status=?,finished=? WHERE id=?', (status, stamp(), run_id))
            else:
                raise HarnessError('Unknown transition.')
            self.event(run_id, action, {'status': status, **({'reason': reason} if reason else {})})
            self.db.commit()
            return {'run': run_id, 'status': status}
        except Exception:
            self.db.rollback()
            raise

    def receipt(self, run_id):
        r = self.show(run_id)
        lines = ['# Task receipt', '', 'Objective: ' + r['contract']['objective'],
                 'Status: ' + r['status'], 'Created: ' + r['created'],
                 'Evidence matches current scoped files: ' + str(r['evidence_current']).lower(),
                 '', '## Recorded changes', '']
        lines.extend('- ' + w['path'] + ' (' + w['status'] + ')' for w in r['writes'])
        if not r['writes']:
            lines.append('- No writes performed through this harness.')
        lines.extend(['', '## Acceptance evidence', ''])
        for c in r['checks'] or []:
            lines.append('- ' + c['id'] + ': ' + ('PASS' if c['passed'] else 'FAIL') +
                         ' — ' + c['path'] + ((' — ' + c['reason']) if c.get('reason') else ''))
        if not r['checks']:
            lines.append('- No current verification result.')
        lines.extend(['', '## Notes and decisions', ''])
        for e in r['events']:
            if e['kind'] in {'facts', 'decisions', 'progress', 'lessons'}:
                lines.append('- ' + e['kind'] + ': ' + e['detail']['text'])
        lines.extend(['', '## Limits', '',
                      f"- Actions: {r['actions']}/{r['contract']['budgets']['max_actions']}.",
                      f"- Verification attempts: {r['attempts']}/{r['contract']['budgets']['max_attempts']}.",
                      '- API calls and additional API spend through this harness: zero.',
                      '- Other app or agent usage is not measured or controlled here.',
                      '- Checks establish only declared predicates, not overall product correctness.',
                      '- No OS sandbox, network enforcement, independent reviewer, or unattended agent is provided by this CLI.',
                      '- Files changed outside this CLI are detected by scoped snapshots, but their authors/actions are not logged.', ''])
        return '\n'.join(lines)


def init_project(h):
    template = {'objective': 'Create a checked example result', 'scope': ['result.json'],
                'constraints': ['Keep work inside this project.'],
                'acceptance': [{'id': 'result', 'type': 'json_equals', 'path': 'result.json', 'value': {'ok': True}}],
                'budgets': DEFAULT_BUDGETS}
    files = {'PROJECT_MAP.md': '# Project map\n\n- Task contract: contract.example.json\n- Work product: result.json\n- Saved execution state: .agent-work/state.sqlite3\n\nReplace these entries with the real project locations before a substantial task.\n',
             'contract.example.json': json.dumps(template, indent=2) + '\n'}
    created = []
    for name, content in files.items():
        path = h.path(name)
        try:
            with path.open('x', encoding='utf-8') as stream:
                stream.write(content)
            created.append(name)
        except FileExistsError:
            pass
    return {'project': str(h.project), 'created': created, 'state': '.agent-work/state.sqlite3'}


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--project', type=Path, required=True)
    sub = p.add_subparsers(dest='command', required=True)
    sub.add_parser('init')
    sub.add_parser('list')
    s = sub.add_parser('start')
    s.add_argument('--contract', type=Path, required=True)
    for name in ['show', 'verify', 'stop', 'resume', 'finish', 'abandon', 'receipt', 'note', 'write']:
        child = sub.add_parser(name)
        child.add_argument('run')
        if name == 'abandon':
            child.add_argument('--reason', required=True)
        if name == 'note':
            child.add_argument('--kind', choices=['facts', 'decisions', 'progress', 'lessons'], required=True)
            child.add_argument('--text', required=True)
        if name == 'write':
            child.add_argument('--path', required=True)
            child.add_argument('--text-file', type=Path, required=True)
            child.add_argument('--key', required=True)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    h = None
    try:
        h = Harness(args.project)
        cmd = args.command
        if cmd == 'init':
            result = init_project(h)
        elif cmd == 'start':
            result = h.start(json.loads(read_small(args.contract)))
        elif cmd == 'list':
            result = [dict(r) for r in h.db.execute('SELECT id,status,created,actions,attempts FROM runs ORDER BY created,id')]
        elif cmd == 'show':
            result = h.show(args.run)
        elif cmd == 'note':
            result = h.note(args.run, args.kind, args.text)
        elif cmd == 'write':
            result = h.write(args.run, args.path, read_small(args.text_file), args.key)
        elif cmd == 'verify':
            result = h.verify(args.run)
        elif cmd == 'receipt':
            print(h.receipt(args.run))
            return 0
        else:
            result = h.transition(args.run, cmd, getattr(args, 'reason', None))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 2 if cmd == 'verify' and not result['passed'] else 0
    except (OSError, ValueError, sqlite3.Error, UnicodeError) as exc:
        print(json.dumps({'error': str(exc)}), file=sys.stderr)
        return 1
    finally:
        if h:
            h.close()


if __name__ == '__main__':
    sys.exit(main())
