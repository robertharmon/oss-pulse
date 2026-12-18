# `terraform test` invariants for the oss-pulse module. Runs offline:
# `mock_provider` blocks replace both aliased `google` providers so no
# credentials, no API calls, no network. Asserts invariants from already-
# locked specs (cost_model § 6 + § 10, access matrix § 4.1 / § 4.2,
# killswitch.tf locals, killswitch/deploy.sh's `$topic` pattern) — not
# reality. A failing assert here means the module's kill-switch wiring
# drifted from the spec, not that the cloud did.
#
# Every run block uses `command = plan`: all invariants below read
# user-set attributes on `google_pubsub_topic` and
# `google_cloud_run_service_iam_member` resources (topic names, labels,
# IAM location, role, service string), none of which cross a resource
# dependency edge. The IAM `member` attribute (which interpolates each
# killswitch SA's `.email`) is deliberately not asserted — it crosses an
# SA dep-edge; same skip pattern as iam.tftest.hcl's member strings.
# No `mock_resource` block is needed.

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

# --- Invariant 1: budget Pub/Sub topic names match the locked pattern -----
# The budget notifier in the Cloud Console publishes to a topic named
# `osp-budget-<env>` (`killswitch/deploy.sh`'s `$topic`). Drift here
# means the budget publishes to a topic no one reads — the kill-switch
# stops firing silently. Source: killswitch.tf locals + deploy.sh.

run "budget_pubsub_topic_names_match_locked_pattern" {
  command = plan

  assert {
    condition     = google_pubsub_topic.budget_dev.name == "osp-budget-dev"
    error_message = "budget_dev.name must be \"osp-budget-dev\" — killswitch.tf locals + killswitch/deploy.sh's $topic."
  }

  assert {
    condition     = google_pubsub_topic.budget_prod.name == "osp-budget-prod"
    error_message = "budget_prod.name must be \"osp-budget-prod\" — killswitch.tf locals + killswitch/deploy.sh's $topic."
  }
}

# --- Invariant 2: budget topics carry component = "killswitch" label ------
# cost_model § 10 — the `component` label is the cost attribution key
# for billing-export breakdowns. Both budget topics carry
# `component = "killswitch"`. `app`, `env` and `managed_by` flow in from
# the provider default_labels (providers.tf) and aren't asserted here.

run "budget_topics_have_component_killswitch_label" {
  command = plan

  assert {
    condition     = google_pubsub_topic.budget_dev.labels["component"] == "killswitch"
    error_message = "budget_dev.labels[\"component\"] must be \"killswitch\" — cost_model § 10."
  }

  assert {
    condition     = google_pubsub_topic.budget_prod.labels["component"] == "killswitch"
    error_message = "budget_prod.labels[\"component\"] must be \"killswitch\" — cost_model § 10."
  }
}

# --- Invariant 3: run.invoker IAM bindings live in us-central1 ------------
# Both killswitch self-invoker IAM rows must bind in `us-central1`
# (via `var.region`, whose locked validation pins the value). Drift
# would bind the SA to a service in a different region than the
# function actually deploys to. Source: DECISIONS § 2.
# ("member crosses SA dep-edge, deferred")

run "killswitch_iam_bindings_in_us_central1" {
  command = plan

  assert {
    condition     = google_cloud_run_service_iam_member.killswitch_dev_self_invoker.location == "us-central1"
    error_message = "killswitch_dev_self_invoker.location must be \"us-central1\" — DECISIONS § 2."
  }

  assert {
    condition     = google_cloud_run_service_iam_member.killswitch_prod_self_invoker.location == "us-central1"
    error_message = "killswitch_prod_self_invoker.location must be \"us-central1\" — DECISIONS § 2."
  }
}

# --- Invariant 4: run.invoker IAM bindings grant roles/run.invoker --------
# Each killswitch SA invokes its own Cloud Run service via the
# function's Eventarc trigger. Source: access matrix § 4.1 / § 4.2
# (deferred run.invoker rows) + killswitch.tf.
# ("member crosses SA dep-edge, deferred")

run "killswitch_iam_bindings_grant_run_invoker" {
  command = plan

  assert {
    condition     = google_cloud_run_service_iam_member.killswitch_dev_self_invoker.role == "roles/run.invoker"
    error_message = "killswitch_dev_self_invoker.role must be \"roles/run.invoker\" — access matrix § 4.1."
  }

  assert {
    condition     = google_cloud_run_service_iam_member.killswitch_prod_self_invoker.role == "roles/run.invoker"
    error_message = "killswitch_prod_self_invoker.role must be \"roles/run.invoker\" — access matrix § 4.2."
  }
}

# --- Invariant 5: run.invoker IAM bindings target the right service -------
# Each binding's `service` is a plain string (not a resource reference —
# Cloud Run services here aren't Terraform-managed; `deploy.sh` creates
# them). A typo in the local wouldn't fail apply; it would silently bind
# the SA to a non-existent service. This asserts each env's binding
# targets the matching `osp-killswitch-<env>` Cloud Run service name
# that `gcloud functions deploy --gen2` creates.
# Source: killswitch.tf locals + access matrix § 4.1 / § 4.2.
# ("member crosses SA dep-edge, deferred")

run "killswitch_iam_bindings_target_correct_service" {
  command = plan

  assert {
    condition     = google_cloud_run_service_iam_member.killswitch_dev_self_invoker.service == "osp-killswitch-dev"
    error_message = "killswitch_dev_self_invoker.service must be \"osp-killswitch-dev\" — killswitch.tf locals + access matrix § 4.1."
  }

  assert {
    condition     = google_cloud_run_service_iam_member.killswitch_prod_self_invoker.service == "osp-killswitch-prod"
    error_message = "killswitch_prod_self_invoker.service must be \"osp-killswitch-prod\" — killswitch.tf locals + access matrix § 4.2."
  }
}
