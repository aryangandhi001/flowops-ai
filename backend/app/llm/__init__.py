"""Provider-neutral LLM access: contract, adapters, structured calls, persistence."""

from app.core.config import Settings
from app.llm.base import LlmClient
from app.llm.openai_compat import OpenAICompatibleClient
from app.llm.scripted import ScriptedClient


def client_from_settings(settings: Settings) -> LlmClient | None:
    """``None`` means "no LLM": every agent task then takes its deterministic fallback."""
    match settings.llm_provider:
        case "none":
            return None
        case "scripted":
            return ScriptedClient()
        case "openai_compatible":
            return OpenAICompatibleClient(
                base_url=settings.llm_base_url, model=settings.llm_model,
                api_key=settings.llm_api_key.get_secret_value(),
                timeout=settings.llm_timeout_seconds)
        case "anthropic":
            from app.llm.anthropic_adapter import AnthropicClient  # optional extra
            return AnthropicClient(model=settings.llm_model,
                                   api_key=settings.llm_api_key.get_secret_value(),
                                   timeout=settings.llm_timeout_seconds)
    raise ValueError(f"unknown LLM provider {settings.llm_provider!r}")
