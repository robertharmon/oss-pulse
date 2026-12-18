"""Red tests for ``scripts.check_dashboard_queries`` (B11 M6).

Pins the dashboard mart query dry-run verifier:

1. ``build_queries`` reconstructs the SQL that
   ``BigQueryDashboardData.load_mart`` would send for each of the four
   marts in ``KNOWN_MARTS``. Snapshot marts bake in a fixed
   ``as_of_date`` literal; non-snapshot marts get a plain
   ``SELECT *``.
2. ``check_no_current_date`` flags any query string containing
   ``CURRENT_DATE`` (case-insensitive) - the cost-model standing rule
   is that the snapshot date is a Python literal, never a SQL function.
3. ``dry_run_queries`` runs each query through
   ``google.cloud.bigquery`` with ``dry_run=True`` and
   ``use_query_cache=False``, returning a violation message for any
   query that fails to validate.
4. ``main`` reads ``OSP_DEV_PROJECT`` + ``OSP_DEV_DATASET`` (exits 2
   if either is missing), runs both checks, and prints violations to
   stderr before returning 1 / 0.

Tests fail against the stub with ``NotImplementedError`` (red per
``check_red_proof._RED_PREFIXES``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from scripts import check_dashboard_queries as scanner


def _call(fn: Callable[..., Any], *args: Any) -> Any:
    """Call ``fn`` with args; fall back to no-arg if the signature hasn't
    been widened yet. Lets the stub's ``NotImplementedError`` surface
    (red) while the post-implementation signature receives test inputs.
    """
    try:
        return fn(*args)
    except TypeError as exc:
        if "positional argument" not in str(exc):
            raise
        return fn()


# ---------------------------------------------------------------------------
# build_queries
# ---------------------------------------------------------------------------


KNOWN_MARTS_EXPECTED = {
    "mart_trending_repos",
    "mart_language_share",
    "mart_contributor_concentration",
    "mart_time_of_day_activity",
}
SNAPSHOT_MARTS_EXPECTED = {
    "mart_trending_repos",
    "mart_contributor_concentration",
}
NON_SNAPSHOT_MARTS_EXPECTED = {
    "mart_language_share",
    "mart_time_of_day_activity",
}


def test_build_queries_returns_all_known_marts() -> None:
    """Pin: one entry per mart in ``KNOWN_MARTS``."""
    result = _call(scanner.build_queries, "proj", "ds")
    assert set(result.keys()) == KNOWN_MARTS_EXPECTED


def test_build_queries_snapshot_marts_have_fixed_as_of_date_literal() -> None:
    """Pin: snapshot marts bake in ``DATE('2099-11-10')`` from
    ``_default_as_of_date()``. The literal must be present verbatim."""
    result = _call(scanner.build_queries, "proj", "ds")
    for mart in SNAPSHOT_MARTS_EXPECTED:
        sql = result[mart]
        assert "WHERE as_of_date = DATE('2099-11-10')" in sql, (
            f"{mart} missing the snapshot literal: {sql!r}"
        )


def test_build_queries_non_snapshot_marts_have_no_where_clause() -> None:
    """Pin: non-snapshot marts (``mart_language_share``,
    ``mart_time_of_day_activity``) are plain ``SELECT *`` with no
    ``WHERE`` filter. ``mart_time_of_day_activity`` has no
    ``as_of_date`` column (contract §5.6: 30-day trailing window
    anchored at build-time via the ``mart_as_of_date`` dbt var)."""
    result = _call(scanner.build_queries, "proj", "ds")
    for mart in NON_SNAPSHOT_MARTS_EXPECTED:
        sql = result[mart]
        assert "WHERE" not in sql.upper(), (
            f"{mart} unexpectedly has a WHERE clause: {sql!r}"
        )


def test_build_queries_quotes_fully_qualified_table() -> None:
    """Pin: each query references the mart as ``\\`project.dataset.mart\\```."""
    result = _call(scanner.build_queries, "my-proj", "my_ds")
    for mart, sql in result.items():
        assert f"`my-proj.my_ds.{mart}`" in sql, (
            f"{mart} missing fully-qualified identifier: {sql!r}"
        )


def test_build_queries_all_start_with_select_star_from() -> None:
    """Pin: every query is a ``SELECT * FROM ...`` shape."""
    result = _call(scanner.build_queries, "proj", "ds")
    for mart, sql in result.items():
        assert sql.startswith("SELECT * FROM"), (
            f"{mart} does not start with SELECT * FROM: {sql!r}"
        )


# ---------------------------------------------------------------------------
# check_no_current_date
# ---------------------------------------------------------------------------


def test_check_no_current_date_empty_when_clean() -> None:
    """Pin: no violations when no query mentions CURRENT_DATE."""
    queries = {
        "mart_a": "SELECT * FROM `p.d.mart_a` WHERE as_of_date = DATE('2099-11-10')",
        "mart_b": "SELECT * FROM `p.d.mart_b`",
    }
    assert _call(scanner.check_no_current_date, queries) == []


def test_check_no_current_date_flags_uppercase() -> None:
    """Pin: ``CURRENT_DATE()`` (uppercase) is a violation."""
    queries = {"mart_a": "SELECT * FROM `p.d.mart_a` WHERE d = CURRENT_DATE()"}
    violations = _call(scanner.check_no_current_date, queries)
    assert violations != []
    assert any("mart_a" in v for v in violations)


def test_check_no_current_date_flags_lowercase() -> None:
    """Pin: ``current_date()`` (lowercase) is a violation (case-insensitive)."""
    queries = {"mart_b": "select * from `p.d.mart_b` where d = current_date()"}
    violations = _call(scanner.check_no_current_date, queries)
    assert violations != []
    assert any("mart_b" in v for v in violations)


def test_check_no_current_date_flags_mixed_case() -> None:
    """Pin: ``Current_Date`` (mixed case) is a violation."""
    queries = {"mart_c": "SELECT * FROM `p.d.mart_c` WHERE d = Current_Date"}
    violations = _call(scanner.check_no_current_date, queries)
    assert violations != []
    assert any("mart_c" in v for v in violations)


def test_check_no_current_date_message_names_offending_mart() -> None:
    """Pin: violation message identifies the offending mart so the
    operator can find it."""
    queries = {
        "mart_clean": "SELECT 1",
        "mart_bad": "SELECT * FROM `p.d.mart_bad` WHERE d = CURRENT_DATE()",
    }
    violations = _call(scanner.check_no_current_date, queries)
    assert violations != []
    joined = "\n".join(violations)
    assert "mart_bad" in joined


# ---------------------------------------------------------------------------
# dry_run_queries
# ---------------------------------------------------------------------------


def _red_dry_run() -> None:
    """Call the real (unpatched) ``dry_run_queries`` so the stub's
    ``NotImplementedError`` propagates and makes the test red. After
    implementation lands, the ``bigquery.Client`` constructor is
    patched here so the no-op empty-dict call doesn't reach real BQ
    (the impl may build a Client even for an empty queries dict).
    """
    with patch("scripts.check_dashboard_queries.bigquery.Client", create=True):
        _call(scanner.dry_run_queries, "proj", {})


def test_dry_run_calls_bigquery_with_dry_run_true_per_mart() -> None:
    """Pin: each query is sent via ``bigquery.Client().query(...)`` with
    ``job_config.dry_run=True`` and ``job_config.use_query_cache=False``."""
    _red_dry_run()
    with patch(
        "scripts.check_dashboard_queries.bigquery.Client", create=True
    ) as mock_client_cls:
        client = mock_client_cls.return_value.__enter__.return_value
        queries = {"mart_a": "SELECT 1", "mart_b": "SELECT 2"}
        result = scanner.dry_run_queries("proj", queries)
    assert result == []
    assert client.query.call_count == 2
    for call in client.query.call_args_list:
        job_config = call.kwargs.get("job_config")
        if job_config is None and len(call.args) >= 2:
            job_config = call.args[1]
        assert job_config is not None, f"no job_config in call: {call!r}"
        assert job_config.dry_run is True
        assert job_config.use_query_cache is False


def test_dry_run_returns_empty_when_all_queries_succeed() -> None:
    """Pin: no violations when every dry-run call returns cleanly."""
    _red_dry_run()
    with patch("scripts.check_dashboard_queries.bigquery.Client", create=True):
        result = scanner.dry_run_queries(
            "proj", {"mart_a": "SELECT 1", "mart_b": "SELECT 2"}
        )
    assert result == []


def test_dry_run_flags_bad_request_with_mart_and_error_text() -> None:
    """Pin: a BadRequest from ``.query()`` produces a violation naming
    both the mart and the error message."""
    _red_dry_run()
    from google.api_core import exceptions as gapi_exc

    with patch(
        "scripts.check_dashboard_queries.bigquery.Client", create=True
    ) as mock_client_cls:
        client = mock_client_cls.return_value.__enter__.return_value

        def _query(sql: str, **kwargs: Any) -> MagicMock:
            if "mart_bad" in sql:
                raise gapi_exc.BadRequest("Unknown column foo")  # type: ignore[no-untyped-call]
            return MagicMock()

        client.query.side_effect = _query
        result = scanner.dry_run_queries(
            "proj",
            {
                "mart_good": "SELECT 1 FROM `p.d.mart_good`",
                "mart_bad": "SELECT bogus FROM `p.d.mart_bad`",
            },
        )
    assert result != []
    joined = "\n".join(result)
    assert "mart_bad" in joined
    assert "Unknown column foo" in joined


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def _red_proof_main() -> None:
    """Call the stubbed ``build_queries`` directly so the stub's
    ``NotImplementedError`` propagates and makes the test red. Once
    implementation lands, this call returns a dict and the test moves
    on to assert main's behavior through the patches below.
    """
    _call(scanner.build_queries, "p", "d")


ENV_BOTH = {"OSP_DEV_PROJECT": "my-proj", "OSP_DEV_DATASET": "my_ds"}


def test_main_returns_2_when_project_env_missing() -> None:
    """Pin: missing ``OSP_DEV_PROJECT`` -> exit 2."""
    _red_proof_main()
    with patch.dict("os.environ", {"OSP_DEV_DATASET": "my_ds"}, clear=True):
        rc = scanner.main()
    assert rc == 2


def test_main_returns_2_when_dataset_env_missing() -> None:
    """Pin: missing ``OSP_DEV_DATASET`` -> exit 2."""
    _red_proof_main()
    with patch.dict("os.environ", {"OSP_DEV_PROJECT": "my-proj"}, clear=True):
        rc = scanner.main()
    assert rc == 2


def test_main_returns_0_when_both_checks_clean(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Pin: both env vars set and both checks return ``[]`` -> exit 0,
    nothing on stderr."""
    _red_proof_main()
    with (
        patch.dict("os.environ", ENV_BOTH, clear=True),
        patch.object(scanner, "build_queries", return_value={"mart_a": "SELECT 1"}),
        patch.object(scanner, "check_no_current_date", return_value=[]),
        patch.object(scanner, "dry_run_queries", return_value=[]),
    ):
        rc = scanner.main()
    assert rc == 0
    assert capsys.readouterr().err == ""


def test_main_returns_1_and_prints_when_current_date_check_fails(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Pin: a CURRENT_DATE violation yields exit 1 and the message is
    printed to stderr."""
    _red_proof_main()
    with (
        patch.dict("os.environ", ENV_BOTH, clear=True),
        patch.object(scanner, "build_queries", return_value={"mart_a": "SELECT 1"}),
        patch.object(
            scanner, "check_no_current_date", return_value=["mart_a: CURRENT_DATE"]
        ),
        patch.object(scanner, "dry_run_queries", return_value=[]),
    ):
        rc = scanner.main()
    assert rc == 1
    assert "mart_a: CURRENT_DATE" in capsys.readouterr().err


def test_main_returns_1_and_prints_when_dry_run_check_fails(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Pin: a dry-run violation yields exit 1 and the message is
    printed to stderr."""
    _red_proof_main()
    with (
        patch.dict("os.environ", ENV_BOTH, clear=True),
        patch.object(scanner, "build_queries", return_value={"mart_a": "SELECT 1"}),
        patch.object(scanner, "check_no_current_date", return_value=[]),
        patch.object(
            scanner, "dry_run_queries", return_value=["mart_a: bad reference"]
        ),
    ):
        rc = scanner.main()
    assert rc == 1
    assert "mart_a: bad reference" in capsys.readouterr().err
