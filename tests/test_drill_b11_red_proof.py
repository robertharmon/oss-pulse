"""DRILL (M2 B11): planted bad input for the `red-proof` CI check.

This test always passes, so it never fails red against the stubs
commit. scripts/check_red_proof.py must flag it as 'not red against
the stubs'. PR is never merged.
"""


def test_drill_b11_red_proof_always_passes() -> None:
    assert True
