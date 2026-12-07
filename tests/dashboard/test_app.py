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


def test_app_renders_trending_chart_element() -> None:
    """The rendered page contains a plotly chart element.

    Against the stub, `trending_chart` raises `NotImplementedError`
    before `st.plotly_chart` is reached, so `at.main.plotly_chart` is
    empty and the assertion fails red.
    """
    at = AppTest.from_file(str(_APP_PATH))
    at.run()

    # AppTest's Block proxies element lookups dynamically; mypy can't see
    # `plotly_chart` as an attribute even though it resolves at runtime.
    assert len(at.main.plotly_chart) >= 1  # type: ignore[attr-defined]
