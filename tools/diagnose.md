# Offline diagnostics

For a public example, follow the [quick start](../README.md). The remaining commands for skill installations require a separate trusted checkout. The command imports Python code and test fixtures from that copy. It needs the matching `references/retention.json` beside the scripts directory. Python's isolated mode excludes user packages and `PYTHONPATH`. The command ignores existing Python bytecode caches when importing the selected source. These settings do not sandbox untrusted code.

Run against the checkout with

```sh
/usr/bin/python3 -I -B tools/diagnose.py --scripts skill/scripts
```

To check a trusted installation, use

```sh
/usr/bin/python3 -I -B tools/diagnose.py --scripts "$HOME/.codex/skills/memory-consolidation-audit/scripts"
```

The command uses temporary databases, a synthetic usage record and in-memory text. It needs no runtime configuration, live database, guide, note or audit state.

- **Snapshot retry.** The fixture commits updates to the state, history and scheduler write-ahead logs just before the scheduler log copy. The diagnostic checks that each connection uses the expected scratch copy as its SQLite `main` file. It rejects a `main` file that points to the same file as any source database. A stable run reads three zeroes. One change forces a fresh capture that reads three ones and returns the same cost report. Each successful report must read usage exactly once. A second change must raise `database-snapshot-changed` before any usage query. The check also verifies scratch cleanup and compares protected fixture bytes immediately before each simulated write and after the report. Only the sidecars of the database being updated may change.
- **CLI wording.** The fixture accepts 12 names and checks 780 negative cases. These include 17 wording and evidence changes per name and four conflicts or repetitions for every ordered pair of names. The source reference comes from the selected retention rule. Each case requires an exact status. A valid instruction returns `present`, an absent note returns `unverified`, and a lost anchor returns `missing`. Other incomplete or conflicting cases require `ambiguous` for the full detector and `missing` for the simplified example marked `CLI_EXAMPLE = True`. Unexpected statuses fail the check.

Expect two passing checks and exit status 0. A failed or skipped check returns 1 with details on standard error. A missing target, a missing entry file, a dotted Python module stem, `__main__.py` or a package shadowing any local Python source in the flat scripts directory returns 2. To test the command itself, including failure reporting under `-O`, run

```sh
/usr/bin/python3 -I -B -m unittest discover -s tools -p test_diagnose.py
```
