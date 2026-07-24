# Security policy

## Reporting a vulnerability

Please do not disclose a vulnerability in a public issue. Report it privately
to the maintainer at `tim@thronescience.com` with the affected version, impact,
and a minimal reproduction. Do not attach raw `artifacts/runs/` directories:
they may contain full-display screenshots and absolute local paths.

You should receive an acknowledgement within seven days. Please allow time for
a fix before public disclosure.

## Supported versions

Security fixes are made on the `main` branch. There are no supported release
branches yet.

## Trust boundaries

Model downloads are pinned by commit and SHA-256 and checked against an ONNX
operator allowlist. The project does not distribute those model files. Run-log
dataset generation accepts only captures contained within the corresponding
run directory.
