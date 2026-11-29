# Testing

Run the tests from the repo folder:

```sh
python3 -m unittest discover -s tests -v
```

There are 38 tests. They work only in temporary folders and need no network or AI provider.

| File | Tests | What it covers |
|---|---|---|
| `tests/test_harness.py` | 16 | Core behaviour, called from Python |
| `tests/test_acceptance.py` | 17 | Black-box checks through the real command line |
| `tests/test_security.py` | 5 | Protected folders spelt with different capital letters. This was a real bug on macOS, found and fixed on 2 November 2026 |

Between them they cover missing and failing checks, evidence going stale, paths outside the scope, `..` and symlinks, recognised secret files, repeated writes, recovery from an interrupted write, stop and resume, action and time limits, strict JSON value types, `init` leaving existing files alone, and readable receipts.

## The demo

`python3 examples/run_demo.py` is a separate walk-through of the real command line, 17 calls in all. It leaves its workspace in `examples/runs/` and a summary in `examples/latest-demo.json`. Both hold paths from your computer, so Git is set to ignore them.

## Where it has run

All 38 tests pass on macOS with Python 3.9.6, 3.12.14 and 3.15.2. On 3.15.2 you will also see two `ResourceWarning: unclosed database` messages. They come from two tests that leave their own database connection open (`tests/test_acceptance.py`, lines 180 and 192), and the run still passes.

It hasn't been run on Linux or Windows. On a case-sensitive disk, which is usual on Linux, `test_case_insensitive_git_alias_cannot_start_a_write_run` skips itself, so expect that skip there. Windows is unlikely to work, because the tool uses `os.fchmod` and opens folders to sync them to disk.

## What the tests can't prove

- They check the tool's own controls. They don't cover every possible task, or a hostile process changing files underneath it.
- The tool doesn't sandbox your computer or your other tools.
- File checks don't replace your project's own tests, or a person's review where one is needed.
- No cost, token or usage meter is built in. The tool makes no billable API calls.
