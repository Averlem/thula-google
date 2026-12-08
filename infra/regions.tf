# Where each service runs. Default is var.region (asia-south1, Mumbai).
# Exceptions are listed here so the privacy notice and the README can quote them.
# Every value marked VERIFY is checked against the live docs/APIs before first apply.
locals {
  loc = {
    run           = var.region
    firestore     = var.region
    bigquery      = var.region
    storage       = var.region
    artifacts     = var.region
    scheduler     = var.region
    secrets       = var.region
    documentai    = "us"              # VERIFY: processor locations; doc claims asia-south1 exists for Enterprise OCR
    vertex_search = "global"          # Vertex AI Search data stores are global / us / eu only
    gemini        = "global"          # VERIFY: latest Flash models are typically served from the global endpoint
    agent_engine  = "asia-southeast1" # VERIFY: Agent Engine + Memory Bank region list
    model_armor   = "asia-south1"     # VERIFY
    translation   = "us-central1"     # VERIFY: glossaries and Translation LLM location
    speech_si     = "asia-southeast1" # Chirp si-LK is listed in asia-southeast1 (project doc §5.2)
  }
}
