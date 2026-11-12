# Runtime resources and their resource-level roles (setup §3.2, §3.4).
# Who can open league-site is var.site_access (setup §3.4, §2.6, §9.3):
#   iap     IAP on; only var.iap_members get through (until go-public)
#   public  IAP off and Cloud Run's invoker check off. The org's domain-restricted sharing
#           policy rejects allUsers, so this is how the site goes public.
#   closed  kill switch: ingress internal-only, so no internet traffic reaches the site at all,
#           whatever IAP grants exist elsewhere; IAP stays on with nobody let through
# The job and the site start on Google's public sample images. deploy.yml (step 5) owns the
# containers (image, env, args, resources), so Terraform ignores container changes after creation.

locals {
  job_image  = "us-docker.pkg.dev/cloudrun/container/job:latest"
  site_image = "us-docker.pkg.dev/cloudrun/container/hello:latest"
}

resource "google_firestore_database" "default" {
  name        = "(default)"
  location_id = var.region
  type        = "FIRESTORE_NATIVE"

  # Easy to destroy at day 30. This also means a destroy deletes all league data.
  deletion_policy         = "DELETE"
  delete_protection_state = "DELETE_PROTECTION_DISABLED"

  depends_on = [google_project_service.apis]
}

resource "google_artifact_registry_repository" "tdu" {
  repository_id = "tdu"
  location      = var.region
  format        = "DOCKER"
  depends_on    = [google_project_service.apis]
}

resource "google_cloud_run_v2_job" "arena_round" {
  name                = "arena-round"
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1
    template {
      service_account = google_service_account.sa["arena-runner"].email
      max_retries     = 1
      timeout         = "1800s"
      containers {
        image = local.job_image
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].template[0].containers, client, client_version]
  }

  depends_on = [google_project_service.apis]
}

resource "google_cloud_run_v2_service" "league_site" {
  name                 = "league-site"
  location             = var.region
  deletion_protection  = false
  ingress              = var.site_access == "closed" ? "INGRESS_TRAFFIC_INTERNAL_ONLY" : "INGRESS_TRAFFIC_ALL"
  iap_enabled          = var.site_access != "public"
  invoker_iam_disabled = var.site_access == "public"

  template {
    service_account = google_service_account.sa["site-runtime"].email
    scaling {
      min_instance_count = 0
      max_instance_count = 2
    }
    containers {
      image = local.site_image
    }
  }

  lifecycle {
    ignore_changes = [template[0].containers, client, client_version]
  }

  depends_on = [google_project_service.apis]
}

# IAP lets these members through to the site (setup §3.4).
resource "google_iap_web_cloud_run_service_iam_member" "site_viewers" {
  for_each               = var.site_access == "iap" ? toset(var.iap_members) : toset([])
  location               = var.region
  cloud_run_service_name = google_cloud_run_v2_service.league_site.name
  role                   = "roles/iap.httpsResourceAccessor"
  member                 = each.value
}

# IAP calls the service as its own service agent, which bootstrap-state.sh creates.
resource "google_cloud_run_v2_service_iam_member" "iap_invokes_site" {
  name     = google_cloud_run_v2_service.league_site.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:service-${local.project_number}@gcp-sa-iap.iam.gserviceaccount.com"
}

resource "google_cloud_run_v2_job_iam_member" "scheduler_invokes_job" {
  name     = google_cloud_run_v2_job.arena_round.name
  location = var.region
  role     = "roles/run.invoker"
  member   = google_service_account.sa["scheduler-invoker"].member
}

resource "google_cloud_run_v2_job_iam_member" "deployer_job" {
  name     = google_cloud_run_v2_job.arena_round.name
  location = var.region
  role     = "roles/run.developer"
  member   = google_service_account.sa["gh-deployer"].member
}

resource "google_cloud_run_v2_service_iam_member" "deployer_site" {
  name     = google_cloud_run_v2_service.league_site.name
  location = var.region
  role     = "roles/run.developer"
  member   = google_service_account.sa["gh-deployer"].member
}

resource "google_artifact_registry_repository_iam_member" "deployer_writes_images" {
  repository = google_artifact_registry_repository.tdu.name
  location   = var.region
  role       = "roles/artifactregistry.writer"
  member     = google_service_account.sa["gh-deployer"].member
}

# The deployer may act as the two runtime accounts only, so a deploy can't run as anything else.
resource "google_service_account_iam_member" "deployer_acts_as" {
  for_each           = toset(["arena-runner", "site-runtime"])
  service_account_id = google_service_account.sa[each.key].name
  role               = "roles/iam.serviceAccountUser"
  member             = google_service_account.sa["gh-deployer"].member
}

# Paused until go-live (setup §9.2): set scheduler_paused = false in that apply.
resource "google_cloud_scheduler_job" "arena_daily" {
  name      = "arena-daily"
  region    = var.region
  schedule  = "0 20 * * *"
  time_zone = "Etc/UTC"
  paused    = var.scheduler_paused

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/projects/${var.project_id}/locations/${var.region}/jobs/${google_cloud_run_v2_job.arena_round.name}:run"
    oauth_token {
      service_account_email = google_service_account.sa["scheduler-invoker"].email
      scope                 = "https://www.googleapis.com/auth/cloud-platform"
    }
  }

  depends_on = [google_cloud_run_v2_job_iam_member.scheduler_invokes_job]
}
