# Alerts only: a budget does not cap spending. Scale-to-zero and max instances are the actual brakes.
resource "google_billing_budget" "credit" {
  billing_account = var.billing_account
  display_name    = "Thula ${var.budget_usd} USD credit"

  budget_filter {
    projects               = ["projects/${data.google_project.this.number}"]
    credit_types_treatment = "EXCLUDE_ALL_CREDITS" # alert on gross spend, i.e. how fast the credit is burning
  }
  amount {
    specified_amount {
      currency_code = "USD"
      units         = tostring(var.budget_usd)
    }
  }
  dynamic "threshold_rules" {
    for_each = [0.1, 0.25, 0.5, 0.9]
    content {
      threshold_percent = threshold_rules.value
    }
  }
  threshold_rules {
    threshold_percent = 1.0
    spend_basis       = "FORECASTED_SPEND"
  }
  all_updates_rule {
    monitoring_notification_channels = local.alert_channels
    disable_default_iam_recipients   = false
  }
  depends_on = [google_project_service.apis]
}

data "google_project" "this" {
  project_id = var.project_id
}
