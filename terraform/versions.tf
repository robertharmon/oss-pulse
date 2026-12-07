# Pins for the Terraform binary and every provider this module uses.
#
# Goals:
# - CI and author's Cloud Shell run the same binary and the same provider
#   version (DECISIONS §9: reviewable, reproducible).
# - A provider upgrade is a PR, not a drift. Dependabot opens the PR.
#
# Pin shape per provider: `~> X.Y` ("accept patch bumps automatically,
# but not a new minor"). A new minor goes through an explicit PR.

terraform {
  # Matches .github/workflows/ci.yml's TERRAFORM_VERSION.
  required_version = "~> 1.17.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}
