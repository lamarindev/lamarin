"""Named model providers, so setup does not ask for a base URL from memory.

Every preset speaks the OpenAI chat completions shape except ollama, which has its
own endpoint. A name outside this table is still accepted: it is routed like an
OpenAI compatible endpoint and the missing fields are asked for.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    name: str
    label: str
    base_url: str
    model: str
    key_env: str
    needs_key: bool = True
    note: str = ""


PRESETS: dict[str, Provider] = {
    "openrouter": Provider(
        "openrouter",
        "OpenRouter",
        "https://openrouter.ai/api/v1",
        "openrouter/auto",
        "OPENROUTER_API_KEY",
        note="one key, most models",
    ),
    "deepseek": Provider(
        "deepseek",
        "DeepSeek",
        "https://api.deepseek.com/v1",
        "deepseek-chat",
        "DEEPSEEK_API_KEY",
        note="cheap, good Indonesian",
    ),
    "openai": Provider(
        "openai",
        "OpenAI",
        "https://api.openai.com/v1",
        "gpt-4o-mini",
        "OPENAI_API_KEY",
    ),
    "groq": Provider(
        "groq",
        "Groq",
        "https://api.groq.com/openai/v1",
        "llama-3.3-70b-versatile",
        "GROQ_API_KEY",
        note="fast, free tier",
    ),
    "ollama": Provider(
        "ollama",
        "Ollama",
        "http://127.0.0.1:11434/api",
        "llama3.1",
        "",
        needs_key=False,
        note="local, no key",
    ),
    "custom": Provider(
        "custom",
        "Custom endpoint",
        "",
        "",
        "OPENAI_API_KEY",
        note="any OpenAI compatible URL",
    ),
}

NAMES: tuple[str, ...] = tuple(PRESETS)


def get(name: str) -> Provider | None:
    return PRESETS.get((name or "").strip().lower())


def spec(
    name: str,
    base_url: str = "",
    model: str = "",
    key_env: str = "",
) -> Provider:
    """Merge what the user typed over the preset, so a blank field keeps the default."""
    clean = (name or "").strip().lower()
    preset = get(clean) or Provider(clean, clean, "", "", key_env or "OPENAI_API_KEY")
    return Provider(
        name=preset.name,
        label=preset.label,
        base_url=base_url or preset.base_url,
        model=model or preset.model,
        key_env=key_env or preset.key_env,
        needs_key=preset.needs_key,
        note=preset.note,
    )
