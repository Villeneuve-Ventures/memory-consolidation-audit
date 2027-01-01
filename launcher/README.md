# Check the interactive V2 launcher

From the repository root on macOS, run the isolated tests. They use a temporary home, a pseudo-terminal and a fake CLI.

```sh
/usr/bin/python3 -B tools/test_launcher.py
```

Compare the installed launcher and profile with the templates. This command reads both files without launching Codex or repairing drift.

```sh
/usr/bin/python3 -B launcher/render.py --home "$HOME" --check
```

The check requires regular files at `~/.local/bin/codex-memory-v2` and `~/.codex/memory-v2.config.toml`. It compares exact bytes and modes `0700` and `0600`, respectively. Investigate any mismatch before deployment.

The launcher rejects ancestor Git, Mercurial and Sapling markers and ancestor instruction files. It also rejects ancestor `.codex` entries except the required `$HOME/.codex`. This blocks project configuration even when a custom marker selects the project root. To identify the earlier installation only, substitute `--check-original` for `--check`. This option never emits or installs the old launcher. This comparison removes only the ancestor check from the current template. It does not match arbitrary historical revisions. A match here means the ancestor check is absent. Use a standalone staging directory and verify its ancestors before using the older launcher.

Keep the installation, staging workspace and its ancestors stable through CLI startup. A replacement between validation and entry can redirect the session. The launcher's digest check cannot detect a profile replacement after that check and before Codex reads the profile.

## Preview the files offline

Use a canonical absolute home containing only ASCII letters, digits, slashes, underscores, periods and hyphens. The launcher embeds the path in unquoted zsh expressions.

Choose a new directory under a trusted private parent outside Git. The renderer refuses symlinks anywhere in the output path. On macOS, `mktemp` can return a path through `/var`. Use `pwd -P` to get the physical path of the new scratch directory.

```sh
scratch=$(mktemp -d) &&
  scratch=$(cd "$scratch" && pwd -P) &&
  /usr/bin/python3 -B launcher/render.py --home /Users/example --output-dir "$scratch/preview"
```

Keep the parent private and stable while rendering. The renderer writes both files in a random `.preview-*` directory under that parent. It checks the directory identities before and after publishing the completed preview with an exclusive rename. If another process creates the destination first, the renderer fails and leaves that destination alone.

After a failure, inspect the scratch directory for a hidden staging directory or a displaced preview. The renderer leaves these files in place to avoid deleting a replacement. Do not use files from a failed run.

The renderer pins the rendered profile's SHA-256 digest in the launcher. Review and test profile changes before any separately authorized installation. Keep rendered files private.

The launcher requires an interactive terminal and accepts no arguments. It starts a dedicated session. Enter the request yourself after startup.
