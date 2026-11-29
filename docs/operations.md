# Operating the local toolkit

Run `./workbench` from the repo folder (or `python3 harness.py`). It needs Python 3.9 or newer; set `PYTHON` to make `./workbench` use a particular interpreter. No package install, API account or background process is required.

## Per-project workflow

```sh
workbench --project /absolute/project init
workbench --project /absolute/project start --contract /absolute/contract.json
workbench --project /absolute/project list
workbench --project /absolute/project show RUN
workbench --project /absolute/project note RUN --kind decisions --text 'Use the existing data format.'
workbench --project /absolute/project write RUN --path result.json --text-file /absolute/result-input.json --key write-result-v1
workbench --project /absolute/project verify RUN
workbench --project /absolute/project finish RUN
workbench --project /absolute/project receipt RUN
```

In these examples, `workbench` means `./workbench` in the repo folder (or its full path from anywhere else); nothing is added to your shell's PATH. Replace `RUN` with the ID returned by start. Use a canonical project path with no symlink ancestors (on macOS, `/var` is itself a symlink; resolve temporary paths first). Initialisation creates a map and example contract without overwriting existing files. Fill the map with actual project routes.

## Contract example

```json
{
  "objective": "Produce a valid result file",
  "scope": ["result.json"],
  "constraints": ["Keep the demonstration local"],
  "acceptance": [
    {"id": "result-content", "type": "json_equals", "path": "result.json", "value": {"ok": true}}
  ],
  "budgets": {"max_actions": 50, "max_seconds": 3600, "max_attempts": 3}
}
```

Supported predicates: `file_exists`; `sha256` with `expected`; `json_equals` with `value`; `text_contains` with `text`. These do not execute code. Use real project commands separately for unit tests, type checking, integration tests and browser flows, and retain their output as evidence. Do not turn a self-reported success file into the only acceptance test.

The contract is immutable for a run. Scope is a list of project-relative files or directories. Choose a useful bounded set; a broad directory may include too much irrelevant content. Budget limits apply to this CLI, not provider billing or every action taken by an AI outside it. The program does not enforce arbitrary prose constraints semantically.

## Stop and recovery

`stop RUN` prevents new work through the CLI. `resume RUN` restores a stopped run without resetting its spent budget. Neither command controls other tools or cancels a running terminal process.

If the task is superseded or its budget is exhausted, `abandon RUN --reason '...'` closes the local record honestly and permits a new contract. It retains the history and does not undo files or cancel remote work. A new contract needs a justified scope/budget decision, not an automatic reset to evade a limit. Only one unresolved run is allowed per project.

Writes use a stable unique key per intended change. Repeating an identical request is reconciled; changing the contents requires a new intended operation and key. If an interruption leaves an uncertain write, inspect the record and destination before continuing. Never defeat an uncertain-write guard by creating a fresh key. Sends to other apps or services are outside this tool and need their own records.

Verification records the scoped file snapshot. `finish` rejects changed files or missing/failing verification. Re-run checks after changes. A completed receipt is a record of the checked version; it does not prove files remain unchanged forever. External UI state and services require fresh checks outside the CLI.

Snapshot limits are 5,000 entries, 8 MiB per file and 128 MiB total. Generated directories `.git`, `.agent-work`, `.venv`, `node_modules` and `__pycache__`, and recognised credential paths, are omitted from recursive snapshots and cannot be declared directly as work/check paths. Check actual source files; do not rely on excluded dependencies as freshness evidence. `json_equals` uses canonical JSON equality, including value types.

## Security and rollback

The CLI has no purchase, message, deployment, credential or arbitrary-command operation. Its file gateway rejects traversal, symlinks, secret paths and paths outside the contract. It is not a sandbox against a malicious process with access to your computer. State is not tamper-proof, and checks cannot guarantee that a project contains no secrets.

Use Git or a deliberate backup for undoing edits; stopping a run does not roll back its files. Provider permissions and host approvals remain in force.

## Maintenance and measurements

Run `python3 -m unittest discover -s tests -v` after changing the core. Review events for failed verification, repeated attempts and unfinished work. Receipts support comparing acceptance and interventions; this version does not claim to meter provider tokens or money. Record known cost and review time explicitly if measuring them.

Add a new rule only to prevent a demonstrated failure. Recheck old workarounds when tools improve. Keep simple prompts and ordinary app operations outside the workflow. Maintenance is manual/task-driven, not a scheduled service.
