"""Model provider for writing cover letters. Three choices: an
openai-compatible endpoint, a local ollama, or none (use the template)."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from .config import LLM as LLMConfig
from .config import secret


class LLMError(RuntimeError):
    pass


@dataclass
class LLM:
    config: LLMConfig

    @property
    def provider(self) -> str:
        return (self.config.provider or "none").lower()

    @property
    def enabled(self) -> bool:
        if self.provider in ("", "none", "off"):
            return False
        if self.provider == "ollama":
            return True
        return bool(secret(self.config.api_key_env))

    def who(self) -> str:
        if not self.enabled:
            return "template"
        return f"{self.provider}:{self.config.model}"

    def complete(self, system: str, user: str) -> str:
        if not self.enabled:
            raise LLMError("provider is not enabled")
        if self.provider == "ollama":
            return self._ollama(system, user)
        return self._openai(system, user)

    def _openai(self, system: str, user: str) -> str:
        key = secret(self.config.api_key_env)
        if not key:
            raise LLMError(f"{self.config.api_key_env} is empty")
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": self.config.model,
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        try:
            with httpx.Client(timeout=self.config.timeout) as client:
                response = client.post(
                    url, json=payload, headers={"Authorization": f"Bearer {key}"}
                )
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPStatusError as exc:
            raise LLMError(f"{exc.response.status_code}: {exc.response.text[:200]}") from exc
        except httpx.HTTPError as exc:
            raise LLMError(str(exc)) from exc
        try:
            return data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError) as exc:
            raise LLMError(f"unrecognised response: {str(data)[:200]}") from exc

    def _ollama(self, system: str, user: str) -> str:
        base = self.config.base_url.rstrip("/")
        if not base.endswith("/api"):
            base = "http://127.0.0.1:11434/api"
        url = base + "/chat"
        payload = {
            "model": self.config.model,
            "stream": False,
            "options": {"temperature": self.config.temperature},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        try:
            with httpx.Client(timeout=self.config.timeout) as client:
                response = client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPError as exc:
            raise LLMError(f"ollama: {exc}") from exc
        return (data.get("message") or {}).get("content", "").strip()
