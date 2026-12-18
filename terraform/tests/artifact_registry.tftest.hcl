# `terraform test` invariants for the oss-pulse module. Runs offline:
# `mock_provider` blocks replace both aliased `google` providers so no
# credentials, no API calls, no network. Asserts invariants from already-
# locked specs (cost_model § 6 + § 10, artifact_registry.tf header) —
# not reality. A failing assert here means the module's config drifted
# from the spec, not that the cloud did.
#
# Every run block uses `command = plan`: all invariants below read
# user-set attributes on `google_artifact_registry_repository` resources
# (repository_id, format, labels, cleanup_policies, cleanup_policy_dry_run),
# none of which cross a resource dependency edge. No `mock_resource`
# block is needed.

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

# --- Invariant 1: repo IDs match the gcloud defaults ----------------------
# artifact_registry.tf header — `cloud-run-source-deploy` is the repo ID
# `gcloud run jobs deploy --source` auto-creates; `gcf-artifacts` is the
# repo ID `gcloud functions deploy` auto-creates for gen2 images.
# Changing either silently creates a second repo without the cleanup
# policy, defeating the whole point of declaring these up front.

run "repo_ids_match_gcloud_defaults" {
  command = plan

  assert {
    condition     = google_artifact_registry_repository.source_deploy_prod.repository_id == "cloud-run-source-deploy"
    error_message = "source_deploy_prod.repository_id must be \"cloud-run-source-deploy\" — matches `gcloud run jobs deploy --source` default (artifact_registry.tf header)."
  }

  assert {
    condition     = google_artifact_registry_repository.source_deploy_dev.repository_id == "cloud-run-source-deploy"
    error_message = "source_deploy_dev.repository_id must be \"cloud-run-source-deploy\" — matches `gcloud run jobs deploy --source` default (artifact_registry.tf header)."
  }

  assert {
    condition     = google_artifact_registry_repository.gcf_artifacts_prod.repository_id == "gcf-artifacts"
    error_message = "gcf_artifacts_prod.repository_id must be \"gcf-artifacts\" — matches `gcloud functions deploy` gen2 default (artifact_registry.tf header)."
  }

  assert {
    condition     = google_artifact_registry_repository.gcf_artifacts_dev.repository_id == "gcf-artifacts"
    error_message = "gcf_artifacts_dev.repository_id must be \"gcf-artifacts\" — matches `gcloud functions deploy` gen2 default (artifact_registry.tf header)."
  }
}

# --- Invariant 2: every repo is DOCKER format -----------------------------
# artifact_registry.tf — all four repos hold container images built by
# `gcloud ... deploy`. A non-DOCKER format would silently fail to accept
# the images.

run "repos_are_docker_format" {
  command = plan

  assert {
    condition     = google_artifact_registry_repository.source_deploy_prod.format == "DOCKER"
    error_message = "source_deploy_prod.format must be \"DOCKER\" — holds Cloud Run source-deploy images."
  }

  assert {
    condition     = google_artifact_registry_repository.source_deploy_dev.format == "DOCKER"
    error_message = "source_deploy_dev.format must be \"DOCKER\" — holds Cloud Run source-deploy images."
  }

  assert {
    condition     = google_artifact_registry_repository.gcf_artifacts_prod.format == "DOCKER"
    error_message = "gcf_artifacts_prod.format must be \"DOCKER\" — holds Cloud Functions gen2 images."
  }

  assert {
    condition     = google_artifact_registry_repository.gcf_artifacts_dev.format == "DOCKER"
    error_message = "gcf_artifacts_dev.format must be \"DOCKER\" — holds Cloud Functions gen2 images."
  }
}

# --- Invariant 3: cleanup_policy_dry_run is false on every repo -----------
# artifact_registry.tf — the cleanup policy must enforce, not preview.
# Leaving dry-run on would let image storage grow unbounded while the
# policy quietly logs what it would have deleted (cost_model § 6).

run "cleanup_policy_is_enforced_not_dry_run" {
  command = plan

  assert {
    condition     = google_artifact_registry_repository.source_deploy_prod.cleanup_policy_dry_run == false
    error_message = "source_deploy_prod.cleanup_policy_dry_run must be false — policy must enforce (cost_model § 6)."
  }

  assert {
    condition     = google_artifact_registry_repository.source_deploy_dev.cleanup_policy_dry_run == false
    error_message = "source_deploy_dev.cleanup_policy_dry_run must be false — policy must enforce (cost_model § 6)."
  }

  assert {
    condition     = google_artifact_registry_repository.gcf_artifacts_prod.cleanup_policy_dry_run == false
    error_message = "gcf_artifacts_prod.cleanup_policy_dry_run must be false — policy must enforce (cost_model § 6)."
  }

  assert {
    condition     = google_artifact_registry_repository.gcf_artifacts_dev.cleanup_policy_dry_run == false
    error_message = "gcf_artifacts_dev.cleanup_policy_dry_run must be false — policy must enforce (cost_model § 6)."
  }
}

# --- Invariant 4: every repo has a KEEP policy keep_count = 2 -------------
# cost_model § 6 — `keep-2-newest` caps per-repo image storage at ~2
# image versions. `cleanup_policies` has two entries per repo and order
# isn't guaranteed, so filter by id with a `for` expression and unwrap
# with `one()` (errors if 0 or >1 match — itself a drift signal).
# `most_recent_versions` is a set-shaped block under the google v6
# schema (same as `condition` in basic.tftest.hcl), so `one()` unwraps it.

run "repos_have_keep_two_newest_policy" {
  command = plan

  assert {
    condition = one([
      for p in google_artifact_registry_repository.source_deploy_prod.cleanup_policies :
      p if p.id == "keep-2-newest"
    ]).action == "KEEP"
    error_message = "source_deploy_prod must have a cleanup_policies entry id=\"keep-2-newest\" with action=\"KEEP\" — cost_model § 6."
  }

  assert {
    condition = one(one([
      for p in google_artifact_registry_repository.source_deploy_prod.cleanup_policies :
      p if p.id == "keep-2-newest"
    ]).most_recent_versions).keep_count == 2
    error_message = "source_deploy_prod keep-2-newest.most_recent_versions.keep_count must be 2 — cost_model § 6."
  }

  assert {
    condition = one([
      for p in google_artifact_registry_repository.source_deploy_dev.cleanup_policies :
      p if p.id == "keep-2-newest"
    ]).action == "KEEP"
    error_message = "source_deploy_dev must have a cleanup_policies entry id=\"keep-2-newest\" with action=\"KEEP\" — cost_model § 6."
  }

  assert {
    condition = one(one([
      for p in google_artifact_registry_repository.source_deploy_dev.cleanup_policies :
      p if p.id == "keep-2-newest"
    ]).most_recent_versions).keep_count == 2
    error_message = "source_deploy_dev keep-2-newest.most_recent_versions.keep_count must be 2 — cost_model § 6."
  }

  assert {
    condition = one([
      for p in google_artifact_registry_repository.gcf_artifacts_prod.cleanup_policies :
      p if p.id == "keep-2-newest"
    ]).action == "KEEP"
    error_message = "gcf_artifacts_prod must have a cleanup_policies entry id=\"keep-2-newest\" with action=\"KEEP\" — cost_model § 6."
  }

  assert {
    condition = one(one([
      for p in google_artifact_registry_repository.gcf_artifacts_prod.cleanup_policies :
      p if p.id == "keep-2-newest"
    ]).most_recent_versions).keep_count == 2
    error_message = "gcf_artifacts_prod keep-2-newest.most_recent_versions.keep_count must be 2 — cost_model § 6."
  }

  assert {
    condition = one([
      for p in google_artifact_registry_repository.gcf_artifacts_dev.cleanup_policies :
      p if p.id == "keep-2-newest"
    ]).action == "KEEP"
    error_message = "gcf_artifacts_dev must have a cleanup_policies entry id=\"keep-2-newest\" with action=\"KEEP\" — cost_model § 6."
  }

  assert {
    condition = one(one([
      for p in google_artifact_registry_repository.gcf_artifacts_dev.cleanup_policies :
      p if p.id == "keep-2-newest"
    ]).most_recent_versions).keep_count == 2
    error_message = "gcf_artifacts_dev keep-2-newest.most_recent_versions.keep_count must be 2 — cost_model § 6."
  }
}

# --- Invariant 5: every repo has a DELETE policy tag_state = "ANY" --------
# cost_model § 6 — the DELETE rule covers everything the KEEP rule
# doesn't. tag_state = "ANY" means both tagged and untagged versions are
# eligible; KEEP wins where they overlap. `condition` inside a
# cleanup_policies entry is a set-shaped block under google v6, so
# `one()` unwraps the single block.

run "repos_have_delete_any_tag_state_policy" {
  command = plan

  assert {
    condition = one([
      for p in google_artifact_registry_repository.source_deploy_prod.cleanup_policies :
      p if p.id == "delete-older-than-newest-2"
    ]).action == "DELETE"
    error_message = "source_deploy_prod must have a cleanup_policies entry id=\"delete-older-than-newest-2\" with action=\"DELETE\" — cost_model § 6."
  }

  assert {
    condition = one(one([
      for p in google_artifact_registry_repository.source_deploy_prod.cleanup_policies :
      p if p.id == "delete-older-than-newest-2"
    ]).condition).tag_state == "ANY"
    error_message = "source_deploy_prod delete-older-than-newest-2.condition.tag_state must be \"ANY\" — cost_model § 6."
  }

  assert {
    condition = one([
      for p in google_artifact_registry_repository.source_deploy_dev.cleanup_policies :
      p if p.id == "delete-older-than-newest-2"
    ]).action == "DELETE"
    error_message = "source_deploy_dev must have a cleanup_policies entry id=\"delete-older-than-newest-2\" with action=\"DELETE\" — cost_model § 6."
  }

  assert {
    condition = one(one([
      for p in google_artifact_registry_repository.source_deploy_dev.cleanup_policies :
      p if p.id == "delete-older-than-newest-2"
    ]).condition).tag_state == "ANY"
    error_message = "source_deploy_dev delete-older-than-newest-2.condition.tag_state must be \"ANY\" — cost_model § 6."
  }

  assert {
    condition = one([
      for p in google_artifact_registry_repository.gcf_artifacts_prod.cleanup_policies :
      p if p.id == "delete-older-than-newest-2"
    ]).action == "DELETE"
    error_message = "gcf_artifacts_prod must have a cleanup_policies entry id=\"delete-older-than-newest-2\" with action=\"DELETE\" — cost_model § 6."
  }

  assert {
    condition = one(one([
      for p in google_artifact_registry_repository.gcf_artifacts_prod.cleanup_policies :
      p if p.id == "delete-older-than-newest-2"
    ]).condition).tag_state == "ANY"
    error_message = "gcf_artifacts_prod delete-older-than-newest-2.condition.tag_state must be \"ANY\" — cost_model § 6."
  }

  assert {
    condition = one([
      for p in google_artifact_registry_repository.gcf_artifacts_dev.cleanup_policies :
      p if p.id == "delete-older-than-newest-2"
    ]).action == "DELETE"
    error_message = "gcf_artifacts_dev must have a cleanup_policies entry id=\"delete-older-than-newest-2\" with action=\"DELETE\" — cost_model § 6."
  }

  assert {
    condition = one(one([
      for p in google_artifact_registry_repository.gcf_artifacts_dev.cleanup_policies :
      p if p.id == "delete-older-than-newest-2"
    ]).condition).tag_state == "ANY"
    error_message = "gcf_artifacts_dev delete-older-than-newest-2.condition.tag_state must be \"ANY\" — cost_model § 6."
  }
}

# --- Invariant 6: every repo has exactly TWO cleanup_policies entries -----
# cost_model § 6 — one KEEP + one DELETE, nothing else. A third rule
# could override the keep-2-newest behavior (e.g. a broader DELETE that
# matches something KEEP doesn't cover) and silently blow the cost cap.

run "repos_have_exactly_two_cleanup_policies" {
  command = plan

  assert {
    condition     = length(google_artifact_registry_repository.source_deploy_prod.cleanup_policies) == 2
    error_message = "source_deploy_prod must have exactly 2 cleanup_policies entries (KEEP + DELETE) — cost_model § 6."
  }

  assert {
    condition     = length(google_artifact_registry_repository.source_deploy_dev.cleanup_policies) == 2
    error_message = "source_deploy_dev must have exactly 2 cleanup_policies entries (KEEP + DELETE) — cost_model § 6."
  }

  assert {
    condition     = length(google_artifact_registry_repository.gcf_artifacts_prod.cleanup_policies) == 2
    error_message = "gcf_artifacts_prod must have exactly 2 cleanup_policies entries (KEEP + DELETE) — cost_model § 6."
  }

  assert {
    condition     = length(google_artifact_registry_repository.gcf_artifacts_dev.cleanup_policies) == 2
    error_message = "gcf_artifacts_dev must have exactly 2 cleanup_policies entries (KEEP + DELETE) — cost_model § 6."
  }
}

# --- Invariant 7: component labels per repo family ------------------------
# cost_model § 10 — the `component` label is the cost attribution key
# for billing-export breakdowns. source_deploy_* carries "deploy" (Cloud
# Run source-deploy images); gcf_artifacts_* carries "killswitch" (the
# kill-switch Cloud Functions gen2 images). `app`, `env` and
# `managed_by` flow in from provider default_labels and aren't asserted
# here.

run "repos_have_correct_component_labels" {
  command = plan

  assert {
    condition     = google_artifact_registry_repository.source_deploy_prod.labels["component"] == "deploy"
    error_message = "source_deploy_prod.labels[\"component\"] must be \"deploy\" — cost_model § 10."
  }

  assert {
    condition     = google_artifact_registry_repository.source_deploy_dev.labels["component"] == "deploy"
    error_message = "source_deploy_dev.labels[\"component\"] must be \"deploy\" — cost_model § 10."
  }

  assert {
    condition     = google_artifact_registry_repository.gcf_artifacts_prod.labels["component"] == "killswitch"
    error_message = "gcf_artifacts_prod.labels[\"component\"] must be \"killswitch\" — cost_model § 10."
  }

  assert {
    condition     = google_artifact_registry_repository.gcf_artifacts_dev.labels["component"] == "killswitch"
    error_message = "gcf_artifacts_dev.labels[\"component\"] must be \"killswitch\" — cost_model § 10."
  }
}
