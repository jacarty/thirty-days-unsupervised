# Service accounts and their project-level roles (setup §3.2).
# Resource-level roles (on the job, service, registry and runtime accounts) are in runtime.tf.

locals {
  service_accounts = {
    arena-runner      = "Cloud Run job arena-round"
    site-runtime      = "Cloud Run service league-site"
    scheduler-invoker = "Cloud Scheduler arena-daily"
    gh-deployer       = "GitHub deploy.yml via WIF"
    gh-telemetry      = "GitHub telemetry.yml via WIF"
  }

  project_roles = {
    "arena-runner/aiplatform.user"  = { sa = "arena-runner", role = "roles/aiplatform.user" }
    "arena-runner/datastore.user"   = { sa = "arena-runner", role = "roles/datastore.user" }
    "site-runtime/datastore.viewer" = { sa = "site-runtime", role = "roles/datastore.viewer" }
    "gh-telemetry/datastore.viewer" = { sa = "gh-telemetry", role = "roles/datastore.viewer" }
  }
}

resource "google_service_account" "sa" {
  for_each     = local.service_accounts
  account_id   = each.key
  display_name = each.value
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "project_roles" {
  for_each = local.project_roles
  project  = var.project_id
  role     = each.value.role
  member   = google_service_account.sa[each.value.sa].member
}
