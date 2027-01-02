# Codex Memory Guard

[![Maintenance CI](https://github.com/Villeneuve-Ventures/codex-memory-guard/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Villeneuve-Ventures/codex-memory-guard/actions/workflows/ci.yml)
![Python 3](https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white)
![macOS](https://img.shields.io/badge/platform-macOS-24292F?logo=apple&logoColor=white)

**Privacy-first tools for maintaining Codex memory integrity on macOS.**

Test how a local memory audit handles changing databases, missing guidance,
and interrupted updates. The examples use temporary databases, invented
notes, and a fake CLI. You can run them without personal conversations,
memory files, or production credentials.

## What you can test

| Question | Tool | What you can test here |
| --- | --- | --- |
| Can I open a V2 session without sending a prompt? | [Launcher](launcher/README.md) | Render a profile and start a fake CLI in a temporary home. |
| What happens if the database changes during a snapshot? | [Diagnostics](tools/diagnose.md) | Simulate concurrent writes, check retry behavior and test how the command reports failures. |
| Can I recover from an interrupted update? | [Release and rollback](tools/release.md) | Replace files in a temporary installation and check that recovery preserves concurrent edits. |

## How the tools fit together

In a private installation, Codex consolidates notes into a memory guide.
The audit checks the resulting guide against the evidence. A correction
stays open until the guide contains the corrected guidance.

```mermaid
flowchart LR
    subgraph Local["Private installation"]
        Notes["Source notes"] --> Writer["Codex consolidation"]
        Writer --> Guide["Memory guide"]
        Guide --> Audit["Retention checks"]
        Notes --> Audit
    end
    Launcher["V2 launcher"] -->|Interactive staging| Notes
    Release["Release and rollback"] -->|Maintains| Audit
    Fixtures["Synthetic examples"] --> Diagnostics["Offline diagnostics"]
```

| Public repository | Kept private |
| --- | --- |
| Launcher templates and renderer | Installed profiles and local settings |
| Diagnostic commands and synthetic fixtures | Audit engine, retention rules, and run evidence |
| Release and rollback tools | Deployment inputs, backups, and live memory |

The commands below exercise the public examples. The installation procedures
in the linked guides require a separate trusted checkout. **Do not deploy
from this repository.**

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

### Add a test module

Put new `unittest` cases in a top-level `tools/test_*.py` file with a valid
Python module name. Use synthetic data. Review the file, add its exact path
to [`.gitignore`](.gitignore) and stage both files. Stage edits to existing
test modules too. The runner compares test sources with the Git index before
loading them. Run the commands above and check the output for your new cases.

CI uses the same runner. The original public-file, launcher, release and
diagnostic suites remain required. Additional modules run automatically.
Each module must define its own cases. The runner compares planned test IDs
with actual starts, including how often each test runs. Import shared helpers
instead of importing test classes into another suite. If you use a
`load_tests` hook, return standard `unittest.TestSuite` instances at every
level. The runner rejects custom suite classes and execution overrides
because they can bypass class and module fixtures.

The runner loads verified test bytes from the index. It excludes nested
fixtures and untracked files from discovery and rejects links or shadowing
packages. Tests still execute code. Use a trusted checkout and disposable data.

### Run the offline diagnostics

To run just the offline diagnostics, use the included fixtures.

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
