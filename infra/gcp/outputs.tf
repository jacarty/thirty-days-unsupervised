output "site_url" {
  description = "league-site's run.app URL (behind IAP until SITE_ACCESS=public)."
  value       = google_cloud_run_v2_service.league_site.uri
}

output "site_domain_url" {
  description = "league-site on its custom domain (the first certificate can take a few minutes to serve)."
  value       = "https://${var.site_domain}"
}

output "wif_provider" {
  description = "Full WIF provider name, for google-github-actions/auth in deploy.yml and telemetry.yml."
  value       = google_iam_workload_identity_pool_provider.github.name
}

output "service_accounts" {
  description = "Service account emails by name."
  value       = { for k, v in google_service_account.sa : k => v.email }
}
