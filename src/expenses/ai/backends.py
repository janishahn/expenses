"""Server-wide AI backends from EXPENSES_AI_* and the pydantic-ai models they serve."""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

from expenses.core.config import AIBackend

if TYPE_CHECKING:
    from openai import OpenAI
    from pydantic_ai.models import Model


def build_model(backend: AIBackend, model_name: str) -> Model:
    match backend.kind:
        case "anthropic":
            from pydantic_ai.models.anthropic import AnthropicModel
            from pydantic_ai.providers.anthropic import AnthropicProvider

            return AnthropicModel(
                model_name,
                provider=AnthropicProvider(
                    api_key=backend.api_key, base_url=backend.base_url
                ),
            )
        case "openai":
            from pydantic_ai.models.openai import OpenAIResponsesModel
            from pydantic_ai.providers.openai import OpenAIProvider

            return OpenAIResponsesModel(
                model_name,
                provider=OpenAIProvider(
                    base_url=backend.base_url, api_key=backend.api_key
                ),
            )
        case "openrouter":
            from pydantic_ai.models.openrouter import OpenRouterModel
            from pydantic_ai.providers.openrouter import OpenRouterProvider

            return OpenRouterModel(
                model_name, provider=OpenRouterProvider(api_key=backend.api_key)
            )
        case "openai-compatible":
            from pydantic_ai.models.openai import OpenAIChatModel
            from pydantic_ai.providers.openai import OpenAIProvider

            return OpenAIChatModel(
                model_name,
                provider=OpenAIProvider(
                    base_url=backend.base_url, api_key=backend.api_key or None
                ),
            )


def _openai_client(
    backend: AIBackend, *, timeout: float = 20, max_retries: int = 2
) -> OpenAI:
    from openai import OpenAI

    base_url = (
        "https://openrouter.ai/api/v1"
        if backend.kind == "openrouter"
        else backend.base_url
    )
    return OpenAI(
        base_url=base_url,
        api_key=backend.api_key or "api-key-not-set",
        timeout=timeout,
        max_retries=max_retries,
    )


def list_models(backend: AIBackend) -> list[dict[str, str]]:
    if backend.kind == "anthropic":
        from anthropic import Anthropic

        with Anthropic(
            api_key=backend.api_key, base_url=backend.base_url, timeout=20
        ) as client:
            return [
                {"id": model.id, "name": model.display_name or model.id}
                for model in client.models.list(limit=100)
            ]

    with _openai_client(backend) as client:
        models = list(client.models.list())
    return sorted(
        ({"id": model.id, "name": model.id} for model in models),
        key=lambda model: model["id"],
    )


def reads_images(backend: AIBackend, model_name: str) -> bool | None:
    """Whether the model accepts images, as its backend reports it. None when the
    backend doesn't say or can't be reached."""
    import anthropic
    import openai

    try:
        return _reads_images(backend, model_name)
    # The SDKs don't validate responses, so an unexpected body raises AttributeError.
    except (anthropic.APIError, openai.APIError, AttributeError):
        return None


@cache
def _reads_images(backend: AIBackend, model_name: str) -> bool | None:
    if backend.kind == "anthropic":
        from anthropic import Anthropic

        # Every Assistant request asks until a lookup succeeds, so a down backend
        # fails fast.
        with Anthropic(
            api_key=backend.api_key,
            base_url=backend.base_url,
            timeout=5,
            max_retries=0,
        ) as client:
            capabilities = client.models.retrieve(model_name).capabilities
        return None if capabilities is None else capabilities.image_input.supported
    if backend.kind == "openai":
        # OpenAI's model list names no input types.
        return None
    # OpenRouter lists each model's input types; an OpenAI-compatible server may
    # list them the same way.
    with _openai_client(backend, timeout=5, max_retries=0) as client:
        for model in client.models.list():
            if model.id != model_name:
                continue
            architecture = (model.model_extra or {}).get("architecture")
            modalities = (
                architecture.get("input_modalities")
                if isinstance(architecture, dict)
                else None
            )
            return "image" in modalities if isinstance(modalities, list) else None
    return None
