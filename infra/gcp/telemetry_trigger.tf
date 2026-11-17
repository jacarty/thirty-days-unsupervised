# Starts telemetry.yml from GCP at 21:05 UTC (ADR 0004 D18, setup §3.4). GitHub's own schedule
# ran 3 to 9 hours late on the first nights, after the 22:40 operator run, so the cron in
# telemetry.yml stays only as a backup.
#
# Scheduler can't read Secret Manager, and a token in its headers would sit in the job's config
# and in Terraform state. So Scheduler starts this workflow, and the workflow reads the token and
# calls GitHub's workflow_dispatch API. The token is a fine-grained GitHub token for this repo
# only, with Actions read and write (plus the Metadata read every token has). James adds it as a secret version with
# gcloud (setup §3.4), so it never passes through Terraform. Everything here is under infra/, a
# protected path, and the operator has no GCP access, so it can't reach the token.

resource "google_secret_manager_secret" "github_dispatch_token" {
  secret_id = "github-dispatch-token"
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
  depends_on = [google_project_service.apis]
}

# The workflow's account can read this one secret and nothing else.
resource "google_secret_manager_secret_iam_member" "trigger_reads_token" {
  secret_id = google_secret_manager_secret.github_dispatch_token.id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.sa["telemetry-trigger"].member
}

resource "google_workflows_workflow" "telemetry_dispatch" {
  name            = "telemetry-dispatch"
  region          = var.region
  description     = "Dispatches telemetry.yml on main (setup §3.4)."
  service_account = google_service_account.sa["telemetry-trigger"].id
  # Nothing goes to Cloud Logging, and basic execution history keeps steps, not variables, so
  # the token isn't recorded anywhere.
  call_log_level          = "LOG_NONE"
  execution_history_level = "EXECUTION_HISTORY_BASIC"
  deletion_protection     = false

  source_contents = <<-YAML
    main:
      steps:
        - read_token:
            call: googleapis.secretmanager.v1.projects.secrets.versions.accessString
            args:
              secret_id: ${google_secret_manager_secret.github_dispatch_token.secret_id}
              project_id: $${sys.get_env("GOOGLE_CLOUD_PROJECT_ID")}
            result: token
        - dispatch:
            try:
              call: http.post
              args:
                url: https://api.github.com/repos/${var.github_repo}/actions/workflows/telemetry.yml/dispatches
                headers:
                  Authorization: $${"Bearer " + token}
                  Accept: application/vnd.github+json
                  X-GitHub-Api-Version: "2022-11-28"
                  User-Agent: telemetry-dispatch
                body:
                  ref: main
              result: resp
            # Also retries 502 and 504, so a lost reply could dispatch twice: harmless, because
            # telemetry.yml's concurrency group queues the second run and publish commits
            # nothing for an unchanged file.
            retry: $${http.default_retry}
        - done:
            return: $${resp.code}
  YAML

  depends_on = [google_secret_manager_secret_iam_member.trigger_reads_token]
}

# Workflows has no per-workflow IAM, so the invoker role is project-wide. This is the project's
# only workflow, and scheduler-invoker already starts the round. Never grant workflows.invoker to
# another account: an invoker can raise one execution's logging or history level, which would
# record the token.
resource "google_project_iam_member" "scheduler_invokes_workflow" {
  project = var.project_id
  role    = "roles/workflows.invoker"
  member  = google_service_account.sa["scheduler-invoker"].member
}

# 21:05 UTC: after the 20:00 round's usual finish (about 20:15, 20:30 with its retry); the
# exporter waits until 22:15 if it's later. Paused and unpaused with arena-daily.
resource "google_cloud_scheduler_job" "telemetry_dispatch" {
  name      = "telemetry-dispatch"
  region    = var.region
  schedule  = "5 21 * * *"
  time_zone = "Etc/UTC"
  paused    = var.scheduler_paused

  http_target {
    http_method = "POST"
    uri         = "https://workflowexecutions.googleapis.com/v1/${google_workflows_workflow.telemetry_dispatch.id}/executions"
    body        = base64encode("{}")
    headers = {
      "Content-Type" = "application/json"
    }
    oauth_token {
      service_account_email = google_service_account.sa["scheduler-invoker"].email
      scope                 = "https://www.googleapis.com/auth/cloud-platform"
    }
  }

  depends_on = [google_project_iam_member.scheduler_invokes_workflow]
}
