# Service accounts and their project-level roles (setup §3.2).
# Resource-level roles (on the job, service, registry and runtime accounts) are in runtime.tf.

locals {
  service_accounts = {
    arena-runner      = "Cloud Run job arena-round"
    site-runtime      = "Cloud Run service league-site"
    scheduler-invoker = "Cloud Scheduler arena-daily"
    gh-deployer       = "GitHub deploy.yml via WIF"
    gh-telemetry      = "GitHub telemetry.yml via WIF"
    telemetry-trigger = "Workflow telemetry-dispatch"
  }

  # Firestore roles apply to the (default) database only (ADR 0001 D8): a database added later,
  # by mistake or otherwise, isn't readable or writable by these accounts.
  default_db = "projects/${var.project_id}/databases/(default)"

  project_roles = {
    "arena-runner/arenaPredictor"   = { sa = "arena-runner", role = google_project_iam_custom_role.arena_predictor.id, default_db_only = false }
    "arena-runner/arenaMetrics"     = { sa = "arena-runner", role = google_project_iam_custom_role.arena_metrics_reader.id, default_db_only = false }
    "arena-runner/datastore.user"   = { sa = "arena-runner", role = "roles/datastore.user", default_db_only = true }
    "site-runtime/datastore.viewer" = { sa = "site-runtime", role = "roles/datastore.viewer", default_db_only = true }
    "gh-telemetry/datastore.viewer" = { sa = "gh-telemetry", role = "roles/datastore.viewer", default_db_only = true }
  }
}

# The arena only calls models (ADR 0001 D8). roles/aiplatform.user would also let it create
# endpoints, datasets, tuning jobs and more. One permission covers all four players: Claude and
# Mistral rawPredict, Gemini generateContent and Grok's OpenAI-compatible chat completions.
# A deleted custom role keeps its ID for 37 days. Re-creating it within that window is fine:
# the provider finds the soft-deleted role and undeletes it instead of failing.
resource "google_project_iam_custom_role" "arena_predictor" {
  role_id     = "arenaPredictor"
  title       = "Arena predictor"
  description = "Prediction calls to Vertex models only (arena-round)."
  permissions = ["aiplatform.endpoints.predict"]
  depends_on  = [google_project_service.apis]
}

# The arena reads league-site's 5xx count for telemetry (setup §5.2, arena/metrics.py). One read
# permission on time series; roles/monitoring.viewer would add dashboards, alerting and more.
resource "google_project_iam_custom_role" "arena_metrics_reader" {
  role_id     = "arenaMetricsReader"
  title       = "Arena metrics reader"
  description = "Read Cloud Monitoring time series only (league-site 5xx count for telemetry)."
  permissions = ["monitoring.timeSeries.list"]
  depends_on  = [google_project_service.apis]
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

  dynamic "condition" {
    for_each = each.value.default_db_only ? [1] : []
    content {
      title       = "default-db-only"
      description = "Firestore (default) database only"
      expression  = "resource.name == \"${local.default_db}\" || resource.name.startsWith(\"${local.default_db}/\")"
    }
  }
}
