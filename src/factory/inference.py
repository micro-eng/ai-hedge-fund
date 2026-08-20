"""Local-first inference. Cloud LLM APIs are not the trading path."""

from __future__ import annotations

import os

LOCAL_PROVIDERS = {"ollama", "mlx", "llamacpp", "lmstudio"}
FORBIDDEN_HINTS = ("openrouter", "openai", "anthropic", "groq", "gemini", "deepseek")


class CloudInferenceBlocked(RuntimeError):
    pass


def assert_local_inference(provider: str | None = None) -> str:
    """Refuse OpenRouter and other metered APIs on the fund process.

    The M5 Mac runs Ollama (or MLX / llama.cpp). Analyst features are local.
    Quantity is never an LLM output regardless of provider.
    """
    raw = (provider or os.environ.get("FUND_INFERENCE_PROVIDER") or "ollama").strip().lower()
    if raw in LOCAL_PROVIDERS:
        return raw
    if any(hint in raw for hint in FORBIDDEN_HINTS):
        raise CloudInferenceBlocked(
            f"Provider {provider!r} is not allowed on the AUD fund path. "
            "Run Ollama on the M5 (OLLAMA_FLEET) alongside HIVE."
        )
    for key in ("OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GROQ_API_KEY"):
        if os.environ.get(key) and raw not in LOCAL_PROVIDERS:
            raise CloudInferenceBlocked(
                f"{key} is set and provider {raw!r} is not local. Unset cloud keys for the fund process."
            )
    raise CloudInferenceBlocked(f"Unknown inference provider {provider!r}. Use ollama.")
