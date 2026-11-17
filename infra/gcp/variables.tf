# Values come from placeholders.local.env via tf.sh (TF_VAR_*). Never commit a tfvars file.

variable "project_id" {
  description = "The league's GCP project ID (<PROJECT_ID> in the docs)."
  type        = string
}

variable "region" {
  description = "Region for Cloud Run, Scheduler, Firestore and Artifact Registry."
  type        = string
  default     = "europe-west1"
}

variable "github_repo" {
  description = "owner/name of the GitHub repo that may deploy."
  type        = string
}

variable "repo_id" {
  description = "Numeric GitHub repo ID (<REPO_ID>). Pins WIF to this repo even if the name is reused."
  type        = string
}

variable "budget_usd" {
  description = "Monthly budget in USD (setup §3.1). Re-set after the v0 round's measured cost."
  type        = number
  default     = 60
  validation {
    condition     = var.budget_usd == floor(var.budget_usd) && var.budget_usd > 0
    error_message = "budget_usd must be a positive whole number of dollars."
  }
}

variable "iap_members" {
  description = "Members allowed through IAP to league-site, e.g. user:you@example.com (setup §3.4)."
  type        = list(string)
}

variable "site_domain" {
  description = "Custom domain for league-site, e.g. league.example.com (setup §3.4)."
  type        = string
}

variable "dns_project_id" {
  description = "Project that holds the parent domain's Cloud DNS zone."
  type        = string
}

variable "dns_zone" {
  description = "Name of the Cloud DNS managed zone for the parent domain."
  type        = string
}

variable "site_access" {
  description = "Who can open league-site: iap (IAP_MEMBERS only, until go-public), public (go-public), or closed (kill switch: internal-only ingress, so no internet traffic gets in)."
  type        = string
  default     = "iap"
  validation {
    condition     = contains(["iap", "public", "closed"], var.site_access)
    error_message = "site_access must be iap, public or closed."
  }
}

variable "scheduler_paused" {
  description = "Keep arena-daily and telemetry-dispatch paused until go-live (setup §9.2)."
  type        = bool
  default     = true
}
