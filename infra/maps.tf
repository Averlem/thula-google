# Maps Platform keys. The browser key is public by design (restricted by referrer + API);
# the server key (Routes API, cached distances) lives in Secret Manager.
resource "google_apikeys_key" "maps_browser" {
  name         = "thula-maps-browser"
  display_name = "Thula Maps JS (browser)"
  restrictions {
    api_targets {
      service = "maps-backend.googleapis.com"
    }
    browser_key_restrictions {
      allowed_referrers = concat(
        ["http://localhost:3000/*", "http://localhost:8080/*", "${local.web_url}/*"],
        [for d in local.hosting_domains : "https://${d}/*"],
      )
    }
  }
  depends_on = [google_project_service.apis]
}

resource "google_apikeys_key" "maps_server" {
  name         = "thula-maps-server"
  display_name = "Thula Routes API (server)"
  restrictions {
    api_targets {
      service = "routes.googleapis.com"
    }
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "maps_server" {
  secret      = google_secret_manager_secret.s["maps-server-key"].id
  secret_data = google_apikeys_key.maps_server.key_string
}

resource "google_secret_manager_secret_version" "maps_browser" {
  secret      = google_secret_manager_secret.s["maps-browser-key"].id
  secret_data = google_apikeys_key.maps_browser.key_string
}
