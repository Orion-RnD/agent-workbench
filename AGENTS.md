# Agent Workbench project

Start with README.md and docs/operations.md. Source is harness.py; tests are in tests/. Run tests with `python3 -m unittest discover -s tests -v` from this directory.

Use only standard-library Python. Keep the program local and provider-independent. Do not add arbitrary shell execution, API calls or unattended app control as incidental changes. The CLI is a reliability helper, not an OS sandbox or tamper-proof evidence system.

Keep CLI contracts, documented commands and tests consistent. Test behavior using temporary workspaces; do not mutate users' real projects during tests. Describe which checks ran and what they cannot establish.
