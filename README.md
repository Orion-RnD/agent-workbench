# Agent Workbench

A small command-line tool that won't mark a task complete until its checks pass.

An AI coding assistant can say "done" when the work is broken. With Agent Workbench you write down the goal, the files in play and the checks that must pass. The tool records the run, and it accepts "complete" only when every check passes on the files as they are now.

## What it does

- **Task contract.** A small JSON file: the objective, the files in scope, any constraints, the checks that must pass, and limits on actions, time and verification attempts.
- **Scoped writes.** Writes made through the tool stay inside that scope. It refuses `..`, symlinks and common secret-file names such as `.env` and `id_rsa`.
- **Safe retries.** Each write has a key, so repeating a request doesn't write twice. If a write is interrupted, other writes are refused until it is sorted out.
- **Evidence before "complete".** `verify` runs your checks and fingerprints the files in scope. `finish` is refused if a check failed or anything in scope has changed since.
- **Resume and receipts.** Runs are saved in SQLite inside your project (`.agent-work/`). You can stop, resume and print a receipt: what the tool wrote, which checks passed, your notes and the limits.

There are four kinds of check: `file_exists`, `sha256`, `json_equals` and `text_contains`. They read files and never run code, so run your own tests and builds as well.

## What it is not

- **Not a sandbox or a security boundary.** It only controls what goes through its own commands.
- **Not a judge of your checks.** A passing file check doesn't prove an app works. Weak checks give weak proof.

## Requirements

- Python 3.9 or newer. It uses only the standard library: nothing to install, no API key, and no network or model calls.
- Tested on macOS only. It hasn't been run on Linux, and Windows is unlikely to work.

## Try it

From the repo folder:

```sh
python3 examples/run_demo.py
```

The demo makes 17 calls to the real tool in a new folder under `examples/runs/`. Along the way it tries to finish too early, tries to write while the run is stopped, and changes a checked file before finishing. The tool says no each time. The summary at the end shows `"passed": true`.

## Use it on a project

These commands make a practice project in your home folder:

```sh
mkdir -p ~/workbench-demo
./workbench --project ~/workbench-demo init
./workbench --project ~/workbench-demo start --contract ~/workbench-demo/contract.example.json
```

`start` prints the new run. Copy its `id` (it begins with `run_`) and put it in place of `RUN`:

```sh
echo '{"ok": true}' > ~/workbench-demo/input.json
./workbench --project ~/workbench-demo write RUN --path result.json --text-file ~/workbench-demo/input.json --key first-write
./workbench --project ~/workbench-demo verify RUN
./workbench --project ~/workbench-demo finish RUN
./workbench --project ~/workbench-demo receipt RUN
```

`./workbench` uses the `python3` on your PATH. To use another one, put `PYTHON=/path/to/python3` in front of the command. A project folder's path must not pass through a symlink (on macOS, `/tmp` and `/var` are symlinks).

## Run the tests

```sh
python3 -m unittest discover -s tests -v
```

There are 38 of them.

## Working with AI assistants

It was made for building with AI coding assistants: you describe the result, the assistant writes the contract and runs these commands, and the tool holds it to the checks. You can also use it by hand. `AGENTS.md` and `CLAUDE.md` hold notes for assistants working on this repo.

## More

- [Operations](docs/operations.md): commands, checks, recovery and maintenance.
- [Testing](docs/testing.md): what the tests cover and what they can't prove.
- [Guide mapping](docs/guide-mapping.md): which of the article's ideas are in here, and where each one stops.

## Credit

Source: Lunar's [Harness Engineering guide](https://x.com/LunarResearcher/status/2096570562625655088) ("Harness Engineering: The Complete Guide to Building AI Agents That Don't Fall Apart"), read in full on 2 November 2026. This is our implementation of its principles, not a software package supplied or endorsed by the author.

## How it was made

The code was written with AI coding agents. No outside person or firm has audited it.

## Licence

MIT. See [LICENSE](LICENSE).
