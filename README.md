# Memory consolidation audit

This repository contains the macOS tools we use to maintain a local memory audit.
The audit checks whether guidance survives consolidation and traces corrections
back to evidence. The tools here help answer three questions when that process
needs repair.

| Question | Tool | What you can test here |
| --- | --- | --- |
| Can I open a V2 session without sending a prompt? | [Launcher](launcher/README.md) | Render a profile and start a fake CLI in a temporary home. |
| What happens if the database changes during a snapshot? | [Diagnostics](tools/diagnose.md) | Simulate concurrent writes, check retry behavior and test how the command reports failures. |
| Can I recover from an interrupted update? | [Release and rollback](tools/release.md) | Replace files in a temporary installation and check that recovery preserves concurrent edits. |

The public repository contains maintenance tools and synthetic examples.
The audit engine, real retention rules, sessions, memory files and deployment
settings stay private. You can run the tests without a service account or an
installed audit. Do not deploy from this checkout.

## Run the tests on macOS

Install the Xcode Command Line Tools if you need Git or the system Python.
Run these commands from the repository root.

```sh
/bin/zsh -fn launcher/codex-memory-v2.in
/usr/bin/python3 -IB tools/run_tests.py
```

A successful run ends with `OK` and exits with status zero. The runner fails
if any suite is empty or a test is skipped. The tests use macOS file exchanges,
access control lists and a pseudo-terminal. Linux cannot run the full suite.

To try one diagnostic without a live installation, run the following command.

```sh
/usr/bin/python3 -IB tools/diagnose.py --scripts tools/fixtures/diagnose/scripts
```

Expect two passing checks. The fixtures exercise the diagnostic command with
temporary SQLite databases and example text. They cannot establish whether a
real correction landed or whether the private audit rules are correct.

## What runs on GitHub

[Maintenance CI](.github/workflows/ci.yml) runs on pull requests to `main`
and pushes to `main`. Standard Linux runners check Python syntax, lint,
inline links to local files, the public file list and Git history for secrets.
A standard macOS runner checks zsh syntax and runs the same tests as above.
The jobs have read-only repository access and require no private fixtures.

## Before you push

Use invented examples for every fixture. Keep rendered profiles, databases,
transcripts, run logs and personal paths out of commits. A hosted scan runs
after publication, so review the staged diff locally first.

```sh
git diff --cached
python3 -IB tools/check_public.py
```

The file check compares the Git index with the explicit paths in
[`.gitignore`](.gitignore). Use file links without section fragments.
Add a path only after you review its contents.
For a local history scan, run `gitleaks git --redact` with Gitleaks installed.
