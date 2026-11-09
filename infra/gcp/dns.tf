# Custom domain for league-site (setup §3.4): a Cloud Run domain mapping, plus a CNAME in the
# parent domain's zone, which lives in a separate DNS project. Destroy removes both.
# The account running Terraform must be a verified owner of the parent domain.

data "google_dns_managed_zone" "parent" {
  provider = google.dns
  name     = var.dns_zone
}

resource "google_cloud_run_domain_mapping" "site" {
  name     = var.site_domain
  location = var.region

  metadata {
    namespace = var.project_id
  }

  spec {
    route_name = google_cloud_run_v2_service.league_site.name
  }
}

resource "google_dns_record_set" "site" {
  provider     = google.dns
  managed_zone = data.google_dns_managed_zone.parent.name
  name         = "${var.site_domain}."
  type         = "CNAME"
  ttl          = 300
  rrdatas      = ["ghs.googlehosted.com."]
}
