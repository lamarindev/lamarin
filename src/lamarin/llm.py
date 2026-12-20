"""Model provider for writing cover letters. Three choices: an
openai-compatible endpoint, a local ollama, or none (use the template)."""

from __future__ import annotations

import time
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

    def complete(
        self,
        system: str,
        user: str,
        timeout: float | None = None,
        temperature: float | None = None,
    ) -> str:
        if not self.enabled:
            raise LLMError("provider is not enabled")
        if self.provider == "ollama":
            return self._ollama(system, user, timeout, temperature)
        return self._openai(system, user, timeout, temperature)

    def probe(self, timeout: float = 20.0) -> tuple[bool, str]:
        """One small round trip, so setup can report a working key instead of hoping."""
        if not self.enabled:
            if self.provider == "ollama":
                return False, "ollama needs to be running"
            return False, f"{self.config.api_key_env} is empty"
        started = time.monotonic()
        try:
            reply = self.complete(
                "You are a connectivity check. Reply with one word.",
                "Reply with the single word: ok",
                timeout=timeout,
            )
        except LLMError as exc:
            return False, str(exc)[:200]
        elapsed = int((time.monotonic() - started) * 1000)
        if not reply:
            return False, f"{self.who()} returned an empty reply"
        return True, f"{self.who()} answered in {elapsed} ms: {' '.join(reply.split())[:60]}"

    def _openai(
        self,
        system: str,
        user: str,
        timeout: float | None = None,
        temperature: float | None = None,
    ) -> str:
        key = secret(self.config.api_key_env)
        if not key:
            raise LLMError(f"{self.config.api_key_env} is empty")
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        model = self.config.model or ""
        # gpt-5/6 and the o-series renamed max_tokens; older models still want max_tokens
        new_style = model.lower().startswith(("gpt-5", "gpt-6", "o1", "o3", "o4"))
        payload: dict = {
            "model": model,
            "temperature": self.config.temperature if temperature is None else temperature,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if new_style:
            payload["max_completion_tokens"] = max(int(self.config.max_tokens), 1200)
            # reasoning models spend completion budget thinking; low keeps it fast
            payload["reasoning_effort"] = "low"
        else:
            payload["max_tokens"] = self.config.max_tokens
        try:
            with httpx.Client(timeout=timeout or self.config.timeout) as client:
                response = client.post(
                    url, json=payload, headers={"Authorization": f"Bearer {key}"}
                )
                status_code = getattr(response, "status_code", 200)
                body_text = getattr(response, "text", "")
                if status_code == 400 and "max_completion_tokens" in body_text:
                    payload.pop("max_tokens", None)
                    payload["max_completion_tokens"] = max(int(self.config.max_tokens), 1200)
                    response = client.post(
                        url, json=payload, headers={"Authorization": f"Bearer {key}"}
                    )
                    status_code = getattr(response, "status_code", 200)
                    body_text = getattr(response, "text", "")
                if status_code == 400 and "temperature" in body_text:
                    payload.pop("temperature", None)
                    response = client.post(
                        url, json=payload, headers={"Authorization": f"Bearer {key}"}
                    )
                    status_code = getattr(response, "status_code", 200)
                    body_text = getattr(response, "text", "")
                if status_code == 400 and "reasoning_effort" in body_text:
                    payload.pop("reasoning_effort", None)
                    response = client.post(
                        url, json=payload, headers={"Authorization": f"Bearer {key}"}
                    )
                response.raise_for_status()
                data = response.json()
                choice = (data.get("choices") or [{}])[0]
                if (
                    new_style
                    and choice.get("finish_reason") == "length"
                    and not (choice.get("message") or {}).get("content")
                ):
                    # the budget went to reasoning; ask again with more room
                    payload["max_completion_tokens"] = min(
                        6000, int(payload.get("max_completion_tokens", 1200)) * 2
                    )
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

    def _ollama(
        self,
        system: str,
        user: str,
        timeout: float | None = None,
        temperature: float | None = None,
    ) -> str:
        base = self.config.base_url.rstrip("/")
        if not base.endswith("/api"):
            base = "http://127.0.0.1:11434/api"
        url = base + "/chat"
        payload = {
            "model": self.config.model,
            "stream": False,
            "options": {
                "temperature": self.config.temperature if temperature is None else temperature
            },
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        try:
            with httpx.Client(timeout=timeout or self.config.timeout) as client:
                response = client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPError as exc:
            raise LLMError(f"ollama: {exc}") from exc
        return (data.get("message") or {}).get("content", "").strip()
