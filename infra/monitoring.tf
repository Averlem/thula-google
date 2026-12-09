# Uptime check on the live link, 5xx alert on Cloud Run, notification by email.
resource "google_monitoring_notification_channel" "email" {
  for_each     = toset(var.alert_emails)
  display_name = "Thula alerts ${each.value}"
  type         = "email"
  labels       = { email_address = each.value }
  depends_on   = [google_project_service.apis]
}

locals {
  alert_channels = [for c in google_monitoring_notification_channel.email : c.id]
  live_host      = local.fb && var.public_access ? "${local.hosting_site}.web.app" : trimprefix(google_cloud_run_v2_service.api.uri, "https://")
}

# Anonymous probe of the live link: only meaningful when the link is public.
resource "google_monitoring_uptime_check_config" "live" {
  count        = var.public_access ? 1 : 0
  display_name = "Thula live link"
  timeout      = "10s"
  period       = "300s"
  http_check {
    path         = local.fb ? "/api/health" : "/health"
    port         = 443
    use_ssl      = true
    validate_ssl = true
  }
  monitored_resource {
    type   = "uptime_url"
    labels = { project_id = var.project_id, host = local.live_host }
  }
  depends_on = [google_project_service.apis]
}

resource "google_monitoring_alert_policy" "uptime" {
  count                 = var.public_access ? 1 : 0
  display_name          = "Thula live link down"
  combiner              = "OR"
  notification_channels = local.alert_channels
  conditions {
    display_name = "uptime check failing"
    condition_threshold {
      filter          = "metric.type=\"monitoring.googleapis.com/uptime_check/check_passed\" AND resource.type=\"uptime_url\" AND metric.label.check_id=\"${google_monitoring_uptime_check_config.live[0].uptime_check_id}\""
      comparison      = "COMPARISON_GT"
      threshold_value = 1
      duration        = "600s"
      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_NEXT_OLDER"
        cross_series_reducer = "REDUCE_COUNT_FALSE"
        group_by_fields      = ["resource.label.project_id"]
      }
      trigger { count = 1 }
    }
  }
}

resource "google_logging_metric" "run_5xx" {
  name   = "thula_run_5xx"
  filter = "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=~\"^thula-\" AND httpRequest.status>=500"
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
  }
  depends_on = [google_project_service.apis]
}

resource "google_monitoring_alert_policy" "run_5xx" {
  display_name          = "Thula 5xx errors"
  combiner              = "OR"
  notification_channels = local.alert_channels
  conditions {
    display_name = "more than 5 server errors in 5 minutes"
    condition_threshold {
      filter          = "metric.type=\"logging.googleapis.com/user/${google_logging_metric.run_5xx.name}\" AND resource.type=\"cloud_run_revision\""
      comparison      = "COMPARISON_GT"
      threshold_value = 5
      duration        = "0s"
      aggregations {
        alignment_period   = "300s"
        per_series_aligner = "ALIGN_SUM"
      }
      trigger { count = 1 }
    }
  }
}
