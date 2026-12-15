from __future__ import annotations

from config import AppConfig
from core.ai.base import BaseAIService
from core.ai.mock_service import MockAIService
from core.ai.runtime_config import AIRuntimeConfig, UsageTracker


def get_ai_service(
    config: AppConfig,
    runtime_config: AIRuntimeConfig | None = None,
    usage_tracker: UsageTracker | None = None,
) -> tuple[BaseAIService, str]:
    """Instantiate the configured AI service (Gemini or deterministic Mock)."""
    rt_cfg = (runtime_config or AIRuntimeConfig.from_env(config)).validated()
    tracker = usage_tracker or UsageTracker()

    backend = config.resolved_ai_backend()
    if backend == "gemini":
        from core.ai.gemini_service import GeminiAIService

        service = GeminiAIService(
            api_key=config.gemini_api_key,
            use_vertexai=config.use_vertexai,
            gcp_project=config.gcp_project,
            gcp_location=config.gcp_location,
            embedding_dim=config.embedding_dim,
            runtime_config=rt_cfg,
            usage_tracker=tracker,
        )
        return service, "gemini"

    return (
        MockAIService(
            embedding_dim=config.embedding_dim,
            runtime_config=rt_cfg,
            usage_tracker=tracker,
        ),
        "mock",
    )
