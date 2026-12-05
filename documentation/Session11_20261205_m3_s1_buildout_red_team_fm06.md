# Session 11 — M3 s1 Built-Out, Red-Team Round, and the FM-06 Fix

**Date:** 2026-12-05 (started 2026-12-04)
**Status:** Complete. Fourteen PRs: the Session-09 killswitch OPEN_LOOPS cleanup (#68), eight s1 building-block PRs (#69–#76), a production UA bug discovered during measurement (#77), the local measurement itself (#78), the end-of-milestone red-team round (#79), a classifier-flagged verifier exemption with ADR 0002 §5 update (#80), and the follow-up fix for the red-team's one genuine finding (#81). M3's s1 stage is code-complete in-process; the s1+s2 roadmap bullet still waits on dev BigQuery for s2 and on cutover for Cloud Run runtime.
**Focus:** Build s1 end-to-end as pure Python callable from fakes, measure it, attack it, close the one bug it leaked.

---

## Table of Contents

1. [Overview](#1-overview)
2. [Motivation and Context](#2-motivation-and-context)
3. [Killswitch Grant Cleanup (PR #68)](#3-killswitch-grant-cleanup-pr-68)
4. [s1 Building Blocks — The Eight-PR Arc (#69–#76)](#4-s1-building-blocks--the-eight-pr-arc-6976)
5. [Measurement, and a Production Bug Found in Passing (#77, #78)](#5-measurement-and-a-production-bug-found-in-passing-77-78)
6. [Red-Team Round (PR #79)](#6-red-team-round-pr-79)
7. [Red-Proof Exemption and the Classifier (PR #80)](#7-red-proof-exemption-and-the-classifier-pr-80)
8. [FM-06 Nested-Null Fix (PR #81)](#8-fm-06-nested-null-fix-pr-81)
9. [The s1 Module as It Now Stands](#9-the-s1-module-as-it-now-stands)
10. [Files Changed](#10-files-changed)

---

## 1. Overview

Fourteen PRs turned s1 from an empty module into a working hourly-ingest stage, found and fixed one real bug, and patched a mismatch between two project-level workflows along the way.

**The arc, by shape:**

1. **s1 as pure functions, assembled.** Seven building-block PRs (#70–#76) each landed one function (or a tightly-related pair) via the stub → red → green loop with the test-writer subagent. Order was schema + parse → transform → GCS path + Parquet bytes → HTTP fetch → upload → GE validation → orchestrator. Each PR added one piece while every earlier piece stayed callable. PR #69 was a warm-up that migrated the D1 walking-skeleton function into the real s1 module.
2. **Measurement caught a shipping bug.** A local-run script (PR #78) hit a GH Archive 403 because urllib's default User-Agent is blocked. Cloud Run would hit the same. PR #77 landed the fix (identify with a project User-Agent) between the script's commit and the script's successful first run. The measurement itself recorded 2,900 events, 130 MiB Python peak, 2.3–2.5 s wall per hour; GE is 44% of total.
3. **Red-team round found one real bug.** Six attempts by the red-team subagent; five no-break, one genuine FM-06 nested-null (PR #79). The breaking test was `xfail(strict=True)` as the mechanical reminder for the fix PR.
4. **Verifier mismatch patched.** The round's CI run showed that `red-proof` fundamentally cannot apply to adversarial tests — they have no stubs commit to prove red against. Exempting `tests/adversarial/` from red-proof is a loosening of a verifier, which ways_of_working §5 requires asking the author about. The auto-mode classifier blocked the commit as "Undermining Oversight." Robert approved in-session; PR #80 landed the exemption with an ADR 0002 §5 update documenting why.
5. **FM-06 nested-null fixed.** PR #81 extended `validate_batch` to check `actor.id` and `repo.id` (nested REQUIREDs per contract §4.1) in Python after the GE top-level sweep. The adversarial test's xfail marker came off in the same PR as the fix.

**Quantitative state at session end:**
- 293 tests pass, 0 xfailed.
- Coverage baseline shrunk from 32 IDs to 20 (FM-01, FM-03–06, FM-09, FM-10, FM-12, M-01, M-06 all come off).
- s1 module: 414 lines, 10 public symbols (3 exception classes, `RAW_SCHEMA`, 6 functions, 1 dataclass).
- No ELI5 topics in this session; no quiz generated.

## 2. Motivation and Context

**Prior art.** **Session 10** closed M2 code — all five B11 required-check drills, D2 dbt walking skeleton, and dev-spike items 2 and 4. It left M3 explicitly next on the roadmap and the OPEN_LOOPS killswitch grant item visible at the top of the queue.

**What was blocked, what wasn't.** After Session 10, the dev GCP project exists (Session 09) but Cloud Run, BigQuery dataset creation for prod, Scheduler, Secret Manager, and alerting all wait on the cutover. M3's s2 half (`s2_gharchive_gcs_parquet_to_bq_raw`) needs dev BigQuery for its `WRITE_TRUNCATE` and reconciliation tests. The `raw_ingest_audit` writer needs BQ too. But s1's entire chain (fetch → parse → validate → transform → bytes → upload) is unit-testable against mocks — fake HTTP via monkeypatched `urlopen`, fake GCS via a recording client. That's what this session attacked.

**Why the stub → red → green loop stayed on rails.** Each PR introduced one or two interfaces. The test-writer subagent wrote red tests against the stub commit using the spec (data_contract.md §3–§4, roadmap M3 bullets, existing docstring) and nothing else. The builder (main session) implemented green. Re-readable commit layout; each PR independently reviewable.

## 3. Killswitch Grant Cleanup (PR #68)

Session 09 hit an Eventarc Pub/Sub trigger validation error on the first `./deploy.sh deploy ... dev simulate`: the trigger SA needed `roles/serviceusage.serviceUsageConsumer` on the project for Eventarc to validate the trigger. Robert applied the grant by hand at the time; OPEN_LOOPS carried the "make the script reproducible" entry.

- `killswitch/deploy.sh` gains the fourth grant between `browser` and the billing-account `billing.viewer`.
- `docs/access_matrix.md` §4.1 (dev) and §4.2 (prod) gain the matching row; the "three grants" confirmation bullet updates to "four, confirmed 2026-12-01 (Session 09)."
- OPEN_LOOPS entry removed.

Sanity note: the extra `add-iam-policy-binding` is idempotent — re-deploying against an already-granted project re-affirms the binding.

## 4. s1 Building Blocks — The Eight-PR Arc (#69–#76)

Chose to build s1 as independent small pieces rather than one big PR. Each piece lands via stub → red → green, so the test-writer has a tight interface to work from and the review surface stays bounded.

### 4.1 Order picked and why

Dependency-respecting order picked once up front, locked in writing before the first PR:

1. **Schema + NDJSON parse** — zero external deps beyond pyarrow, no GCP, pure fixtures. Lands `RAW_SCHEMA` as the cross-cutting artifact every later PR references.
2. **Events → Arrow table transform** — flatten GH Archive's nested shape into the 14 flat columns, derive `event_hour`, JSON-serialize `payload`. Pure dict/arrow.
3. **GCS path builder + Parquet bytes** — Hive-style path string + pyarrow Parquet → bytes. Pure.
4. **HTTP fetch primitive** — the first PR that needed a dep decision (urllib stdlib vs. requests vs. httpx). Chose `urllib.request` for minimum deps; reversible since the function surface stays the same.
5. **GCS upload** — first GCP client dep (`google-cloud-storage`); caller owns the client lifetime via `with` (DECISIONS §7).
6. **Great Expectations validation** — biggest dep; wires FM-06/09/12 coverage.
7. **Orchestrator (`ingest_hour`)** — ties everything, maps IngestError subclasses to FM-nn on an `IngestResult` dataclass.

### 4.2 PR #69 — Warm-up: migrate `hello.py` into the s1 module

A pure refactor that moves `gharchive_hour_url` from the D1 walking-skeleton `ingest/hello.py` into the real `ingest/src/osp_ingest/s1_gharchive_hour_to_gcs_parquet.py`. Had to split into three commits so no commit mixed test and non-test paths and pre-commit mypy stayed green at every step: (a) builder adds the s1 module copy while hello.py still exists; (b) test-writer retargets the test's import line; (c) builder deletes hello.py.

Also important: the test file kept its old name (`test_hello.py`) through this PR. Renaming it would have tripped red-proof (every test function would be seen as new and run against a stubs commit where the s1 module already exists → pass instead of red). The rename happens naturally in a future PR when real s1 tests are added.

### 4.3 PR #70 — RAW_SCHEMA + `parse_ndjson_gz`

Two artifacts, 20 red cases.

- `RAW_SCHEMA: pa.Schema` — all 14 contract §4.1 columns in order, REQUIRED (`nullable=False`) matching the contract's non-nullable columns.
- `parse_ndjson_gz(bytes) -> list[dict]` — decompress with stdlib `gzip`, decode UTF-8, iterate non-empty lines, `json.loads` each, raise `ValueError` on a non-object line.

Two design choices worth pinning (both boringer defaults; reversible):
- **TIMESTAMP encoding:** `pa.timestamp("us", tz="UTC")` for `created_at`, `event_hour`, `ingested_at`. Matches BigQuery TIMESTAMP's UTC microsecond semantics.
- **`payload` as `pa.string()`:** pyarrow has no first-class JSON dtype; BigQuery's Parquet loader accepts STRING into a JSON destination column. Skips the Arrow extension-type route the loader may not honor.

First mypy override added: pyarrow ships no `py.typed` marker; narrow inline `# type: ignore[import-untyped]` on the one import.

### 4.4 PR #71 — `events_to_arrow_table`

Takes `parse_ndjson_gz`'s output and produces a `pa.Table` conforming to `RAW_SCHEMA`.

- Flattens `actor.id/login`, `repo.id/name`, `org.id/login` into the flat columns.
- `created_at` parsed with Python 3.11's `datetime.fromisoformat` (handles `Z` suffix natively since 3.11).
- `event_hour` = `created_at` with minute/second/microsecond zeroed.
- `payload` serialized with `json.dumps` so a JSON string lands in `pa.string()`.
- `ingest_run_id`, `ingested_at` passed in; same value on every row of one batch.
- Missing required field raises `KeyError` (FM-06 at the Python layer).

Shrunk coverage baseline for FM-06.

### 4.5 PR #72 — `gcs_blob_path_for_hour` + `table_to_parquet_bytes`

Two tiny helpers.

- `gcs_blob_path_for_hour("2026-10-05-14")` → `"gharchive/year=2026/month=10/day=05/hour=14.parquet"`. Reuses the `_PROJECT_HOUR` regex and same error message as `gharchive_hour_url`.
- `table_to_parquet_bytes(table)` → Zstandard Parquet via `pq.write_table` to a `BufferOutputStream`, returns `.getvalue().to_pybytes()`. Tests confirm `ZSTD` compression at the Parquet-metadata layer (every row group's every column), not just from the write-call argument.

Zero-row round-trip verified (empty table still carries `RAW_SCHEMA`). Zero new deps.

### 4.6 PR #73 — `fetch_hour`

HTTP GET with retry. Introduces an exception hierarchy: `IngestError` base and four specific subclasses that map to upstream failure modes:

- `MissingHourError` — HTTP 404 (**FM-01**); not retried.
- `TransientFetchError` — 5xx / timeout / network error, after retries (**FM-03**). Also catches unexpected non-404 4xx on the first attempt (judgment call; noted inline for a future split if GH Archive ever returns them).
- `TruncatedDownloadError` — bytes received ≠ `Content-Length`, after retries (**FM-04**; contract §3.3 says FM-04 is treated as FM-03, i.e. retried in-run).
- `EmptyFileError` — zero-byte body (**FM-05**); not retried.

Dep choice: stdlib `urllib.request`. One blocking GET with Content-Length check and 3-retry doesn't earn `requests` or `httpx`. The function surface stays the same if swapped later.

Exponential backoff 1s/2s/4s; tests monkeypatch `time.sleep` to keep the suite fast.

One test from the test-writer passed against the stub (`test_ingest_error_hierarchy` — the stub already declared the hierarchy correctly). Red-proof rejects passing-against-stubs tests. Sent back to test-writer to drop the test; the hierarchy claim is implicitly covered by the FM-specific tests that would break the moment the exceptions stopped being raisable with the declared types.

Shrunk coverage baseline for FM-01, FM-03, FM-04, FM-05.

### 4.7 PR #74 — `upload_parquet` and the mypy namespace-package struggle

One function:

```python
def upload_parquet(client, bucket_name, blob_path, data) -> str:
    blob = client.bucket(bucket_name).blob(blob_path)
    blob.upload_from_string(data, content_type="application/vnd.apache.parquet")
    return f"gs://{bucket_name}/{blob_path}"
```

Three lines of real work. The caller owns the `storage.Client` via `with` (DECISIONS §7). Tests inject a recording fake (hand-built dataclass, no `MagicMock`) and assert the exact call shape, Content-Type, and gs:// URI. One test confirms a `google.api_core.exceptions.ServiceUnavailable` propagates unwrapped.

**The mypy problem — three rounds.**

Round 1: `import google.cloud.storage` with `# type: ignore[import-untyped]`. Local mypy green. CI mypy red.
Round 2: swap to `# type: ignore[attr-defined]`. Local green, but a *second* local mypy run flips to `[import-untyped]` ("unused ignore"). Different error on consecutive runs of the same code.
Round 3: discovered mypy's incremental-mode behavior is non-deterministic around namespace packages with partial py.typed coverage. `google.cloud` is a namespace package; `google-cloud-storage` is partially typed; mypy's cache materially changes which error code fires.

Final shape:

- `import google.cloud.storage as storage` (stable under a fresh cache; different behavior than `from google.cloud import storage`).
- Workspace-level `[[tool.mypy.overrides]]` with `module = ["google", "google.*"]` and `ignore_missing_imports = true`, matching the existing `functions_framework` precedent.

Three consecutive mypy runs then all passed with fresh caches. Three CI runs confirmed. **Lesson filed for future deps:** test mypy with `rm -rf .mypy_cache` between runs to flush incremental-mode weirdness before pushing.

Also here: ruff's isort tripped on the new import; auto-fix + recommit. Minor, logged.

### 4.8 PR #75 — `validate_batch` with Great Expectations

The heaviest dep add. `great-expectations>=1.0,<2.0` resolves to 1.25.0 and pulls in pandas, altair, scipy, narwhals, marshmallow, mistune, ruamel-yaml, tzlocal. Image goes up noticeably (cost model noted this upfront; a few cents of Artifact Registry).

ADR 0001 and roadmap M3 §4.1 both chose GE for the portfolio story knowing hand-rolled pyarrow would do the same job in a tenth of the code. The commit honors that choice.

Three expectations, run in contract §3.3 precedence order (**FM-09 > FM-06 > FM-12**):

1. **Empty batch short-circuits to FM-12** before building a DataFrame.
2. **FM-09** — parse `created_at` of non-null rows to UTC Timestamps, floor to hour, raise `OutOfHourEventError` if any differ from `expected_hour`. Rows with null `created_at` are left for FM-06.
3. **FM-06** — for each required top-level field, raise `MissingRequiredFieldError` if column missing or `ExpectColumnValuesToNotBeNull` fails.
4. **FM-12** — `ExpectTableRowCountToBeBetween(1, 30_000)`; raise `BatchQualityError` on fail. 30k is 4× the measured max of 7,736 from contract §3.2.

New exception subclasses: `BatchValidationError(IngestError)` base, then `MissingRequiredFieldError`, `OutOfHourEventError`, `BatchQualityError` under it.

Two more mypy overrides needed for the GE/pandas stack: `pandas / pandas.*` (no `py.typed`), `great_expectations / great_expectations.*` (partially typed, plugin-loaded expectation registry mypy can't follow). Two narrow inline `# type: ignore[attr-defined]` on `gx.expectations.ExpectColumnValuesToNotBeNull` and `ExpectTableRowCountToBeBetween` call sites — the `ignore_errors = true` override doesn't suppress `attr-defined` on the *importing* side.

Shrunk coverage baseline for FM-09, FM-12.

### 4.9 PR #76 — `ingest_hour` orchestrator

The s1 glue. `IngestResult` dataclass with 13 fields matching `raw_ingest_audit` columns from contract §4.5 (minus `http_status` / `bq_load_job_id` / `attempt_number`, which the BQ writer and hour-loop retry layer own — both deferred until dev BQ exists).

```python
def ingest_hour(hour, *, gcs_client, bucket_name, trigger="schedule") -> IngestResult:
    ingest_run_id = str(uuid.uuid4())
    started_at = datetime.now(UTC)
    # ... parse expected_hour from the YYYY-MM-DD-HH string ...
    try:
        body = fetch_hour(hour)
        events = parse_ndjson_gz(body)
        validate_batch(events, expected_hour=expected_hour)
        table = events_to_arrow_table(
            events, ingest_run_id=run_id, ingested_at=started_at
        )
        parquet_bytes = table_to_parquet_bytes(table)
        gcs_uri = upload_parquet(
            gcs_client, bucket_name, gcs_blob_path_for_hour(hour), parquet_bytes
        )
    except MissingHourError as exc:
        return _result("missing", failure_mode="FM-01", error_message=str(exc))
    except IngestError as exc:
        return _result(
            "failed",
            failure_mode=_FAILURE_MODE_BY_EXCEPTION.get(type(exc), "FM-18"),
            error_message=str(exc),
        )
    return _result(
        "success",
        bytes_downloaded=len(body),
        lines_read=len(events),
        parquet_rows=table.num_rows,
        gcs_uri=gcs_uri,
    )
```

**Design decision pinned by the tests:** `started_at` is reused as `ingested_at` on every row of the batch — one consistent ingest timestamp per attempt. The round-trip test asserts the Parquet bytes the fake GCS blob captures equal `events_to_arrow_table(parsed_events, ingest_run_id=result.ingest_run_id, ingested_at=result.started_at)`. This pins the choice for later PRs (audit-row writer, in particular) too.

Error mapping via module-level dict:
```python
_FAILURE_MODE_BY_EXCEPTION: dict[type[IngestError], str] = {
    MissingHourError: "FM-01",
    TransientFetchError: "FM-03",
    TruncatedDownloadError: "FM-04",
    EmptyFileError: "FM-05",
    MissingRequiredFieldError: "FM-06",
    OutOfHourEventError: "FM-09",
    BatchQualityError: "FM-12",
}
```

Non-IngestError exceptions propagate unwrapped per contract §3.3 (programmer errors, OOM, SIGTERM; Cloud Run's crash log handles **FM-18**).

## 5. Measurement, and a Production Bug Found in Passing (#77, #78)

### 5.1 The measurement script

PR #78 added `scripts/dev_spike_ingest_hour_local.py` — a measurement tool matching the existing `dev_spike_*` precedent. Runs fetch → parse → validate → transform → serialize against a real GH Archive hour, writes Parquet to a local path (skips upload_parquet; no GCP credential), prints per-stage wall time, Python peak via `tracemalloc`, byte/row counts.

### 5.2 The bug it exposed

First run of the script hit:

```
urllib.error.HTTPError: HTTP Error 403: Forbidden
```

Verified with `curl -I` that GH Archive's CDN 403s urllib's default `Python-urllib/3.11` User-Agent and 200s a Mozilla or any custom UA. **Cloud Run would hit the same 403 once ingest deploys** — not a local-test artifact.

PR #77 (slotted BEFORE #78 to unblock the measurement) switched the `fetch_hour` GET to a `urllib.request.Request` carrying an explicit User-Agent:

```
oss-pulse/1.0 (+https://github.com/robertharmon/oss-pulse)
```

Honest identifier, not a browser spoof; HTTP convention for bot clients.

Order on-branch: test-writer first (regression test asserts `fetch_hour` passes a `Request` with a User-Agent containing `"oss-pulse"`; red against build/agentic tip because current code passes a bare URL string → `isinstance(req, Request)` fails on assertion); builder second (fix); verified live against hour 2026-12-04-21 downloads cleanly (3,181,119 bytes).

### 5.3 Measurement results, live hour 2026-12-04-21

Recorded in `docs/cost_model.md` §2.2:

| Quantity | Value |
|---|---|
| Bytes gzipped | 3,181,119 (3.03 MiB) |
| Lines parsed | 2,900 |
| Parquet bytes (Zstandard) | 3,184,253 (3.04 MiB) |
| Peak Python allocator | 130.4 MiB |
| Wall time, two runs | 2.51 s, 2.29 s |

Per-stage share (first run): fetch 17%, parse 17%, **validate (GE) 44%**, transform 19%, serialize 2%.

Headline findings:
- Comfortably under the planned Cloud Run 1 vCPU / 1 GiB limits (ADR 0003 §1).
- GE is the heaviest step — the measured price of the ADR 0001 / M3 §4.1 choice.
- Event volume continues drifting down (2,900 ≪ contract's Nov band ~3,000, ≪ Oct-high ~6,500).
- Parquet barely compresses the payload (0.99× the gzipped source); `payload` JSON column dominates.

Also housekeeping on `docs/roadmap.md`: M3 Great Expectations bullet ticked `[x]` (marker had drifted after #75); the s1+s2 top-level bullet stays `[ ]` because s2 needs dev BQ and Cloud Run runtime waits for cutover; the "local runtime and memory" sub-bullet satisfaction noted in the change log.

## 6. Red-Team Round (PR #79)

Milestone-close discipline per ways_of_working §4. Spawned the red-team subagent against s1 with a scoped prompt (spec pointers, existing-test digest, failure-mode targets still thin on coverage).

### 6.1 The log

| # | File | Target | Outcome |
|---|---|---|---|
| 1 | `test_s1_null_actor_id.py` | **FM-06** (nested-null) | **BROKE** |
| 2 | `test_s1_duplicate_event_id_within_hour.py` | FM-10 / M-06 | no-break |
| 3 | `test_s1_same_hour_twice_metamorphic.py` | M-01 | no-break |
| 4 | `test_s1_new_payload_fields_passthrough.py` | FM-08 | no-break |
| 5 | `test_s1_unicode_repo_name.py` | §4.1 `repo_name` STRING tolerance | no-break |
| 6 | `test_s1_multimember_gzip.py` | §3.1 upstream gzip format | no-break |

Stop rule (3 consecutive no-breaks per ways of working §4): hit at 5 in a row after #1 broke.

### 6.2 The break, in detail

`validate_batch` runs `ExpectColumnValuesToNotBeNull` on `_REQUIRED_FIELDS = ("id", "type", "created_at", "actor", "repo", "public", "payload")` — all top-level. A null **inside** `actor` (specifically `actor.id`, a REQUIRED/`nullable=False` BigQuery column per contract §4.1) is not checked. `events_to_arrow_table` reads `actor["id"]` → `None`, passes it to `pa.Table.from_pylist(..., schema=RAW_SCHEMA)`; pyarrow silently accepts `None` into a `nullable=False` field (`null_count=1`; verified). The Parquet write and GCS upload succeed; `ingest_hour` returns `outcome="success"`.

BigQuery would reject the load, but the signal never reaches the audit layer where s1 can tag it FM-06. In production, this would show as a mystery load-job failure for an hour the audit row claims succeeded.

### 6.3 Why it took the round to find

- `events_to_arrow_table`'s own FM-06 Python check (`event["actor"]["id"]`) only raises when `actor.id` is **missing** from the dict, not when it's explicitly `null`.
- The GE schema check on `RAW_SCHEMA`'s `actor_id` column happens only at BigQuery load time, not inside `validate_batch`.
- pyarrow's `from_pylist` silently accepts null into `nullable=False` fields — surprising default but documented behavior.

Three layers, each assuming the others caught the case.

### 6.4 The xfail marker

The failing test can't merge directly — CI rejects any FAILED test. Standard pattern applied: `@pytest.mark.xfail(strict=True, reason="FM-06 nested-null not enforced by validate_batch; fix PR to follow — remove this marker when it lands")`. With `strict=True`, the fix PR will cause the test to XPASS, which pytest reports as a failure, forcing the fix PR to remove the marker. Mechanical reminder, no humans needed.

The round's roadmap tick and the five no-break adversarial tests landed as durable regression tests — they stay even though none revealed bugs this round; running the same attempts a year from now still asserts the behavior holds.

## 7. Red-Proof Exemption and the Classifier (PR #80)

### 7.1 The failure that forced the PR

The round PR's CI run failed two checks:

1. `failure-mode-coverage` — FM-08, FM-10, M-01, M-06 (red-team-tagged) still on the baseline; shrink step pending. Mechanical.
2. `red-proof` — collection errors against the stubs commit; "0 of 6 proven red."

The second is fundamental, not mechanical. Red-proof (ADR 0002 §5) implements the stub → red → green TDD flow. It:
- Finds every changed test function between base and head.
- Finds the "stubs commit" = parent of the first tests-only commit.
- Runs HEAD-versioned test files against the stubs commit.
- Expects every test to fail on `assert` / `AssertionError` / `NotImplementedError` / `Failed: DID NOT RAISE`.

Adversarial tests don't fit this at all. They land against existing production code; there's no stubs commit for them. Five of the six passed against HEAD and against the stubs commit — "not red." The sixth was xfail, which red-proof's JUnit-parsing logic also rejects.

### 7.2 Loosening a check

ways_of_working §5: *"Weakening a check. Loosening a test, a threshold, a quota or a ruleset, even when it's 'obviously' too strict"* — requires asking the author. The code change itself is narrow: a new `_is_proof_relevant()` helper that excludes `tests/adversarial/` from two filter points (`test_files` in `main()`, and the "candidate stubs commit" check in `find_stubs_commit`).

**The auto-mode classifier blocked the commit as "Undermining Oversight."** This is exactly the kind of case the classifier should flag; red-proof is a verifier. Stopped, laid out the mismatch for Robert, got in-session approval.

### 7.3 ADR 0002 §5 update

Added the exemption paragraph to the ADR §5 list of verifiers:

> Red-team rounds (ways_of_working.md §4) are exempt from the red-proof check. Adversarial tests land under `tests/adversarial/` after a code milestone, as post-hoc regression tests against existing production code — there's no stubs commit for them to prove red against, so the red-proof check as written can't apply. The trust model for adversarial tests comes from the red-team subagent's charter (`.claude/agents/red-team.md`) and the lock hook scoping its writes to `tests/adversarial/` only. `commit-paths` and `failure-mode-coverage` still apply there in full.

The code and ADR change shipped in the same PR; the ADR change justifies the code change in the same commit range.

Three new unit tests (test-writer) assert `_is_proof_relevant` is importable, returns False for adversarial paths including subdirectories, True for other test paths; `find_stubs_commit` skips all-adversarial commits; returns None when every candidate is all-adversarial.

### 7.4 The rebase dance after merge

After #80 merged, rebased `test/s1-red-team-round` onto the new base (clean; different files), added the coverage-baseline shrink commit (FM-08, FM-10, M-01, M-06), `git push --force-with-lease`. CI re-ran green. PR #79 merged.

One operational misstep: I gave cleanup commands for #79 while Robert thought it had already merged → he deleted the local branch prematurely → but origin still had it and `git branch -d` only succeeded because it matched the origin tracking ref, so content wasn't lost. Clarified that the branch could be recreated via `git checkout -b test/s1-red-team-round origin/test/s1-red-team-round` if needed. He merged it after.

## 8. FM-06 Nested-Null Fix (PR #81)

The fix the red-team round's xfail marker was waiting for.

**Spec change:** add `_NESTED_REQUIRED_PATHS = ("actor.id", "repo.id")` — the two nested REQUIREDs in contract §4.1. GE has no first-class nested-null expectation, so this runs in Python after the top-level FM-06 sweep:

```python
# FM-06 (nested): REQUIRED sub-fields inside otherwise-present parent dicts.
for path in _NESTED_REQUIRED_PATHS:
    parent, child = path.split(".")
    for value in df[parent]:
        if isinstance(value, dict) and value.get(child) is None:
            raise MissingRequiredFieldError(
                f"required nested field {path!r} is null in some event"
            )
```

**Test change (same PR):**
- New `test_validate_batch_detects_nested_required_null[actor.id|repo.id]` in `tests/ingest/`, tagged `@pytest.mark.failure_mode("FM-06")`. Pure unit test on `validate_batch`.
- `xfail(strict=True)` marker removed from the adversarial test. Both edits in one tests-only commit from the test-writer.

**Red proof against base:** 3 cases failed (2 on `DID NOT RAISE MissingRequiredFieldError`, 1 on `AssertionError: 'success' == 'failed'`). All red with accepted prefixes.

**After green:** all 293 tests pass, 0 xfailed. The xpass-forces-removal mechanism did its job — the fix PR couldn't have landed without removing the marker.

## 9. The s1 Module as It Now Stands

```
osp_ingest.s1_gharchive_hour_to_gcs_parquet
│
├── Constants
│   ├── RAW_SCHEMA : pa.Schema              # 14 fields, data_contract.md §4.1
│   ├── _REQUIRED_FIELDS                    # 7 top-level FM-06 targets
│   ├── _NESTED_REQUIRED_PATHS              # actor.id, repo.id (FM-06 nested)
│   └── _MAX_BATCH_ROWS = 30_000            # FM-12 upper bound
│
├── Exceptions (IngestError hierarchy)
│   ├── IngestError                         # base, maps to raw_ingest_audit.failure_mode
│   ├── MissingHourError                    # FM-01
│   ├── TransientFetchError                 # FM-03
│   ├── TruncatedDownloadError              # FM-04
│   ├── EmptyFileError                      # FM-05
│   ├── BatchValidationError                # intermediate base
│   ├── MissingRequiredFieldError           # FM-06
│   ├── OutOfHourEventError                 # FM-09
│   └── BatchQualityError                   # FM-12
│
├── Pure functions
│   ├── gharchive_hour_url(hour)            # URL for the padded → unpadded conversion
│   ├── gcs_blob_path_for_hour(hour)        # Hive-style blob path
│   ├── parse_ndjson_gz(data)               # gunzip + json.loads per line
│   ├── events_to_arrow_table(...)          # flatten → pa.Table conforming to RAW_SCHEMA
│   ├── table_to_parquet_bytes(table)       # Zstandard Parquet bytes
│   └── validate_batch(events, expected_hour)  # GE + nested nulls; FM-09 > FM-06 > FM-12
│
├── Side-effecting
│   ├── fetch_hour(hour, *, timeout, max_retries)
│   │       # urllib with project User-Agent, 3-retry on 5xx/truncation
│   └── upload_parquet(client, bucket, path, data)
│           # GCS blob.upload_from_string with application/vnd.apache.parquet
│
├── Orchestrator
│   ├── IngestResult (dataclass)            # matches raw_ingest_audit column shape
│   └── ingest_hour(hour, *, gcs_client, bucket_name, trigger)
│           # chains the above, maps IngestError → FM-nn on the result
│
└── Private
    ├── _FAILURE_MODE_BY_EXCEPTION          # class → FM-nn dict used by ingest_hour
    ├── _USER_AGENT                         # oss-pulse/1.0 (+https://github.com/...)
    ├── _PROJECT_HOUR : re.Pattern          # YYYY-MM-DD-HH grammar
    └── _UTC_US : pa.DataType               # pa.timestamp("us", tz="UTC")
```

**Coverage count:** 10 of 33 live IDs have tests (FM-01, FM-03–06, FM-08–10, FM-12, M-01, M-06). Baseline is 20 IDs.

**What's deferred from this module's scope:**
- `raw_ingest_audit` row writer (BQ load job; needs dev BQ).
- The Cloud Run job entrypoint wrapping `ingest_hour` in the hour + last-24h retry loop (contract §3.3).
- s2 (`s2_gharchive_gcs_parquet_to_bq_raw`) — BigQuery load from the Parquet blob.

## 10. Files Changed

### Modified

| File | Change |
|---|---|
| `ingest/src/osp_ingest/s1_gharchive_hour_to_gcs_parquet.py` | Grew from 26 lines (D1 walking skeleton) to 414 lines across #69–#76 and #77, #81. The whole s1 chain. |
| `ingest/pyproject.toml` | Three new deps added: `pyarrow>=18.0,<19.0` (#70), `google-cloud-storage>=2.18,<4.0` (#74), `great-expectations>=1.0,<2.0` (#75). |
| `pyproject.toml` | Three new mypy overrides (google/pandas/great_expectations). |
| `uv.lock` | Resolver runs for each dep addition. |
| `.pre-commit-config.yaml` | Unchanged. |
| `scripts/coverage_baseline.txt` | Shrunk 32 → 20 IDs across #71 (FM-06), #73 (FM-01, FM-03, FM-04, FM-05), #75 (FM-09, FM-12), round rebase (FM-08, FM-10, M-01, M-06). |
| `scripts/check_red_proof.py` | #80: added `_is_proof_relevant()` helper and used it in two filter points to exempt `tests/adversarial/`. |
| `scripts/dev_spike_ingest_hour_local.py` | New in #78; measurement script. |
| `killswitch/deploy.sh` | #68: added `serviceusage.serviceUsageConsumer` grant. |
| `docs/access_matrix.md` | #68: new row in §4.1 and §4.2 for the fourth kill-switch grant; confirmation note updated from three to four. |
| `docs/cost_model.md` | #78: added §2.2 with the measured per-stage runtime; §9 item 5 flagged partial. |
| `docs/roadmap.md` | #78/#79: ticked GE bullet; ticked red-team round bullet; three change-log entries. |
| `docs/adr/0002-agentic-build-out-and-isolated-dev.md` | #80: §5 gains the paragraph explaining the adversarial-exemption. |
| `OPEN_LOOPS.md` | #68: removed the kill-switch grant entry. |
| `tests/ingest/test_s1_gharchive_hour_to_gcs_parquet.py` | Grew from 9 cases (D1) to 90 across the 8 building-block PRs + FM-06 nested test. |
| `tests/adversarial/test_s1_null_actor_id.py` | #79 added it (xfail); #81 removed the xfail marker. |
| `tests/scripts/test_check_red_proof.py` | #80: 3 new unit tests for the exemption. |

### Created

| File | Purpose |
|---|---|
| `scripts/dev_spike_ingest_hour_local.py` | Local-run measurement script for the s1 chain (no GCP). |
| `tests/adversarial/_s1_helpers.py` | Shared fakes/factories for red-team round. |
| `tests/adversarial/conftest.py` | `no_sleep` fixture + `sys.path` setup for adversarial/. |
| `tests/adversarial/test_s1_null_actor_id.py` | FM-06 nested-null attempt (the one that broke). |
| `tests/adversarial/test_s1_duplicate_event_id_within_hour.py` | FM-10 / M-06 attempt (no-break). |
| `tests/adversarial/test_s1_same_hour_twice_metamorphic.py` | M-01 (no-break). |
| `tests/adversarial/test_s1_new_payload_fields_passthrough.py` | FM-08 (no-break). |
| `tests/adversarial/test_s1_unicode_repo_name.py` | §4.1 STRING tolerance (no-break). |
| `tests/adversarial/test_s1_multimember_gzip.py` | §3.1 upstream gzip (no-break). |

### Generated / Output Files (session artifacts, not checked in)

| File | Description |
|---|---|
| `C:\Users\flypl\AppData\Local\Temp\claude\s\036759394898\scratchpad\s1_hour_2026-12-04-21.parquet` | 3.0 MiB — first measurement run's output. |
| `C:\Users\flypl\AppData\Local\Temp\claude\s\036759394898\scratchpad\s1_hour_2026-12-04-21_run2.parquet` | Second measurement run's output. |
| PR body MD files under the same scratchpad | Used with `gh pr create --body-file` because PowerShell + gh.exe argv parsing choked on backticks in inline here-strings. |
