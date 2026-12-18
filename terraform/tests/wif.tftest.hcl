# `terraform test` invariants for the oss-pulse module. Runs offline:
# `mock_provider` blocks replace both aliased `google` providers so no
# credentials, no API calls, no network. Asserts invariants from already-
# locked specs (access matrix § 2, security § 6, variables.tf locked
# defaults) — not reality. A failing assert here means the module's WIF
# config drifted from the spec, not that the cloud did.
#
# Every run block uses `command = plan`: all invariants below read
# user-set attributes on `google_iam_workload_identity_pool` and
# `google_iam_workload_identity_pool_provider` resources (pool IDs,
# provider IDs, oidc.issuer_uri, attribute_condition, attribute_mapping,
# and the pool-id wiring between provider and pool).

# --- Inputs ---------------------------------------------------------------
# Placeholder strings only. Real project IDs never land in tests. The
# WIF-specific variables (github_repo_id, wif_pool_id, wif_provider_id)
# are left at their locked defaults — the whole point of several
# invariants below is to anchor those defaults.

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
# resolves without hitting the Cloud Resource Manager API. No other
# mocks needed — every WIF invariant reads user-set attributes.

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

# --- Invariant 1: OIDC issuer URI is GitHub's canonical -------------------
# Both providers' oidc block must point at GitHub's canonical OIDC
# issuer URI. A drift here would mean the provider trusts a different
# issuer, defeating the whole federation. `oidc` is a set-shaped block
# under the google v6 schema; `one()` unwraps the single block (and
# errors if more than one is ever added, which would itself be a spec
# drift worth catching).
# Source: access matrix § 2.

run "wif_providers_use_github_canonical_oidc_issuer" {
  command = plan

  assert {
    condition     = one(google_iam_workload_identity_pool_provider.dev_github.oidc).issuer_uri == "https://token.actions.githubusercontent.com"
    error_message = "dev_github.oidc.issuer_uri must be GitHub's canonical issuer URI — access matrix § 2."
  }

  assert {
    condition     = one(google_iam_workload_identity_pool_provider.prod_github.oidc).issuer_uri == "https://token.actions.githubusercontent.com"
    error_message = "prod_github.oidc.issuer_uri must be GitHub's canonical issuer URI — access matrix § 2."
  }
}

# --- Invariant 2: attribute_condition pins repo + bans pull_request_target
# The SECURITY-CRITICAL invariant. The condition must (a) pin
# `assertion.repository_id` to this repo's immutable numeric ID so a
# token minted for another repo can never federate, and (b) refuse any
# `pull_request_target` event — which, under GitHub's semantics, runs
# in the context of the base branch and can be triggered from a fork
# PR. Anchored against the rendered literal, not a reference, so a
# reader sees the actual guard. The literal `'1406578436'` matches the
# locked default on `var.github_repo_id`.
# Source: access matrix § 2, security § 6.

run "wif_attribute_condition_pins_repo_and_bans_pull_request_target" {
  command = plan

  assert {
    condition     = google_iam_workload_identity_pool_provider.dev_github.attribute_condition == "assertion.repository_id == '1406578436' && assertion.event_name != 'pull_request_target'"
    error_message = "dev_github.attribute_condition must pin repository_id == '1406578436' AND ban pull_request_target — access matrix § 2, security § 6."
  }

  assert {
    condition     = google_iam_workload_identity_pool_provider.prod_github.attribute_condition == "assertion.repository_id == '1406578436' && assertion.event_name != 'pull_request_target'"
    error_message = "prod_github.attribute_condition must pin repository_id == '1406578436' AND ban pull_request_target — access matrix § 2, security § 6."
  }
}

# --- Invariant 3: attribute_mapping has exactly the 3 expected keys -------
# Deep-equality against the full map, so an extra key being added
# (e.g. a loosely-scoped `attribute.actor` that principal sets could
# accidentally filter on) also trips this invariant. Values anchor
# each attribute to the correct `assertion.*` claim name. The provider
# schema types attribute_mapping as map(string); without `tomap()` the
# RHS object literal is a different HCL type and `==` is unequal.
# Source: access matrix § 2.

run "wif_attribute_mapping_has_exact_three_keys" {
  command = plan

  assert {
    condition = google_iam_workload_identity_pool_provider.dev_github.attribute_mapping == tomap({
      "google.subject"          = "assertion.sub"
      "attribute.repository_id" = "assertion.repository_id"
      "attribute.gh_env"        = "assertion.environment"
    })
    error_message = "dev_github.attribute_mapping must deep-equal the 3-key map {google.subject, attribute.repository_id, attribute.gh_env} — access matrix § 2."
  }

  assert {
    condition = google_iam_workload_identity_pool_provider.prod_github.attribute_mapping == tomap({
      "google.subject"          = "assertion.sub"
      "attribute.repository_id" = "assertion.repository_id"
      "attribute.gh_env"        = "assertion.environment"
    })
    error_message = "prod_github.attribute_mapping must deep-equal the 3-key map {google.subject, attribute.repository_id, attribute.gh_env} — access matrix § 2."
  }
}

# --- Invariant 4: pool IDs match the locked default -----------------------
# Both pools' `workload_identity_pool_id` must equal the locked default
# `"github"`. Session 09's dev pool was created under this ID before
# this Terraform landed; renaming breaks the import path (ADR 0008
# §Implementation plan step 5).
# Source: variables.tf § wif_pool_id default.

run "wif_pool_ids_match_locked_default" {
  command = plan

  assert {
    condition     = google_iam_workload_identity_pool.dev.workload_identity_pool_id == "github"
    error_message = "dev pool's workload_identity_pool_id must be \"github\" — variables.tf locked default."
  }

  assert {
    condition     = google_iam_workload_identity_pool.prod.workload_identity_pool_id == "github"
    error_message = "prod pool's workload_identity_pool_id must be \"github\" — variables.tf locked default."
  }
}

# --- Invariant 5: provider IDs match the locked default -------------------
# Both providers' `workload_identity_pool_provider_id` must equal the
# locked default `"github-oidc"`. Same import-stability rationale as
# the pool IDs.
# Source: variables.tf § wif_provider_id default.

run "wif_provider_ids_match_locked_default" {
  command = plan

  assert {
    condition     = google_iam_workload_identity_pool_provider.dev_github.workload_identity_pool_provider_id == "github-oidc"
    error_message = "dev_github.workload_identity_pool_provider_id must be \"github-oidc\" — variables.tf locked default."
  }

  assert {
    condition     = google_iam_workload_identity_pool_provider.prod_github.workload_identity_pool_provider_id == "github-oidc"
    error_message = "prod_github.workload_identity_pool_provider_id must be \"github-oidc\" — variables.tf locked default."
  }
}

# --- Invariant 6: each provider is wired to its own pool ------------------
# Prevents "swapped bindings" drift: the dev provider must reference
# the dev pool's ID, not the prod pool's (and vice versa). Both sides
# of each comparison read user-set (not computed) attributes
# — `workload_identity_pool_id` is set from `var.wif_pool_id` on the
# pool side, and from `google_iam_workload_identity_pool.*.workload_identity_pool_id`
# (which is itself the same user-set value) on the provider side — so
# the reference form should resolve at plan time.
# Source: wif.tf resource wiring, access matrix § 2.

run "wif_each_provider_wires_to_its_own_pool" {
  command = plan

  assert {
    condition     = google_iam_workload_identity_pool_provider.dev_github.workload_identity_pool_id == google_iam_workload_identity_pool.dev.workload_identity_pool_id
    error_message = "dev_github.workload_identity_pool_id must reference the dev pool, not the prod pool — wif.tf."
  }

  assert {
    condition     = google_iam_workload_identity_pool_provider.prod_github.workload_identity_pool_id == google_iam_workload_identity_pool.prod.workload_identity_pool_id
    error_message = "prod_github.workload_identity_pool_id must reference the prod pool, not the dev pool — wif.tf."
  }
}
