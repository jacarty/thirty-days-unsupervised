# Workload Identity Federation: keyless GitHub to GCP (setup §3.3).
# Only deploy.yml and telemetry.yml, running on main in this repo, can get credentials.

resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "github"
  display_name              = "GitHub Actions"
  depends_on                = [google_project_service.apis]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }

  # workflow_ref is the top-level workflow file path plus ref, so it pins both, and a caller
  # workflow can't borrow deploy.yml's identity through workflow_call. The workflow `name:`
  # claim is editable, so it isn't used. The repo is pinned by numeric ID, which can't be
  # reused after a rename or deletion.
  attribute_mapping = {
    "google.subject"          = "assertion.sub"
    "attribute.repository_id" = "assertion.repository_id"
    "attribute.workflow_ref"  = "assertion.workflow_ref"
  }
  attribute_condition = "assertion.repository_id=='${var.repo_id}' && assertion.ref=='refs/heads/main'"
}

locals {
  wif_workflow_ref = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.workflow_ref/${var.github_repo}/.github/workflows"
}

resource "google_service_account_iam_member" "wif" {
  for_each = {
    gh-deployer  = "deploy.yml"
    gh-telemetry = "telemetry.yml"
  }
  service_account_id = google_service_account.sa[each.key].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "${local.wif_workflow_ref}/${each.value}@refs/heads/main"
}
