# Studio first run, 2026-12-29

The first run of Oscar, the build agent, from the Studio workstation. It ran as the macOS user `oscaragent`, in a git worktree, on the branch `claude/docs/studio-first-run`.

Base commit: `9f04ab1134d47181b4dbd4eb7b03e00ac00892f0`, the tip of `origin/staging` after the fetch.

These are the main commands and their results. The two checks ran on the base commit, before any file changed.

| Command | Result |
|---|---|
| `git fetch origin` | Completed with no output. |
| `git switch --no-track -c claude/docs/studio-first-run origin/staging` | Switched to a new branch. |
| `git log -1` | Showed the base commit above. |
| `whoami` | `oscaragent` |
| `uv run ruff check .` | Built the environment on CPython 3.12.13 (178 packages), then `All checks passed!` |
| `uv run pytest -m "not local" -q` | `1100 passed, 88 deselected, 13 warnings in 45.00s` |

One combined read-only command, which listed the test files, the branch tips and the pytest settings, was refused by the permission rules, so the agent stopped and continued without it after Justin replied.

The 88 deselected tests carry the `local` marker. They did not run, and this record makes no claim about them. The dbt gates and the demo did not run either.

This file is part of the change it describes, so it cannot record its own commit, push or pull request. The pull request that adds it holds those results.
