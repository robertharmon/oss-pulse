#!/usr/bin/env bash
# Deploy, drill, or switch the billing kill switch for one project
# (backlog C9, docs/author_setup.md §2.3).
#
# Run by the AUTHOR in Cloud Shell, from the repo's killswitch/ folder.
#
# Usage:
#   ./deploy.sh deploy <project-id> <dev|prod> [simulate|live]   # default: simulate
#   ./deploy.sh drill  <project-id> <dev|prod>                   # publish a fake over-budget message
#
# Prerequisites (handled by `terraform apply` as of C5 part 6b):
# - osp-killswitch-<env> service account exists (terraform/service_accounts.tf).
# - Its IAM grants are in place (terraform/iam.tf: billing.projectManager,
#   browser, serviceusage.serviceUsageConsumer, billing.viewer).
# - osp-budget-<env> Pub/Sub topic exists (terraform/killswitch.tf).
# - gcf-artifacts Artifact Registry repo exists with keep-2-newest
#   cleanup (terraform/artifact_registry.tf).
# - run.invoker on the function's own Cloud Run service is granted
#   (terraform/killswitch.tf).
# - The project's budget is connected to the Pub/Sub topic (author
#   action, docs/author_setup.md §2.1).
#
# What this script still does: deploys the function's source code via
# `gcloud functions deploy --source` and runs drills by publishing a
# synthetic over-budget message.
set -euo pipefail

usage() { sed -n '9,11p' "$0" >&2; exit 2; }
[[ $# -ge 3 ]] || usage
command=$1 project=$2 env=$3 mode=${4:-simulate}
[[ $env == dev || $env == prod ]] || usage
[[ $mode == simulate || $mode == live ]] || usage

region=us-central1
name=osp-killswitch-$env
topic=osp-budget-$env
sa=$name@$project.iam.gserviceaccount.com

deploy() {
  gcloud services enable --project="$project" \
    cloudfunctions.googleapis.com run.googleapis.com cloudbuild.googleapis.com \
    artifactregistry.googleapis.com eventarc.googleapis.com pubsub.googleapis.com \
    cloudbilling.googleapis.com

  # SA, IAM, Pub/Sub topic, Artifact Registry gcf-artifacts repo, and
  # the run.invoker binding are all Terraform-owned as of C5 part 6b.
  # If a `terraform apply` hasn't happened yet for this project, the
  # function deploy below will 403 or 400 — run `terraform apply`
  # first, or import the existing resources into state.

  gcloud functions deploy "$name" --gen2 --project="$project" --region="$region" \
    --runtime=python311 --source=. --entry-point=stop_billing \
    --trigger-topic="$topic" --service-account="$sa" --trigger-service-account="$sa" \
    --no-allow-unauthenticated --max-instances=1 \
    --set-env-vars="KILLSWITCH_PROJECT_ID=$project,KILLSWITCH_MODE=$mode"

  echo "Deployed $name in $mode mode."
}

drill() {
  # A message shaped like a real budget notification, far over the budget.
  gcloud pubsub topics publish "$topic" --project="$project" --message='{
    "budgetDisplayName": "kill-switch drill", "alertThresholdExceeded": 1.0,
    "costAmount": 99.0, "costIntervalStart": "2026-01-01T00:00:00Z",
    "budgetAmount": 2.0, "budgetAmountType": "SPECIFIED_AMOUNT", "currencyCode": "USD"}'
  echo "Published. In a minute, check the function's logs for 'kill switch: simulated'"
  echo "(simulate mode) or 'kill switch: disabled' (live mode):"
  echo "  gcloud functions logs read $name --gen2 --project=$project --region=$region --limit=20"
}

case $command in
  deploy) deploy ;;
  drill) drill ;;
  *) usage ;;
esac
