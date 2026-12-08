"""Chain assembly: merge s1 + s2 outcomes into one ``raw_ingest_audit`` row.

s1 (``ingest_hour``) and s2 (``load_hour``) each produce their own result
type. A single ingest attempt is both of them in sequence, and the audit
table captures the pair as one row per attempt (data_contract.md §4.5).

This module owns the pure logic that threads them together:

- When s1 fails, s2 never runs — the audit row carries s1's outcome.
- When s1 succeeds but s2 fails (FM-13 / FM-14), the audit row reports
  **the s2 failure** (outcome, failure_mode, error_message) with s1's
  I/O metadata (bytes_downloaded, lines_read, parquet_rows, gcs_uri)
  preserved. The attempt as a whole is a failure, but we keep enough
  context to debug which stage broke.
- When both succeed, the audit row is a straight success with s2's
  ``rows_loaded`` and ``bq_load_job_id`` filled in.

The chain orchestrator (calls s1, then s2, then writes the audit row via
a BQ load job) lands in a later PR once dev BigQuery is reachable — it's
a thin wrapper over this module and the BQ writer Protocol that doesn't
exist yet.

Spec:
- data_contract.md §3.3 (retry/alert rule — availability vs content)
- data_contract.md §4.5 (``raw_ingest_audit`` columns)
- data_contract.md §4.6 FM-13 / FM-14 (s2 failure modes)
"""

from __future__ import annotations

from dataclasses import replace

from osp_ingest.raw_ingest_audit import (
    AuditRow,
    build_audit_row,
    compute_attempt_number,
)
from osp_ingest.s1_gharchive_hour_to_gcs_parquet import IngestResult
from osp_ingest.s2_gharchive_gcs_parquet_to_bq_raw import S2Result


def merge_s1_s2(
    s1_result: IngestResult,
    s2_result: S2Result | None,
) -> IngestResult:
    """Return the ``IngestResult`` to feed into ``build_audit_row``.

    Rules:
    - ``s2_result is None`` -> s2 never ran (either s1 failed, or the
      caller is building an audit row for an s1-only attempt). Return
      ``s1_result`` unchanged.
    - ``s2_result.outcome == 'success'`` -> both stages succeeded.
      Return ``s1_result`` unchanged (s2's job id and row count are
      threaded in via ``build_audit_row``'s kwargs, not through the
      ``IngestResult``).
    - ``s2_result.outcome == 'failed'`` -> s2 failed despite s1 success.
      Return ``s1_result`` with ``outcome``, ``failure_mode``, and
      ``error_message`` overridden from ``s2_result``. s1's I/O
      metadata (``bytes_downloaded``, ``lines_read``, ``parquet_rows``,
      ``gcs_uri``) is preserved so the audit row shows which stage
      broke the chain.

    Pure w.r.t. everything — frozen dataclasses only, no I/O.
    """
    if s2_result is None or s2_result.outcome == "success":
        return s1_result
    return replace(
        s1_result,
        outcome=s2_result.outcome,
        failure_mode=s2_result.failure_mode,
        error_message=s2_result.error_message,
    )


def assemble_audit_row(
    s1_result: IngestResult,
    s2_result: S2Result | None,
    *,
    prior_attempts: list[AuditRow],
    http_status: int | None = None,
) -> AuditRow:
    """Build the full ``AuditRow`` for one ingest attempt.

    Threads the three pure functions in order:
    1. ``merge_s1_s2(s1_result, s2_result)`` -> effective ``IngestResult``
       with the right outcome / failure_mode.
    2. ``compute_attempt_number(prior_attempts, trigger=...)`` ->
       ``attempt_number`` for the retry/alert rule (§3.3).
    3. ``build_audit_row(merged, attempt_number=..., rows_loaded=...,
       bq_load_job_id=..., http_status=...)`` -> the final ``AuditRow``.

    ``prior_attempts`` is the list of prior audit rows for the same
    ``event_hour``. The caller fetches them via ``tabledata.list`` (free)
    at integration time; this function stays pure.

    ``rows_loaded`` and ``bq_load_job_id`` come from ``s2_result`` when
    s2 ran (success or FM-14; ``None`` on FM-13 since the load call was
    pre-refused); ``None`` when s2 never ran at all.

    ``http_status`` is the last HTTP code ingest observed from GH
    Archive. s1 doesn't thread it through ``IngestResult`` today — the
    caller passes it through here so the audit row's ``http_status``
    field (data_contract.md §4.5) can be populated at integration.

    Spec: data_contract.md §4.5 (``raw_ingest_audit`` grain + column
    semantics), §4.6 FM-13 / FM-14 (s2 overrides when s1 succeeds).
    """
    merged = merge_s1_s2(s1_result, s2_result)
    attempt_number = compute_attempt_number(prior_attempts, trigger=s1_result.trigger)
    rows_loaded = s2_result.rows_loaded if s2_result is not None else None
    bq_load_job_id = s2_result.bq_load_job_id if s2_result is not None else None
    return build_audit_row(
        merged,
        attempt_number=attempt_number,
        rows_loaded=rows_loaded,
        bq_load_job_id=bq_load_job_id,
        http_status=http_status,
    )


__all__ = ["assemble_audit_row", "merge_s1_s2"]
