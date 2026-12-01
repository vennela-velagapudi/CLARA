"""Dedicated local Ollama HTTP client for CLARA.

Privacy & reliability guarantees:
- Connects ONLY to the configured local Ollama runtime (blocks non-local URLs
  when `ALLOW_EXTERNAL_LLM=false`).
- Supports structured JSON generation with Pydantic schema validation.
- Handles connection failures, timeouts, HTTP errors, and malformed responses
  cleanly without leaking clinical payloads or credentials into logs.
"""

from __future__ import annotations

import json
import threading
from typing import Any, TypeVar
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ValidationError

from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import LLMServiceError
from backend.core.logging import get_logger
from backend.schemas.health import LLMHealthResponse

logger = get_logger("llm.ollama")

ModelT = TypeVar("ModelT", bound=BaseModel)
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_IN_FLIGHT_LOCK = threading.Lock()
_IN_FLIGHT_OPERATIONS: set[str] = set()


def _model_matches(configured: str, installed_names: list[str]) -> bool:
    """Match configured model name against Ollama tag list (handling optional :latest)."""
    if configured in installed_names:
        return True
    if ":" not in configured and f"{configured}:latest" in installed_names:
        return True
    return False


class OllamaClient:
    """Local Ollama API client with health checks and structured JSON generation."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings or get_app_settings()
        self._external_client = http_client
        self._enforce_local_endpoint()

    def _enforce_local_endpoint(self) -> None:
        parsed = urlparse(self.settings.ollama_base_url)
        host = (parsed.hostname or "").lower()
        if not self.settings.allow_external_llm and host not in _LOCAL_HOSTS:
            raise LLMServiceError(
                "Configured OLLAMA_BASE_URL points to a non-local host while ALLOW_EXTERNAL_LLM=false.",
                code="external_llm_blocked",
            )

    def _base_url(self) -> str:
        return self.settings.ollama_base_url.rstrip("/")

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        timeout: float | None = None,
        connect_timeout: float | None = None,
    ) -> dict[str, Any]:
        url = f"{self._base_url()}{path}"
        read_timeout = timeout if timeout is not None else self.settings.llm_timeout_seconds
        eff_connect = (
            connect_timeout
            if connect_timeout is not None
            else min(self.settings.llm_connect_timeout_seconds, read_timeout)
        )
        effective_timeout = httpx.Timeout(
            connect=eff_connect,
            read=read_timeout,
            write=min(15.0, read_timeout),
            pool=eff_connect,
        )

        try:
            if self._external_client is not None:
                resp = self._external_client.request(
                    method,
                    url,
                    json=json_body,
                    timeout=effective_timeout,
                )
            else:
                with httpx.Client(timeout=effective_timeout) as client:
                    resp = client.request(method, url, json=json_body)
            resp.raise_for_status()
            payload = resp.json()
        except httpx.TimeoutException:
            logger.warning(
                "Ollama request to %s timed out (connect=%.1fs, read=%.1fs).",
                path,
                eff_connect,
                read_timeout,
            )
            raise LLMServiceError(
                "Local Ollama service timed out while processing the request.",
                code="llm_timeout",
            ) from None
        except httpx.RequestError:
            logger.warning("Ollama service unreachable at %s.", self._base_url())
            raise LLMServiceError(
                "Local Ollama service is unreachable. Verify that Ollama is running locally.",
                code="llm_unreachable",
            ) from None
        except httpx.HTTPStatusError as exc:
            logger.warning("Ollama returned HTTP %s for %s.", exc.response.status_code, path)
            raise LLMServiceError(
                f"Local Ollama service returned HTTP {exc.response.status_code}.",
                code="llm_http_error",
            ) from None
        except ValueError:
            logger.warning("Ollama returned non-JSON payload for %s.", path)
            raise LLMServiceError(
                "Local Ollama service returned malformed JSON.",
                code="llm_invalid_json",
            ) from None

        if not isinstance(payload, dict):
            raise LLMServiceError(
                "Local Ollama service returned an unexpected payload type.",
                code="llm_invalid_payload",
            )
        return payload

    def check_health(self, *, timeout: float = 5.0) -> LLMHealthResponse:
        """Inspect local Ollama reachability and whether configured models are installed."""
        try:
            data = self._request("GET", "/api/tags", timeout=timeout)
        except LLMServiceError as exc:
            return LLMHealthResponse(
                status="unavailable",
                provider=self.settings.llm_provider,
                base_url=self._base_url(),
                reachable=False,
                configured_model=self.settings.ollama_model,
                configured_model_available=False,
                configured_embedding_model=self.settings.ollama_embedding_model,
                configured_embedding_model_available=False,
                available_models=[],
                deterministic_fallback_enabled=self.settings.enable_deterministic_fallback,
                external_llm_enabled=self.settings.allow_external_llm,
                detail=str(exc),
            )

        raw_models = data.get("models", [])
        installed_names = sorted(
            str(m.get("name"))
            for m in raw_models
            if isinstance(m, dict) and m.get("name")
        )
        llm_ready = _model_matches(self.settings.ollama_model, installed_names)
        emb_ready = _model_matches(self.settings.ollama_embedding_model, installed_names)

        if llm_ready:
            status_str = "healthy"
            detail = "Local Ollama service is reachable and configured model is available."
        else:
            status_str = "degraded"
            detail = (
                f"Local Ollama service is reachable, but configured model "
                f"'{self.settings.ollama_model}' was not found in installed models."
            )

        return LLMHealthResponse(
            status=status_str,
            provider=self.settings.llm_provider,
            base_url=self._base_url(),
            reachable=True,
            configured_model=self.settings.ollama_model,
            configured_model_available=llm_ready,
            configured_embedding_model=self.settings.ollama_embedding_model,
            configured_embedding_model_available=emb_ready,
            available_models=installed_names,
            deterministic_fallback_enabled=self.settings.enable_deterministic_fallback,
            external_llm_enabled=self.settings.allow_external_llm,
            detail=detail,
        )

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[ModelT],
        model: str | None = None,
        num_predict: int | None = None,
        operation_key: str | None = None,
    ) -> ModelT:
        """Generate a JSON response from local Ollama and validate strictly via Pydantic."""
        if operation_key:
            with _IN_FLIGHT_LOCK:
                if operation_key in _IN_FLIGHT_OPERATIONS:
                    logger.warning(
                        "Skipping duplicate concurrent Ollama request for operation=%s.",
                        operation_key,
                    )
                    raise LLMServiceError(
                        "Another local Ollama request for this patient operation is already in progress.",
                        code="llm_concurrent_busy",
                    )
                _IN_FLIGHT_OPERATIONS.add(operation_key)

        target_model = model or self.settings.ollama_model
        effective_num_predict = (
            num_predict if num_predict is not None else self.settings.ollama_num_predict
        )
        request_body: dict[str, Any] = {
            "model": target_model,
            "stream": False,
            "keep_alive": self.settings.ollama_keep_alive,
            "format": response_model.model_json_schema(),
            "options": {
                "temperature": 0.0,
                "num_ctx": self.settings.ollama_num_ctx,
                "num_predict": effective_num_predict,
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        try:
            logger.info(
                "Sending structured generation request to local Ollama (model=%s, num_ctx=%s, num_predict=%s, prompt_chars=%s).",
                target_model,
                self.settings.ollama_num_ctx,
                effective_num_predict,
                len(system_prompt) + len(user_prompt),
            )
            data = self._request("POST", "/api/chat", json_body=request_body)
        finally:
            if operation_key:
                with _IN_FLIGHT_LOCK:
                    _IN_FLIGHT_OPERATIONS.discard(operation_key)

        message = data.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise LLMServiceError(
                "Local Ollama returned an empty completion message.",
                code="llm_empty_response",
            )

        try:
            parsed_json = json.loads(content)
        except json.JSONDecodeError:
            raise LLMServiceError(
                "Local Ollama completion was not valid JSON.",
                code="llm_invalid_json",
            ) from None

        try:
            return response_model.model_validate(parsed_json)
        except ValidationError:
            raise LLMServiceError(
                "Local Ollama JSON output failed structured schema validation.",
                code="llm_schema_validation_failed",
            ) from None
