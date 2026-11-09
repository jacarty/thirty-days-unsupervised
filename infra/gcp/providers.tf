provider "google" {
  project = var.project_id
  region  = var.region

  # Bill API quota (including the billing-budgets API) to the league project,
  # whatever the local gcloud default project is (setup §1.3 note).
  user_project_override = true
  billing_project       = var.project_id
}

# The parent domain's DNS zone lives in a separate project (dns.tf).
provider "google" {
  alias                 = "dns"
  project               = var.dns_project_id
  user_project_override = true
  billing_project       = var.dns_project_id
}
