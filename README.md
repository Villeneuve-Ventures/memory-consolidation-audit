# Memory audit maintenance

Private review mirror. Only maintenance changes are exported. The audit
skill, operator scripts, local configuration, run evidence and original
Git history stay private. Project markers, checkout paths and job names
use examples. Do not deploy from this repository.

## Maintenance tools

- [Release and rollback](tools/release.md) explains how to check an installation and deploy a reviewed revision.
- [V2 launcher](launcher/README.md) covers the sanitized sources, offline rendering and comparison with the installed files. Keep the rendered profile outside Git.
- [Diagnostics](tools/diagnose.md) checks snapshot consistency and CLI guidance with synthetic data.

Run the standalone launcher tests on macOS with
`/usr/bin/python3 -IB -m unittest discover -s tools -p test_launcher.py`.
The release and diagnostic suites require the private skill fixtures.
Their integration checks run in a separate local checkout. The linked
deployment procedures describe that environment only.
