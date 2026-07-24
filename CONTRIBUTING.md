# Contributing

Thank you for helping improve Thaumcraft Automator.

## Development setup

Use Python 3.12 and `uv`:

```bash
uv sync --locked --all-extras --python 3.12
uv run pytest
```

The default test run does not download model weights. Model-backed replay tests
run when the pinned models are already present in the normal cache directory.
Set `THAUM_AUTO_TEST_MODELS` to that directory and
`THAUM_AUTO_TEST_MINECRAFT` to a compatible `.minecraft` directory to exercise
the complete replay suite explicitly.

Before opening a pull request, run:

```bash
uv lock --check
uv run pytest
git diff --check
```

Keep changes focused and add regression coverage for behavior changes.

## Privacy and third-party material

Do not commit raw run artifacts, model weights, credentials, personal paths, or
screenshots containing unrelated applications or notifications. New gameplay
fixtures must be necessary for testing and must not contain private information.

Do not add third-party code, data, model files, or media unless its provenance
and license are documented in `NOTICE.md`.
