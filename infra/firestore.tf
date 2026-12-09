resource "google_firestore_database" "main" {
  name                    = "(default)"
  location_id             = local.loc.firestore
  type                    = "FIRESTORE_NATIVE"
  concurrency_mode        = "OPTIMISTIC"
  delete_protection_state = "DELETE_PROTECTION_ENABLED"
  depends_on              = [google_project_service.apis]
}

# Clause vectors for the Policy Compiler (Gemini Embedding, truncated to 768 dims; Firestore max is 2048).
resource "google_firestore_index" "clause_vectors" {
  database   = google_firestore_database.main.name
  collection = "clauses"
  fields {
    field_path = "language"
    order      = "ASCENDING"
  }
  # Firestore adds __name__ to every composite index; declaring it keeps plans clean.
  fields {
    field_path = "__name__"
    order      = "ASCENDING"
  }
  fields {
    field_path = "embedding"
    vector_config {
      dimension = 768
      flat {}
    }
  }
}
