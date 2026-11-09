terraform {
  required_version = ">= 1.16, < 2.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.0"
    }
  }

  # State lives in a versioned GCS bucket created by bootstrap-state.sh.
  # tf.sh passes the bucket name at init time, so no project ID is written here.
  backend "gcs" {
    prefix = "infra/gcp"
  }
}
