# Setup step 3: GCP foundation (docs/thirty-days-unsupervised-setup.md §3).

data "google_project" "this" {
  project_id = var.project_id
}

locals {
  project_number = data.google_project.this.number

  # APIs from setup §1.1. Left enabled on destroy, so a destroy can't break anything else.
  # `iam` (service accounts, custom roles) was already on as a dependency; listed so it's owned.
  apis = [
    "aiplatform", "run", "cloudscheduler", "firestore", "artifactregistry",
    "iam", "iamcredentials", "sts", "billingbudgets", "cloudcommerceconsumerprocurement",
    "monitoring", "logging", "cloudresourcemanager", "cloudbilling", "orgpolicy", "iap",
    "workflows", "workflowexecutions", "secretmanager",
  ]
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  service            = "${each.value}.googleapis.com"
  disable_on_destroy = false
  deletion_policy    = "ABANDON"
}

# No service-account keys anywhere (setup §3.2): a hard rule, not a convention.
resource "google_org_policy_policy" "no_sa_keys" {
  name   = "projects/${var.project_id}/policies/iam.disableServiceAccountKeyCreation"
  parent = "projects/${var.project_id}"

  spec {
    rules {
      enforce = "TRUE"
    }
  }

  depends_on = [google_project_service.apis]
}
