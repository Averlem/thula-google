# ADK agents on Vertex AI Agent Engine, deployed from the agents/ folder (inline source archive).
# agents/Dockerfile present -> Agent Engine builds that image (image_spec); otherwise python_spec.
data "external" "agents_src" {
  count   = var.components.agents ? 1 : 0
  program = ["bash", "${local.repo_root}/scripts/agents-archive.sh", local.repo_root]
}

locals {
  agents_on    = var.components.agents && try(data.external.agents_src[0].result.sha, "missing") != "missing"
  agents_image = fileexists("${local.repo_root}/agents/Dockerfile")
  agents_env = {
    THULA_MODE           = "cloud"
    THULA_API_URL        = local.api_url
    THULA_MODEL_FLASH    = var.models.flash
    THULA_MODEL_FALLBACK = var.models.fallback
    # Gemini is called on its own endpoint (global), not Agent Engine's region (GOOGLE_CLOUD_LOCATION).
    THULA_GEMINI_LOCATION = local.loc.gemini
    # GOOGLE_CLOUD_PROJECT / GOOGLE_CLOUD_LOCATION / GOOGLE_CLOUD_AGENT_ENGINE_ID are injected by Agent Engine
    # (reserved names); the values below are Thula's own copies for code that needs them explicitly.
    THULA_PROJECT              = var.project_id
    THULA_AGENT_LOCATION       = local.loc.agent_engine
    GOOGLE_GENAI_USE_VERTEXAI  = "true"
    THULA_MODEL_ARMOR_TEMPLATE = google_model_armor_template.default.template_id
    THULA_MODEL_ARMOR_LOCATION = local.loc.model_armor
    THULA_RULEBOOK             = "nttp-2007"
  }
}

resource "google_vertex_ai_reasoning_engine" "agents" {
  count        = local.agents_on ? 1 : 0
  display_name = "thula-agents"
  description  = "Thula ADK agents: orchestrator, Sahaya, policy compiler, planner, explainer, auditor, ... (source sha ${data.external.agents_src[0].result.sha})"
  region       = local.loc.agent_engine

  spec {
    agent_framework = "google-adk"
    service_account = google_service_account.sa["agents"].email
    # The methods the container serves (generated from ADK's own deploy list; agents/tests check they match).
    # Without them the engine's :query / :streamQuery calls fail.
    class_methods = jsonencode(jsondecode(file("${local.repo_root}/agents/class_methods.json")))

    source_code_spec {
      inline_source {
        source_archive = data.external.agents_src[0].result.b64
      }
      dynamic "image_spec" {
        for_each = local.agents_image ? [1] : []
        content {}
      }
      dynamic "python_spec" {
        for_each = local.agents_image ? [] : [1]
        content {
          entrypoint_module = var.agents_entrypoint.module
          entrypoint_object = var.agents_entrypoint.object
          requirements_file = "requirements.txt"
          version           = "3.12"
        }
      }
    }

    deployment_spec {
      min_instances         = var.agent_engine_min_instances
      max_instances         = 2
      container_concurrency = 8
      resource_limits       = { cpu = "2", memory = "4Gi" }
      dynamic "env" {
        for_each = local.agents_env
        content {
          name  = env.key
          value = env.value
        }
      }
    }
  }
  depends_on = [google_project_iam_member.sa, google_project_service_identity.agents]
}

# The agents call thula-api, which is private (IAM only) unless public_access = true: they need this invoker grant.
resource "google_cloud_run_v2_service_iam_member" "agents_invoke_api" {
  name     = google_cloud_run_v2_service.api.name
  location = google_cloud_run_v2_service.api.location
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.sa["agents"].email}"
}
