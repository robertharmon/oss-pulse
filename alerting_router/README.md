# alerting_router/

The Discord alert-router Cloud Run function ([ADR 0007](../docs/adr/0007-discord-alerts.md)):
receive a Cloud Monitoring alert via Pub/Sub, reshape the payload into
Discord's `{"content": "..."}` envelope, post to the Discord webhook.

Three pieces (roadmap M5 C5 part 8 sub-bullets):

- **(a)** Terraform wiring (topic, log-based metric, notification
  channel, alert policy, SA, IAM) — landed in PR for 8a.
- **(b)** `osp_alerting.routing` pure reshape + unit tests — this
  PR's scope. No `main.py` yet; no runtime deps; pure stdlib.
- **(c, at cutover)** `main.py` Cloud Functions entry point (Pub/Sub
  `cloud_event` handler) + the HTTP client that POSTs to Discord +
  `alerting_router/deploy.sh` mirroring `killswitch/deploy.sh`.

Deployed by `gcloud functions deploy osp-alert-router-prod --gen2
--trigger-topic=osp-alerts --set-secrets=DISCORD_WEBHOOK_URL=osp_discord_webhook_url:latest
--runtime=python311 --entry-point=handle_pubsub --source=.`
(`--set-secrets` mounts the Discord webhook URL as an env var at cold
start; URL never appears in the deploy command).
