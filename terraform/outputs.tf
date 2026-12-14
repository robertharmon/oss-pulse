# Outputs. These are stable surfaces other tooling may depend on
# (deploys, incident runbooks, the dashboard's env wiring), so each
# output's shape and name is a contract.
#
# Starts with just the two project numbers, which DECISIONS § 1 says
# live here after bootstrap and which the WIF provider's principal-set
# paths reference by number, not ID.

output "dev_project_number" {
  description = "Numeric project number for dev; used in access-matrix WIF principal-set paths."
  value       = data.google_project.dev.number
}

output "prod_project_number" {
  description = "Numeric project number for prod; used in access-matrix WIF principal-set paths. Returns the `PROD-PROJECT-TBD` sentinel until `prod_project_id` is set to the real project at cutover — see `main.tf` `locals.prod_project_number`."
  value       = local.prod_project_number
}
