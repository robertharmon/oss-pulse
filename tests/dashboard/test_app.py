"""Red integration tests for `dashboard/app.py`.

Streamlit ships `AppTest` for exactly this: run an app module
in-process, then interrogate the resulting widget tree. The stub
`trending_chart` raises `NotImplementedError` during render, which
Streamlit catches and surfaces on the AppTest fixture — so the
exception-free assertion fails red against the stub.
"""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

# Repo-root-relative path to the app. tests/dashboard/test_app.py
# → .../oss-pulse/dashboard/app.py.
_APP_PATH = Path(__file__).resolve().parent.parent.parent / "dashboard" / "app.py"


def test_app_renders_without_error() -> None:
    """Run the app end-to-end; no Python exceptions bubble up to Streamlit.

    The stub's NotImplementedError from `trending_chart` lands here as
    a non-empty `at.exception` list.
    """
    at = AppTest.from_file(str(_APP_PATH))
    at.run()

    assert list(at.exception) == []


def test_app_renders_sentinel_after_chart() -> None:
    at = AppTest.from_file(str(_APP_PATH))
    at.run()
    # The "Rendered N rows from the fixture." caption in app.py comes
    # AFTER st.plotly_chart, once per chart section. On this branch the
    # trending, language-share, and contributor-concentration charts
    # are implemented (first three captions fire) but the time-of-day
    # stub raises NotImplementedError before its caption is reached —
    # so only three "Rendered" captions are present and the `>= 4`
    # assertion fails red against the stub.
    rendered_count = sum(1 for c in at.main.caption if "Rendered" in str(c.value))
    assert rendered_count >= 4
