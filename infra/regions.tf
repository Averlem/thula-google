# Where each service runs. Default is var.region (asia-south1, Mumbai).
# Exceptions are listed here so the privacy notice and README can quote them (checked 8 Dec 2026).
locals {
  loc = {
    run       = var.region
    firestore = var.region
    bigquery  = var.region
    storage   = var.region
    artifacts = var.region
    scheduler = var.region
    secrets   = var.region

    # Agent Engine Runtime, Sessions and Memory Bank list asia-south1 (cloud.google.com/agent-builder/locations).
    agent_engine = var.region
    # Model Armor: asia-south1 is a "limited feature support" region; fall back to "us" if a filter we need is missing.
    model_armor = var.region

    # EXCEPTION: Document AI single regions (incl. asia-south1) need a Single Region Request Form approval.
    documentai = "us"
    # EXCEPTION: Vertex AI Search data stores are global / us / eu only.
    vertex_search = "global"
    # EXCEPTION: latest Gemini models are served from the global endpoint.
    gemini = "global"
    # EXCEPTION: Translation glossaries + Translation LLM, documented in us-central1.
    translation = "us-central1"
    # EXCEPTION: Chirp lists si-LK in asia-southeast1 (project doc §5.2). Voice notes may be processed in Singapore.
    speech_si = "asia-southeast1"
  }
}
