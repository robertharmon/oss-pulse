"""Claude Code PreToolUse hook: who may write (and read) which paths (backlog B11).

Reads:  the hook's JSON on stdin (tool_name, tool_input, agent_id, agent_type).
        `agent_id` is present only for subagents; the main session is the
        builder (docs/ways_of_working.md §1).
Writes: a `permissionDecision: deny` JSON on stdout when a call breaks the
        rules below; nothing otherwise (the normal permission flow applies).

Rules (file tools only; Bash isn't parsed, and CI's commit-paths and
red-proof checks are the backstop):
- Test paths can be written only by the test-writer, and by the red-team
  under its three adversarial surfaces (below). The builder and every
  other agent can't.
- The test-writer writes nothing but test paths.
- The red-team writes only adversarial attempts: tests/adversarial/
  (pytest), dbt/tests/ (singular dbt tests for reconciliation-under-
  corruption attempts), and dbt/models/**/_unit_tests.yml (paired
  unit-test metamorphic / edge-case attempts). Never a model SQL, a
  normal unit test outside those paths, or an integration test.
- The reviewer writes nothing.
- The spec-reconstructor writes only under build/spec_reconstruction/, and
  can't read docs/ or documentation/, so it never sees the contract.
"""

import json
import os
import posixpath
import re
import sys
from typing import Any

from scripts.check_commit_paths import is_test_path

WRITE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
READ_TOOLS = frozenset({"Read", "Grep", "Glob", "NotebookRead"})
_HIDDEN_FROM_SPEC_RECONSTRUCTOR = ("docs/", "documentation/")
_RED_TEAM_PREFIXES = ("tests/adversarial/", "dbt/tests/")
# `dbt/models/<folder>/_unit_tests.yml` — one unit-test file per model
# folder. Matches at any depth under dbt/models/ for forward-compat.
_RED_TEAM_UNIT_TESTS = re.compile(r"^dbt/models/[^/]+/_unit_tests\.yml$")


def _relative(path: str, project_dir: str) -> str | None:
    """`path` relative to the project with forward slashes, or None if outside it.

    `..` segments are resolved first, so `ingest/../tests/x.py` is a test path.
    The project root itself is ``"."``.
    """
    root = posixpath.normpath(project_dir.replace("\\", "/"))
    path = path.replace("\\", "/")
    is_absolute = path.startswith("/") or (len(path) > 1 and path[1] == ":")
    full = posixpath.normpath(path if is_absolute else f"{root}/{path}")
    if full.lower() == root.lower():
        return "."
    if full.lower().startswith(root.lower() + "/"):
        return full[len(root) + 1 :]
    return None


def _check_write(rel: str, who: str) -> str | None:
    if who == "reviewer":
        return f"The reviewer writes nothing; it tried {rel}."
    if who == "spec-reconstructor":
        if rel.startswith("build/spec_reconstruction/"):
            return None
        return (
            f"The spec-reconstructor writes only build/spec_reconstruction/; not {rel}."
        )
    if who == "test-writer":
        if is_test_path(rel):
            return None
        return f"The test-writer writes only test paths; {rel} isn't one."
    if who == "red-team":
        if rel.startswith(_RED_TEAM_PREFIXES):
            return None
        if _RED_TEAM_UNIT_TESTS.match(rel):
            return None
        return (
            "The red-team writes only tests/adversarial/, dbt/tests/, or "
            f"dbt/models/*/_unit_tests.yml; not {rel}."
        )
    if is_test_path(rel):
        return (
            f"{rel} is a test path. Only the test-writer subagent writes tests "
            "(docs/ways_of_working.md §3.1). If a test is wrong, ask in QUESTIONS.md."
        )
    return None


def _check_spec_reconstructor_read(
    tool_name: str, tool_input: dict[str, Any], root: str
) -> str | None:
    if tool_name == "Grep" and not tool_input.get("path"):
        return "The spec-reconstructor must give Grep a path outside docs/."
    candidates = [tool_input.get(key) for key in ("file_path", "notebook_path", "path")]
    if tool_name == "Glob":
        candidates.append(tool_input.get("pattern"))
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        rel = _relative(candidate, root)
        if rel is None:
            continue
        # A search rooted at the project includes docs/ too.
        searches_root = rel == "." and tool_name in {"Grep", "Glob"}
        if searches_root or (rel + "/").startswith(_HIDDEN_FROM_SPEC_RECONSTRUCTOR):
            return "The spec-reconstructor works from code only; docs/ is off limits."
    return None


def decide(
    tool_name: str,
    tool_input: dict[str, Any],
    agent_type: str | None,
    is_subagent: bool,
    project_dir: str,
) -> str | None:
    """The reason to deny this call, or None to let it through."""
    # Only agent_id marks a subagent; agent_type alone can be the main
    # session's --agent name, and the main session is always the builder.
    who = (agent_type or "") if is_subagent else "builder"
    if tool_name in WRITE_TOOLS:
        path = tool_input.get("file_path") or tool_input.get("notebook_path")
        if not isinstance(path, str):
            return None
        rel = _relative(path, project_dir)
        return None if rel is None else _check_write(rel, who)
    if tool_name in READ_TOOLS and who == "spec-reconstructor":
        return _check_spec_reconstructor_read(tool_name, tool_input, project_dir)
    return None


def main() -> int:
    event = json.load(sys.stdin)
    project_dir = (
        os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()
    )
    reason = decide(
        event.get("tool_name", ""),
        event.get("tool_input") or {},
        event.get("agent_type"),
        bool(event.get("agent_id")),
        project_dir,
    )
    if reason is not None:
        decision = {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
        print(json.dumps({"hookSpecificOutput": decision}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
