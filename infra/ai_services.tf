# Document AI, Vertex AI Search, Model Armor and the Translation glossary.

# --------------------------------------------------------------------------- Document AI (OCR + layout boxes)
resource "google_document_ai_processor" "ocr" {
  location     = local.loc.documentai
  type         = "OCR_PROCESSOR"
  display_name = "thula-ocr"
  depends_on   = [google_project_service.apis]
}

# --------------------------------------------------------------------------- circular archive (source PDFs)
locals {
  circular_files = fileset("${local.repo_root}/data/raw/circulars", "*.pdf")
}

resource "google_storage_bucket_object" "circulars" {
  for_each     = local.circular_files
  bucket       = google_storage_bucket.circulars.name
  name         = "circulars/${each.value}"
  source       = "${local.repo_rel}/data/raw/circulars/${each.value}"
  content_type = "application/pdf"
}

# --------------------------------------------------------------------------- Vertex AI Search (Sahaya's cited answers)
resource "google_discovery_engine_data_store" "circulars" {
  count             = var.components.search ? 1 : 0
  location          = local.loc.vertex_search
  data_store_id     = "thula-circular-archive" # new id: "thula-circulars" was deleted on 9 Dec (ids are held for hours after deletion)
  display_name      = "Thula circular archive (si/ta/en)"
  industry_vertical = "GENERIC"
  content_config    = "CONTENT_REQUIRED"
  solution_types    = ["SOLUTION_TYPE_SEARCH"]

  document_processing_config {
    default_parsing_config {
      # OCR. true (not false) on purpose: false is the zero value, the provider drops it and the empty block, and
      # the store silently falls back to digital parsing (seen 9 Dec 2026). true = OCR every page without a text
      # layer; all three circular PDFs are pure scans (pdftotext finds no text), so every page is OCR'd.
      ocr_parsing_config {
        use_native_text = true
      }
    }
  }
  depends_on = [google_project_service.apis]
}

resource "google_discovery_engine_search_engine" "circulars" {
  count             = var.components.search ? 1 : 0
  engine_id         = "thula-circular-archive"
  collection_id     = "default_collection"
  location          = local.loc.vertex_search
  display_name      = "Thula circulars"
  industry_vertical = "GENERIC"
  data_store_ids    = [google_discovery_engine_data_store.circulars[0].data_store_id]
  search_engine_config {
    search_tier    = "SEARCH_TIER_ENTERPRISE"
    search_add_ons = ["SEARCH_ADD_ON_LLM"] # answers with citations
  }
  common_config {
    company_name = "Thula"
  }
}

# The Vertex AI Search service agent reads the bucket's metadata and PDFs and writes import error reports under
# search-import-errors/. Granted on this bucket only; without an error location the import tries to create its
# own bucket. legacyBucketReader = storage.buckets.get + objects.list (the import checks the bucket first).
resource "google_storage_bucket_iam_member" "search_agent_circulars" {
  for_each = var.components.search ? toset(["roles/storage.legacyBucketReader", "roles/storage.objectViewer", "roles/storage.objectCreator"]) : toset([])
  bucket   = google_storage_bucket.circulars.name
  role     = each.value
  member   = "serviceAccount:${google_project_service_identity.agents["discoveryengine.googleapis.com"].email}"
}

resource "terraform_data" "search_import" {
  count            = var.components.search ? 1 : 0
  triggers_replace = [for k, o in google_storage_bucket_object.circulars : o.md5hash]

  provisioner "local-exec" {
    command = "bash ${local.repo_root}/scripts/search-import.sh ${var.project_id} ${local.loc.vertex_search} ${google_discovery_engine_data_store.circulars[0].data_store_id} gs://${google_storage_bucket.circulars.name}/circulars/*.pdf"
  }
  depends_on = [google_discovery_engine_search_engine.circulars, google_storage_bucket_iam_member.search_agent_circulars]
}

# --------------------------------------------------------------------------- Model Armor (prompt, response, upload screening)
resource "google_model_armor_template" "default" {
  location    = local.loc.model_armor
  template_id = "thula-default"

  filter_config {
    pi_and_jailbreak_filter_settings {
      filter_enforcement = "ENABLED"
      confidence_level   = "MEDIUM_AND_ABOVE"
    }
    # Malicious URI filter: not offered in asia-south1 (CAPABILITY_NOT_SUPPORTED, Dec 2026).
    sdp_settings {
      basic_config {
        filter_enforcement = "ENABLED"
      }
    }
    rai_settings {
      dynamic "rai_filters" {
        for_each = ["HATE_SPEECH", "HARASSMENT", "SEXUALLY_EXPLICIT", "DANGEROUS"]
        content {
          filter_type      = rai_filters.value
          confidence_level = "MEDIUM_AND_ABOVE"
        }
      }
    }
  }
  template_metadata {
    log_sanitize_operations = true
    # multi-language detection is not available in limited-support regions such as asia-south1
  }
  depends_on = [google_project_service.apis]
}

# --------------------------------------------------------------------------- Translation glossary (official terms)
locals {
  glossary_id   = "thula-terms"
  glossary_src  = "${local.repo_rel}/data/glossary/terms.csv"
  glossary_rows = fileexists(local.glossary_src) ? csvdecode(file(local.glossary_src)) : []
  # Cloud Translation equivalent-term format: header of language codes only.
  glossary_csv = join("\n", concat(["en,si,ta"], [
    for r in local.glossary_rows : join(",", [for l in ["en", "si", "ta"] : "\"${replace(r[l], "\"", "\"\"")}\""])
    if try(r.en, "") != "" && try(r.si, "") != "" && try(r.ta, "") != ""
  ]))
}

resource "google_storage_bucket_object" "glossary" {
  count        = length(local.glossary_rows) > 0 ? 1 : 0
  bucket       = google_storage_bucket.circulars.name
  name         = "glossary/thula-terms.csv"
  content      = local.glossary_csv
  content_type = "text/csv"
}

resource "terraform_data" "glossary" {
  count            = length(local.glossary_rows) > 0 ? 1 : 0
  triggers_replace = [google_storage_bucket_object.glossary[0].md5hash]

  provisioner "local-exec" {
    command = "bash ${local.repo_root}/scripts/glossary.sh ${var.project_id} ${local.loc.translation} ${local.glossary_id} gs://${google_storage_bucket.circulars.name}/${google_storage_bucket_object.glossary[0].name} en,si,ta"
  }
  depends_on = [google_project_service.apis]
}
