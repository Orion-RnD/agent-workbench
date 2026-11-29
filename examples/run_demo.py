#!/usr/bin/env python3
"""Exercise the real CLI in a new disposable-style workspace; retain its receipt."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    runs = ROOT / 'examples' / 'runs'
    runs.mkdir(exist_ok=True)
    project = Path(tempfile.mkdtemp(prefix='demo-', dir=runs)).resolve()
    evidence = []

    def call(*args, expected=0):
        result = subprocess.run([sys.executable, str(ROOT / 'harness.py'), '--project', str(project), *args],
                                capture_output=True, text=True, timeout=20)
        evidence.append({'command': list(args), 'exit_code': result.returncode,
                         'stdout': result.stdout, 'stderr': result.stderr})
        if result.returncode != expected:
            raise RuntimeError(f'{args[0]} returned {result.returncode}, expected {expected}: {result.stderr}')
        return json.loads(result.stdout) if result.returncode == 0 and args[0] != 'receipt' else result.stdout

    call('init')
    contract = project / 'contract.example.json'
    run = call('start', '--contract', str(contract))['id']
    call('finish', run, expected=1)
    call('verify', run, expected=2)
    source = project / 'input.json'
    source.write_text('{"ok": true}\n')
    call('write', run, '--path', 'result.json', '--text-file', str(source), '--key', 'demo-result-v1')
    replay = call('write', run, '--path', 'result.json', '--text-file', str(source), '--key', 'demo-result-v1')
    assert replay['replayed'] is True
    call('stop', run)
    call('write', run, '--path', 'result.json', '--text-file', str(source), '--key', 'must-not-run', expected=1)
    call('resume', run)
    call('verify', run)
    (project / 'result.json').write_text('{"ok": false}\n')
    call('finish', run, expected=1)
    call('write', run, '--path', 'result.json', '--text-file', str(source), '--key', 'repair-result-v2')
    call('note', run, '--kind', 'lessons', '--text', 'An edit after verification requires fresh checks before completion.')
    call('verify', run)
    call('finish', run)
    receipt = call('receipt', run)
    state = call('show', run)
    assert state['status'] == 'complete' and state['evidence_current'] is True
    (project / 'receipt.md').write_text(receipt)
    (project / 'evidence.json').write_text(json.dumps(evidence, indent=2))
    summary = {'project': str(project), 'run': run, 'passed': True, 'receipt': str(project / 'receipt.md'),
               'checks': ['completion requires verification', 'missing artifact fails', 'idempotent write',
                          'stop prevents new writes', 'resume retains state', 'stale evidence blocks completion',
                          'repair then fresh verification permits completion'], 'cli_calls': len(evidence)}
    (ROOT / 'examples' / 'latest-demo.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
