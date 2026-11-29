# Mapping the guide to this project

Source: [Lunar, Harness Engineering](https://x.com/LunarResearcher/status/2096570562625655088), read in full on 2 November 2026. The article supplies design guidance, not an installer or mandatory vendor stack. The following is a deliberately small local implementation.

| Guide topic | Implementation | Boundary |
|---|---|---|
| Model versus agent | Your existing AI assistant plus this tool | No replacement model or daemon |
| Task contract | Validated, immutable JSON per run | User intent determines scope; external instructions cannot expand it |
| Context map | PROJECT_MAP.md in initialised workspaces | Agent fills in actual project routes; no indiscriminate file scanning |
| Tool gateway | Typed local operations and scoped file writes | Applies to this CLI only |
| Reasoning, execution, history | Agent, CLI, SQLite record kept separate | No claim that external tools are intercepted |
| Durable state | Facts, decisions, progress and lessons per run | Operational state, not personal memory |
| Evidence before completion | Typed acceptance checks and freshness check | Project tests and visual checks remain separate |
| Independent verification | Working habit, not in the code: a fresh AI reviewer session for substantial or consequential work | Review complements deterministic tests |
| Policy outside prompts | Path restrictions, unsupported operations refused, budgets | Host permissions still govern other tools |
| Recovery | Recorded write intent, idempotency and bounded attempts | Sends to other services are outside this tool |
| Rules as infrastructure | Regression tests for the implemented invariants | New checks should follow real failures |
| Run observability | Durable event history and run timing | Does not collect other apps' histories or provider token usage |
| Change receipt | Per-run outcome, evidence, notes and limitations | Technical checks are not a promise of general correctness |
| Learning from failures | Lessons plus targeted new regression tests | Changes are deliberate, not autonomous self-rewriting |
| Harness decay | Maintenance review described in operations | No scheduled background maintenance added |
| Minimum viable layers | Contract, map, actions, state, evidence, recovery | Add complexity only for observed needs |
| Reusable specification | Contract example and CLI | Contracts tailored per project; no companion assistant skill is included |
| Outcome measurement | Completed runs, failed checks and retry events are inspectable | Provider cost and human-review time require explicit recording |
| Lightweight tasks | Working habit, not in the code: skip the tool for routine questions and small actions | No ledger ceremony for every prompt |

No purchases, new API credentials, broad permission changes, public deployments or always-on process are needed for this implementation.
