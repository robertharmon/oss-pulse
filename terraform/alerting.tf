# Alerting pipeline: Cloud Logging ERROR → log-based metric → alert
# policy → Pub/Sub notification channel → Pub/Sub topic → (router
# function, 8b) → Discord webhook.
#
# This file lands the five Terraform-managed resources on that chain
# that don't need the router function to exist. IAM for the chain is
# in `iam.tf` additions: the Monitoring Notification service agent
# gets `pubsub.publisher` on the alerts topic, and `osp-alert-router-prod`
# gets `secretAccessor` on `osp_discord_webhook_url`.
#
# **Not in this PR (lands in 8b):** the Pub/Sub subscription and the
# `google_cloudfunctions2_function` for the router. The function's
# `--trigger-topic` on first deploy creates the subscription via
# Eventarc; owning it in Terraform would need either an `import {}`
# block or placeholder config (same trade-off as the kill-switch
# function, resolved the same way — delegate to a deploy script).
#
# **Severity levels** per RUNBOOK §2: this alert policy covers every
# ERROR log from the ingest / dbt / language Cloud Run jobs, which the
# runbook routes as SEV2 or higher. Lower-severity events (SEV3/SEV4
# cosmetic issues, flaky CI) don't go through this pipeline.

# --- Pub/Sub topic that receives alerts ---

resource "google_pubsub_topic" "alerts" {
  provider = google.prod
  name     = "osp-alerts"

  labels = {
    component = "alerting"
  }
}

# --- Log-based metric: count of ERROR logs from the three jobs ---
#
# Matches Cloud Logging's severity enum values. The filter also pins
# the resource type to Cloud Run job logs so random ERRORs from other
# subsystems (buildpacks, Scheduler delivery failures) don't inflate
# the count; those have their own eventual alert policies.
#
# `metric_descriptor.metric_kind = DELTA` + `value_type = INT64` is the
# standard pattern for a count metric that an alert policy can threshold.

resource "google_logging_metric" "job_error_count" {
  provider = google.prod
  name     = "osp/job_error_count"
  filter   = <<-EOT
    resource.type="cloud_run_job"
    severity>=ERROR
    resource.labels.job_name=~"^osp-(ingest|dbt|language)-prod$"
  EOT

  description = "Count of ERROR logs from the three prod Cloud Run jobs (ingest, dbt, language). Alert policy osp-job-error-alert thresholds on this."

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
  }
}

# --- Notification channel of type Pub/Sub ---
#
# Cloud Monitoring publishes the alert payload to the topic; the
# router function (8b) reads it, reshapes to Discord's
# `{"content": "..."}`, and posts to the webhook. The channel's
# `labels.topic` names the topic; the Monitoring Notification service
# agent needs `pubsub.publisher` on that topic (granted in iam.tf
# additions below).

resource "google_monitoring_notification_channel" "pubsub_to_router" {
  provider     = google.prod
  display_name = "oss-pulse alerts → router (Pub/Sub)"
  type         = "pubsub"
  description  = "Routes alert payloads through Pub/Sub to the osp-alert-router-prod function, which reshapes for Discord (ADR 0007)."

  labels = {
    topic = google_pubsub_topic.alerts.id
  }
}

# --- Alert policy ties metric → notification channel ---
#
# One condition: any job ERROR fires. Threshold is > 0 over a
# short window, which translates to "alert me on the first ERROR"
# — the retry logic inside each job (contract §3.3) decides whether
# an alert is worth the author's attention, not this policy.
#
# `combiner = OR` is a single-condition policy; required by GCP but
# the OR is over just one condition.

resource "google_monitoring_alert_policy" "job_errors" {
  provider              = google.prod
  display_name          = "oss-pulse — Cloud Run job ERROR"
  combiner              = "OR"
  notification_channels = [google_monitoring_notification_channel.pubsub_to_router.id]

  documentation {
    content   = "An osp-ingest-prod / osp-dbt-prod / osp-language-prod job emitted an ERROR log. See RUNBOOK §3 for per-failure-mode runbooks; the exact failure mode ID is in the log payload's structured fields."
    mime_type = "text/markdown"
  }

  conditions {
    display_name = "At least one ERROR in the last 5 minutes"

    condition_threshold {
      filter          = "resource.type=\"cloud_run_job\" AND metric.type=\"logging.googleapis.com/user/osp/job_error_count\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"

      aggregations {
        alignment_period   = "300s"
        per_series_aligner = "ALIGN_SUM"
      }
    }
  }

  # Auto-close after an hour of no ERRORs; otherwise a one-off ERROR
  # leaves the incident open until someone manually resolves.
  alert_strategy {
    auto_close = "3600s"
  }
}
