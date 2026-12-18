# `terraform test` invariants for the oss-pulse module. Runs offline:
# `mock_provider` blocks replace both aliased `google` providers so no
# credentials, no API calls, no network. Asserts invariants from already-
# locked specs (ADR 0007 Discord alerting, cost_model § 10, RUNBOOK § 2)
# — not reality. A failing assert here means the module's alerting
# pipeline drifted from the spec, not that the cloud did.
#
# Every run block uses `command = plan`: all invariants below read
# user-set attributes on the four prod-only resources (`google_pubsub_topic`,
# `google_logging_metric`, `google_monitoring_notification_channel`,
# `google_monitoring_alert_policy`), none of which cross a resource
# dependency edge. The `notification_channel.labels["topic"]` and
# `alert_policy.notification_channels` cross-refs both go through
# computed `.id` attributes; they're deferred to a follow-up with
# `command = apply` + per-resource mocks. No `mock_resource` block
# needed for the asserts kept here.

# --- Inputs ---------------------------------------------------------------
# Placeholder strings only. Real project IDs never land in tests.

variables {
  dev_project_id     = "oss-pulse-dev-test"
  prod_project_id    = "oss-pulse-prod-test"
  region             = "us-central1"
  author_email       = "test@example.invalid"
  billing_account_id = "000000-000000-000000"
}

# --- Mocks ----------------------------------------------------------------
# Mock both aliased providers. `mock_data` on `google_project` pins the
# `.number` the module's `locals.prod_project_number` reads, so plan
# resolves without hitting the Cloud Resource Manager API.

mock_provider "google" {
  alias = "dev"

  mock_data "google_project" {
    defaults = {
      number     = "111111111111"
      project_id = "oss-pulse-dev-test"
    }
  }
}

mock_provider "google" {
  alias = "prod"

  mock_data "google_project" {
    defaults = {
      number     = "222222222222"
      project_id = "oss-pulse-prod-test"
    }
  }
}

# --- Invariant 1: Pub/Sub topic shape -------------------------------------
# The alerts topic is the connection point between the notification channel
# and the router function (ADR 0007). Downstream channels and IAM reference
# it by `.id`, but the human-readable `.name` is what the deploy scripts
# and Console UI pivot on. `component = "alerting"` is the cost attribution
# key for billing-export breakdowns (cost_model § 10).

run "alerts_topic_name_and_component_label" {
  command = plan

  assert {
    condition     = google_pubsub_topic.alerts.name == "osp-alerts"
    error_message = "alerts.name must be \"osp-alerts\" — alerting.tf hardcoded; channels reference by .id."
  }

  assert {
    condition     = google_pubsub_topic.alerts.labels["component"] == "alerting"
    error_message = "alerts.labels[\"component\"] must be \"alerting\" — cost_model § 10."
  }
}

# --- Invariant 2: Log-based metric identity and filter --------------------
# The metric name is the string the alert policy's threshold filter has to
# reference verbatim (`metric.type="logging.googleapis.com/user/osp/job_error_count"`)
# — a typo on either side silently detaches the policy from the metric.
# The filter's three substrings are checked individually (not as a single
# equality) because the multi-line heredoc shape is fragile. The regex
# substring is the security-relevant check: it scopes this metric to just
# the three prod jobs, and widening it (e.g. dropping the `-prod` suffix)
# would pull in non-prod ERROR logs.

run "job_error_count_metric_identity_and_filter" {
  command = plan

  assert {
    condition     = google_logging_metric.job_error_count.name == "osp/job_error_count"
    error_message = "job_error_count.name must be \"osp/job_error_count\" — alert policy filter references it verbatim."
  }

  assert {
    condition     = strcontains(google_logging_metric.job_error_count.filter, "resource.type=\"cloud_run_job\"")
    error_message = "job_error_count.filter must scope to resource.type=\"cloud_run_job\" — other subsystems have their own policies."
  }

  assert {
    condition     = strcontains(google_logging_metric.job_error_count.filter, "severity>=ERROR")
    error_message = "job_error_count.filter must threshold on severity>=ERROR — RUNBOOK § 2 severity classification."
  }

  assert {
    condition     = strcontains(google_logging_metric.job_error_count.filter, "resource.labels.job_name=~\"^osp-(ingest|dbt|language)-prod$\"")
    error_message = "job_error_count.filter must scope job_name to the three prod jobs — widening pulls in non-prod ERRORs (ADR 0007)."
  }
}

# --- Invariant 3: Log-based metric descriptor shape -----------------------
# `metric_descriptor` is a set-shaped block under the google v6 schema;
# `one()` unwraps the single block (and errors if more than one is ever
# added, which would itself be a spec drift worth catching). DELTA +
# INT64 + unit="1" is the standard count-metric shape an alert policy
# can threshold on; anything else (e.g. GAUGE, DOUBLE) breaks the
# threshold condition's aggregation semantics.

run "job_error_count_metric_descriptor_shape" {
  command = plan

  assert {
    condition     = one(google_logging_metric.job_error_count.metric_descriptor).metric_kind == "DELTA"
    error_message = "job_error_count.metric_descriptor.metric_kind must be \"DELTA\" — count metric for alert policy threshold."
  }

  assert {
    condition     = one(google_logging_metric.job_error_count.metric_descriptor).value_type == "INT64"
    error_message = "job_error_count.metric_descriptor.value_type must be \"INT64\" — count metric for alert policy threshold."
  }

  assert {
    condition     = one(google_logging_metric.job_error_count.metric_descriptor).unit == "1"
    error_message = "job_error_count.metric_descriptor.unit must be \"1\" — count metric convention."
  }
}

# --- Invariant 4: Notification channel type and purpose -------------------
# ADR 0007 pivots the alerting pipeline on a Pub/Sub channel (not email
# or SMS) so a router function can reshape payloads for Discord. Drift
# to any other `type` breaks the whole chain silently.
# ("labels.topic cross-ref via computed .id; deferred to follow-up with
# command = apply")

run "notification_channel_type_is_pubsub" {
  command = plan

  assert {
    condition     = google_monitoring_notification_channel.pubsub_to_router.type == "pubsub"
    error_message = "pubsub_to_router.type must be \"pubsub\" — ADR 0007 Pub/Sub router pivot."
  }
}

# --- Invariant 5: Alert policy combiner and documentation shape ----------
# `combiner = "OR"` is a single-condition policy (the OR is over just one
# condition); GCP requires it even when there's nothing to combine. The
# documentation block is set-shaped under the google v6 schema; `one()`
# unwraps. `mime_type = "text/markdown"` is the format Discord renders
# usefully once the router function passes it through.
# ("notification_channels cross-ref via computed .id; deferred to follow-up
# with command = apply")

run "alert_policy_combiner_and_documentation_shape" {
  command = plan

  assert {
    condition     = google_monitoring_alert_policy.job_errors.combiner == "OR"
    error_message = "job_errors.combiner must be \"OR\" — single-condition policy; required by GCP."
  }

  assert {
    condition     = one(google_monitoring_alert_policy.job_errors.documentation).mime_type == "text/markdown"
    error_message = "job_errors.documentation.mime_type must be \"text/markdown\" — Discord-renderable via router."
  }
}

# --- Invariant 6: Alert policy threshold condition ------------------------
# The threshold condition is the critical one — anything other than `GT 0`
# over `0s` would silently mis-fire (COMPARISON_LT never fires; threshold
# > 1 misses single-ERROR events; duration > 0s batches and delays).
# `conditions` is set-shaped and `condition_threshold` is a list-of-object
# one level deeper; `one()` unwraps both (and errors if a second condition
# is ever added, which would need the `combiner` to actually combine
# something — spec drift worth catching).
#
# The filter substring `metric.type="logging.googleapis.com/user/osp/job_error_count"`
# is the connection point between the metric and the policy: a typo here
# fires a policy on a nonexistent metric, which never fires.

run "alert_policy_threshold_condition_is_gt_zero_immediate" {
  command = plan

  assert {
    condition     = one(one(google_monitoring_alert_policy.job_errors.conditions).condition_threshold).comparison == "COMPARISON_GT"
    error_message = "job_errors condition_threshold.comparison must be \"COMPARISON_GT\" — anything else mis-fires silently."
  }

  assert {
    condition     = one(one(google_monitoring_alert_policy.job_errors.conditions).condition_threshold).threshold_value == 0
    error_message = "job_errors condition_threshold.threshold_value must be 0 — \"any ERROR fires\" is the explicit design (ADR 0007)."
  }

  assert {
    condition     = one(one(google_monitoring_alert_policy.job_errors.conditions).condition_threshold).duration == "0s"
    error_message = "job_errors condition_threshold.duration must be \"0s\" — don't batch; fire immediately."
  }

  assert {
    condition = strcontains(
      one(one(google_monitoring_alert_policy.job_errors.conditions).condition_threshold).filter,
      "metric.type=\"logging.googleapis.com/user/osp/job_error_count\""
    )
    error_message = "job_errors condition_threshold.filter must reference the job_error_count metric — a typo here fires on a nonexistent metric."
  }
}

# --- Invariant 7: Aggregation window --------------------------------------
# Aggregations are one level deeper than the threshold: conditions[0] →
# condition_threshold[0] → aggregations[0]. Three `one()`s unwrap the
# chain. `alignment_period = "300s"` is the 5-minute rolling window;
# `per_series_aligner = "ALIGN_SUM"` sums the count metric over the
# window (not avg/max — those would hide bursts of ERRORs).

run "alert_policy_aggregation_window_is_five_minute_sum" {
  command = plan

  assert {
    condition = (
      one(one(one(google_monitoring_alert_policy.job_errors.conditions).condition_threshold).aggregations).alignment_period
      == "300s"
    )
    error_message = "job_errors aggregations.alignment_period must be \"300s\" — 5-minute rolling window."
  }

  assert {
    condition = (
      one(one(one(google_monitoring_alert_policy.job_errors.conditions).condition_threshold).aggregations).per_series_aligner
      == "ALIGN_SUM"
    )
    error_message = "job_errors aggregations.per_series_aligner must be \"ALIGN_SUM\" — sum the count metric; avg/max would hide bursts."
  }
}

# --- Invariant 8: Auto-close after one hour -------------------------------
# `alert_strategy` is a set-shaped block; `one()` unwraps. The 3600s
# auto-close exists because without it a one-off ERROR leaves the
# incident open until someone manually resolves it (alerting.tf comment).

run "alert_policy_auto_closes_after_one_hour" {
  command = plan

  assert {
    condition     = one(google_monitoring_alert_policy.job_errors.alert_strategy).auto_close == "3600s"
    error_message = "job_errors.alert_strategy.auto_close must be \"3600s\" — otherwise a one-off ERROR leaves the incident open (alerting.tf)."
  }
}
