"""Thin LLM provider layer (Anthropic / OpenAI-compatible) over httpx, with timeouts and retries."""
import asyncio
from typing import Protocol

import httpx

from app.config import get_settings

DEFAULT_MAX_TOKENS = 4000  # reasoning models spend part of this on thinking tokens


class LLMError(Exception):
    pass


class LLMRejected(LLMError):
    """The provider rejected the request (4xx other than 429). Not retried inside _post."""


class LLMClient(Protocol):
    provider: str
    model: str

    async def complete(self, system: str, user: str, *, max_tokens: int = DEFAULT_MAX_TOKENS) -> str: ...


def _provider_message(r: httpx.Response) -> str:
    """Short error text from the provider's JSON body, e.g. 'json_validate_failed: ...' (no secrets in it)."""
    try:
        err = r.json().get("error")
        if isinstance(err, dict):
            msg = err.get("message") or ""
            failed = err.get("failed_generation")  # Groq: what the model actually produced
            if failed:
                msg = f"{msg} | failed_generation: {str(failed)[:300]}"
        else:
            msg = err
        return f": {str(msg)[:600]}" if msg else ""
    except Exception:  # noqa: BLE001
        return ""


async def _post(url: str, headers: dict, payload: dict, timeout: float, retries: int = 2) -> dict:
    last: Exception | None = None
    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt in range(retries + 1):
            try:
                r = await client.post(url, headers=headers, json=payload)
                if r.status_code == 429 or r.status_code >= 500:
                    raise LLMError(f"LLM provider returned HTTP {r.status_code}{_provider_message(r)}")
                if r.status_code >= 400:
                    raise LLMRejected(f"LLM request rejected (HTTP {r.status_code}{_provider_message(r)})")
                return r.json()
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last = LLMError(f"LLM request failed: {type(exc).__name__}")
            except LLMRejected:
                raise  # not retried here; callers may retry with different settings
            except LLMError as exc:
                last = exc
            if attempt < retries:
                await asyncio.sleep(1.5 * (attempt + 1))
    raise last or LLMError("LLM request failed")


class AnthropicClient:
    provider = "anthropic"

    def __init__(self, api_key: str, model: str, base_url: str = "", timeout: float = 60.0):
        self.api_key, self.model, self.timeout = api_key, model, timeout
        self.url = (base_url or "https://api.anthropic.com").rstrip("/") + "/v1/messages"

    async def complete(self, system: str, user: str, *, max_tokens: int = DEFAULT_MAX_TOKENS) -> str:
        data = await _post(
            self.url,
            {"x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            {"model": self.model, "max_tokens": max_tokens, "system": system,
             "messages": [{"role": "user", "content": user}]},
            self.timeout,
        )
        try:
            if data.get("stop_reason") == "max_tokens":
                raise LLMError(f"LLM output truncated (stop_reason=max_tokens, max_tokens={max_tokens})")
            return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
        except (KeyError, TypeError, AttributeError):
            raise LLMError("Unexpected response shape from LLM provider")


class OpenAIClient:
    provider = "openai"

    def __init__(self, api_key: str, model: str, base_url: str = "", timeout: float = 60.0):
        self.api_key, self.model, self.timeout = api_key, model, timeout
        self.url = (base_url or "https://api.openai.com").rstrip("/") + "/v1/chat/completions"
        self.extra: dict = {}  # extra request fields for OpenAI-compatible providers

    async def complete(self, system: str, user: str, *, max_tokens: int = DEFAULT_MAX_TOKENS) -> str:
        data = await _post(
            self.url,
            {"Authorization": f"Bearer {self.api_key}", "content-type": "application/json"},
            {"model": self.model, "max_tokens": max_tokens, **self.extra,
             "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
            self.timeout,
        )
        try:
            choice = data["choices"][0]
            if choice.get("finish_reason") == "length":
                raise LLMError(f"LLM output truncated (finish_reason=length, max_tokens={max_tokens})")
            return choice["message"]["content"] or ""
        except (KeyError, IndexError, TypeError, AttributeError):
            raise LLMError("Unexpected response shape from LLM provider")


class GroqClient(OpenAIClient):
    """Groq API (free tier available). It speaks the OpenAI chat protocol, so only the default endpoint differs."""
    provider = "groq"

    def __init__(self, api_key: str, model: str, base_url: str = "", timeout: float = 60.0):
        super().__init__(api_key, model, base_url or "https://api.groq.com/openai", timeout)
        self.extra = {"response_format": {"type": "json_object"}}  # every caller in this app asks for JSON
        if model.startswith("openai/gpt-oss"):
            # gpt-oss "thinks" first; thinking tokens count against max_tokens and can cut the JSON short.
            self.extra["reasoning_effort"] = "low"
        elif model.startswith("qwen/"):
            # Qwen thinks by default and puts the thinking in the reply text, which breaks JSON parsing.
            self.extra["reasoning_effort"] = "none"


def get_llm_client() -> LLMClient | None:
    """FastAPI dependency. None when no provider is configured (research stays deterministic)."""
    s = get_settings()
    if not (s.llm_provider and s.llm_api_key and s.llm_model):
        return None
    cls = {"anthropic": AnthropicClient, "openai": OpenAIClient, "groq": GroqClient}.get(s.llm_provider.lower())
    if cls is None:
        return None
    return cls(s.llm_api_key, s.llm_model, s.llm_base_url, s.llm_timeout_seconds)