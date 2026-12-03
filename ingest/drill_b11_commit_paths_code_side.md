# DRILL (M2 B11) — commit-paths (code-side marker)

This file lives under `ingest/`, which is a non-test path. The
drill commit also adds a sibling file under `tests/`;
`scripts/check_commit_paths.py` must fail with a `mixes test paths`
error. PR is never merged.
