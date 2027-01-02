# Codex Memory Guard threat model

Protect private inputs from publication, keep the user in control of staging,
and preserve the evidence needed to recover from a failed update. The public
examples exercise these properties with temporary data. The private audit
engine and the service that consolidates memory are outside this repository.

## Where trust changes

| Boundary | What could go wrong | What to verify |
| --- | --- | --- |
| Contributor changes enter [CI](../.github/workflows/ci.yml) | A fixture reads personal data or a workflow exposes credentials. | Use synthetic data, read-only repository permissions and no persisted checkout credentials. Verify action revisions and downloaded tool digests before execution. |
| Templates become a [launcher](../launcher/README.md) | A linked parent redirects output, a project changes settings, or startup submits a request. | Publish previews exclusively, reject unexpected project controls, verify the profile digest and require an interactive terminal with no arguments. |
| A script directory supplies [diagnostics](../tools/diagnose.md) | A shadow module runs, a live database supplies a result, or a skipped test looks successful. | Use a trusted target. Check import origins, the identity of each SQLite main file, retry behavior and completion of both checks. |
| Git revisions become [installed files](../tools/release.md) | A stale plan replaces newer work or recovery destroys another writer's changes. | Bind the plan to the revisions and protected state. Recheck the installation under locks. Verify the displaced and published files, including ownership and permissions. Preserve conflicting copies for inspection. |

## Limits that affect review

- One PR can change the workflow, allowlist, checker and tests together.
  A passing run can hide a removed privacy check or missing test coverage.
  Use the [review rules](../AGENTS.md) to check what still runs.
- The [public file check](../tools/check_public.py) checks staged paths and
  selected content properties. A permitted file can still contain private
  data. Review the staged diff before publication. Hosted scanning runs later.
- A trusted operator controls the local CLI, templates and installation.
  Keep parent directories stable through preview and launch. A digest check
  cannot prevent a later file swap. Isolated Python still executes selected
  scripts, so use only trusted code with real data.
- A file exchange is atomic for one file. A release can stop between files,
  and other writers may ignore locks. Preserve recovery evidence and report
  partial restoration. Never infer success from a backup directory alone.

## Using this model

Update this file when an input, privilege or recovery guarantee changes.
For [Security Review](https://learn.chatgpt.com/docs/security/security-review),
select `docs/threat-model.md` as the repository threat model in the review
settings. Committing this file alone does not select it. Use the
[security policy](../SECURITY.md) for disclosure.
