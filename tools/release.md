# Verify, install or roll back the local audit skill

Use one fresh process per command. Run these commands in the trusted, clean main checkout at `~/Documents/Example/memory-consolidation-audit`. Use macOS and the system Python in isolated mode. The tool operates on `~/.codex/skills/memory-consolidation-audit`. It does not install the V2 launcher or change schedules.

## Check the installed version

Set `current` to the full commit ID from the last verified installation. The command compares installed skill files with that revision. A tooling-only commit can have identical skill bytes. Private `references/runtime.json` must exist and stays outside Git.

```sh
/usr/bin/python3 -IB tools/release.py verify "$current"
```

## Preview a change

Use a reviewed and tested target on the same history. Both commits must be ancestors of the checked-out HEAD or HEAD itself. The tool supports only replacements of existing regular files. It rejects file-specific ACLs, ownership changes, additions, deletions, links, changed audit schedule identities and migrations of the four validator modules (audit_gate, source_snapshot, correction_queue and ledger_queue). These require a separately reviewed deployment procedure. The checkout and installation must share a volume that supports macOS atomic exchanges. Confirm that no writer or approved retry is pending and reserve a quiet window outside the scheduled audits. The locks coordinate participating tools only. This command checks the saved audit and repair records. It does not inspect live database jobs.

```sh
/usr/bin/python3 -IB tools/release.py preflight "$current" "$target"
```

The daily and weekly schedules are included automatically. To bind additional automation files, append `--peer "$id"` for each applicable automation UUID to both preflight and the selected operation. Check the reported action, exact commits and changed names. The plan digest binds the checkout, installed modes, runtime bytes and protected files. A plan does not grant approval. On drift, review the new inputs before making another plan.

## Apply an authorized plan

For a forward change, set `plan` to the digest from the matching preview.

```sh
/usr/bin/python3 -IB tools/release.py install "$current" "$target" --plan "$plan"
```

For rollback, use the installed revision as `current` and a reviewed earlier revision as `target`. Run preflight again. Use its rollback digest in the following command.

```sh
/usr/bin/python3 -IB tools/release.py rollback "$current" "$target" --plan "$plan"
```

Both operations save a verified copy of the prior tracked skill files in a private directory beside the checkout. The tool refuses inherited access control lists on the backup directory before writing skill data. Rollback reads pinned Git blobs. It never executes a saved plan.

File replacement preserves content from the selected revision and the installed permission bits. Custom extended attributes remain on the displaced inode. Use a separate procedure if the installation depends on them.

Each normal file replacement is atomic. The whole release is not. The recovery directory also keeps the displaced files in individual slots named after the files. The tool rechecks both the published and displaced files for identity, ownership, permissions and content before success. Later writes remain possible. Check each slot’s `exchange` file for late edits through open file descriptors before retiring the directory. A failed exchange can leave the proposed version there instead.

Recovery uses one atomic exchange per file. It checks that the installed file is still the tool’s publication and that the displaced file retains its identity, ownership, mode and ACL policy. A content edit on that original inode returns with it and triggers a conflict report. If permissions have changed, the tool refuses to publish the displaced file. This can leave the proposed version installed.

An exchange keeps the live name present but cannot condition the operation on file identity. A nonparticipating writer can still race the final check. A competing file can end up in the recovery slot. Keep the reported recovery directory, inspect each `exchange` file and the installation, and preserve concurrent edits. Do not force a retry on a mixed installation.

On success, record the commit, plan and result outside Git and verify the target.

```sh
/usr/bin/python3 -IB tools/release.py verify "$target"
/usr/bin/python3 -IB tools/diagnose.py --scripts "$HOME/.codex/skills/memory-consolidation-audit/scripts"
```
