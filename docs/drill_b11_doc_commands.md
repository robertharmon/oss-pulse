# DRILL (M2 B11) — doc-commands

Planted bad input for the `doc-commands` CI job
(`scripts/run_doc_commands.py`). The fenced block below is tagged
`bash run`, which the runner executes with `bash -euo pipefail`. It
exits non-zero, so the job must fail. This PR is never merged.

```bash run
exit 1
```
