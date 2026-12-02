"""Unified AI provider (Ollama primary + optional Gemini fallback) for LLM chat, streaming, JSON, and embeddings."""

from __future__ import annotations

import base64
import json
import re
from typing import TYPE_CHECKING, Any

import httpx
from llama_index.core.base.embeddings.base import BaseEmbedding
from llama_index.core.base.llms.types import (
    CompletionResponse,
    CompletionResponseGen,
    LLMMetadata,
)
from llama_index.core.llms import CustomLLM

if TYPE_CHECKING:
    from backend.config import AppSettings

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_think_tags(text: str) -> str:
    """Remove Qwen3 `<think>...</think>` reasoning blocks from output text."""
    return _THINK_RE.sub("", text or "").strip()


def extract_json_block(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object cleanly after stripping `<think>` tags and code fences."""
    text = strip_think_tags(raw_text)
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("AI provider did not return a valid JSON object.")


def _ollama_chat_request(
    base_url: str,
    payload: dict[str, Any],
    timeout: float = 120.0,
) -> dict[str, Any]:
    """Call Ollama `/api/chat` and gracefully retry without `think` on older servers."""
    url = f"{base_url.rstrip('/')}/api/chat"
    resp = httpx.post(url, json=payload, timeout=timeout)
    if resp.status_code == 400 and "think" in resp.text.lower() and "think" in payload:
        fallback_payload = {k: v for k, v in payload.items() if k != "think"}
        resp = httpx.post(url, json=fallback_payload, timeout=timeout)
    if resp.status_code >= 400:
        raise RuntimeError(f"Ollama API error ({resp.status_code}): {resp.text[:300]}")
    return resp.json()


class OllamaChatLLM(CustomLLM):
    """LlamaIndex `CustomLLM` backed by Ollama `/api/chat` with streaming and Qwen3 support."""

    base_url: str = "http://localhost:11434"
    model: str = "qwen3:8b"
    temperature: float = 0.1
    context_window: int = 32768
    num_output: int = 2048
    request_timeout: float = 120.0

    @property
    def metadata(self) -> LLMMetadata:
        return LLMMetadata(
            context_window=self.context_window,
            num_output=self.num_output,
            is_chat_model=True,
            model_name=self.model,
        )

    def complete(self, prompt: str, formatted: bool = False, **kwargs: Any) -> CompletionResponse:
        del formatted, kwargs
        data = _ollama_chat_request(
            self.base_url,
            {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "think": False,
                "keep_alive": "30m",
                "options": {"temperature": self.temperature, "num_ctx": 4096},
            },
            timeout=self.request_timeout,
        )
        content = strip_think_tags((data.get("message") or {}).get("content") or "")
        return CompletionResponse(text=content)

    def stream_complete(
        self, prompt: str, formatted: bool = False, **kwargs: Any
    ) -> CompletionResponseGen:
        del formatted, kwargs
        url = f"{self.base_url.rstrip('/')}/api/chat"
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": True,
            "think": False,
            "keep_alive": "30m",
            "options": {"temperature": self.temperature, "num_ctx": 4096},
        }
        accumulated = ""
        in_think = False
        with httpx.stream("POST", url, json=payload, timeout=self.request_timeout) as resp:
            if resp.status_code >= 400:
                body = resp.read().decode("utf-8", errors="ignore")
                raise RuntimeError(f"Ollama stream error ({resp.status_code}): {body[:300]}")
            for line in resp.iter_lines():
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError:
                    continue
                delta = ((chunk.get("message") or {}).get("content") or "")
                if delta:
                    if "<think>" in delta:
                        in_think = True
                        delta = delta.split("<think>", 1)[0]
                    if in_think:
                        if "</think>" in delta:
                            in_think = False
                            delta = delta.split("</think>", 1)[1]
                        else:
                            delta = ""
                    if delta:
                        accumulated += delta
                        yield CompletionResponse(text=accumulated, delta=delta)
                if chunk.get("done"):
                    break


class OllamaEmbedding(BaseEmbedding):
    """LlamaIndex embedding adapter backed by Ollama `/api/embed` (with `/api/embeddings` fallback)."""

    base_url: str = "http://localhost:11434"
    model_name: str = "qwen3-embedding:0.6b"
    embed_batch_size: int = 32
    request_timeout: float = 120.0

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        base = self.base_url.rstrip("/")
        # Run lightweight embeddings on CPU (`num_gpu: 0`) so embedding queries never
        # evicts the larger chat model (`qwen3:8b`) out of GPU VRAM between turns.
        resp = httpx.post(
            f"{base}/api/embed",
            json={
                "model": self.model_name,
                "input": texts,
                "keep_alive": "30m",
                "options": {"num_gpu": 0},
            },
            timeout=self.request_timeout,
        )
        if resp.status_code == 404:
            # Compatibility fallback for older Ollama releases exposing `/api/embeddings`.
            out: list[list[float]] = []
            for item in texts:
                r = httpx.post(
                    f"{base}/api/embeddings",
                    json={"model": self.model_name, "prompt": item},
                    timeout=self.request_timeout,
                )
                if r.status_code >= 400:
                    raise RuntimeError(f"Ollama embedding error ({r.status_code}): {r.text[:300]}")
                out.append(r.json().get("embedding") or [])
            return out

        if resp.status_code >= 400:
            raise RuntimeError(f"Ollama embedding error ({resp.status_code}): {resp.text[:300]}")
        embeddings = resp.json().get("embeddings") or []
        if len(embeddings) != len(texts):
            raise RuntimeError(
                f"Ollama returned {len(embeddings)} embeddings for {len(texts)} inputs."
            )
        return embeddings

    def _get_query_embedding(self, query: str) -> list[float]:
        return self._embed_batch([query])[0]

    async def _aget_query_embedding(self, query: str) -> list[float]:
        return self._get_query_embedding(query)

    def _get_text_embedding(self, text: str) -> list[float]:
        return self._embed_batch([text])[0]

    def _get_text_embeddings(self, texts: list[str]) -> list[list[float]]:
        all_vecs: list[list[float]] = []
        for idx in range(0, len(texts), self.embed_batch_size):
            all_vecs.extend(self._embed_batch(texts[idx : idx + self.embed_batch_size]))
        return all_vecs


def is_ai_configured(app_settings: AppSettings) -> bool:
    """Return whether the configured primary AI provider is ready to accept requests."""
    if app_settings.active_ai_provider == "ollama":
        return bool(
            app_settings.OLLAMA_BASE_URL.strip()
            and app_settings.OLLAMA_CHAT_MODEL.strip()
            and app_settings.OLLAMA_EMBED_MODEL.strip()
        )
    key = app_settings.GOOGLE_API_KEY.strip()
    return bool(key and key != "your_google_api_key_here")


def check_ollama_status(app_settings: AppSettings) -> dict[str, Any]:
    """Probe local/remote Ollama server and report available chat/embedding models."""
    base = app_settings.OLLAMA_BASE_URL.rstrip("/")
    chat_model = app_settings.OLLAMA_CHAT_MODEL.strip()
    embed_model = app_settings.OLLAMA_EMBED_MODEL.strip()
    try:
        resp = httpx.get(f"{base}/api/tags", timeout=2.5)
        resp.raise_for_status()
        models = [str(m.get("name") or "") for m in (resp.json().get("models") or [])]
        chat_ready = any(m == chat_model or m.startswith(f"{chat_model}:") for m in models)
        embed_ready = any(m == embed_model or m.startswith(f"{embed_model}:") for m in models)
        return {
            "reachable": True,
            "base_url": base,
            "models": models,
            "chat_model_ready": chat_ready,
            "embed_model_ready": embed_ready,
        }
    except Exception as exc:
        return {
            "reachable": False,
            "base_url": base,
            "models": [],
            "chat_model_ready": False,
            "embed_model_ready": False,
            "error": str(exc),
        }


def _normalize_gemini_model_path(model: str, default_model: str = "models/gemini-2.5-flash") -> str:
    clean = (model or "").strip() or default_model
    return clean if clean.startswith("models/") else f"models/{clean}"


def _gemini_model_path(app_settings: AppSettings) -> str:
    return _normalize_gemini_model_path(app_settings.GEMINI_MODEL, "models/gemini-2.5-flash")


def _extract_gemini_text(payload: dict[str, Any]) -> str:
    candidates = payload.get("candidates") or []
    if not candidates:
        return ""
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts if p.get("text"))


class GeminiChatLLM(CustomLLM):
    """LlamaIndex `CustomLLM` backed by Gemini v1beta REST API over `httpx` (avoids grpc/cygrpc)."""

    api_key: str = ""
    model: str = "models/gemini-2.5-flash"
    temperature: float = 0.1
    context_window: int = 1048576
    num_output: int = 4096
    request_timeout: float = 90.0

    @property
    def metadata(self) -> LLMMetadata:
        return LLMMetadata(
            context_window=self.context_window,
            num_output=self.num_output,
            is_chat_model=True,
            model_name=self.model,
        )

    def complete(self, prompt: str, formatted: bool = False, **kwargs: Any) -> CompletionResponse:
        del formatted, kwargs
        model_path = _normalize_gemini_model_path(self.model, "models/gemini-2.5-flash")
        url = f"https://generativelanguage.googleapis.com/v1beta/{model_path}:generateContent"
        resp = httpx.post(
            url,
            params={"key": self.api_key},
            json={
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": self.temperature,
                    "maxOutputTokens": self.num_output,
                },
            },
            timeout=self.request_timeout,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Gemini API error ({resp.status_code}): {resp.text[:300]}")
        return CompletionResponse(text=_extract_gemini_text(resp.json()).strip())

    def stream_complete(
        self, prompt: str, formatted: bool = False, **kwargs: Any
    ) -> CompletionResponseGen:
        del formatted, kwargs
        model_path = _normalize_gemini_model_path(self.model, "models/gemini-2.5-flash")
        url = f"https://generativelanguage.googleapis.com/v1beta/{model_path}:streamGenerateContent"
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": self.temperature,
                "maxOutputTokens": self.num_output,
            },
        }
        accumulated = ""
        with httpx.stream(
            "POST",
            url,
            params={"key": self.api_key, "alt": "sse"},
            json=payload,
            timeout=self.request_timeout,
        ) as resp:
            if resp.status_code >= 400:
                body = resp.read().decode("utf-8", errors="ignore")
                raise RuntimeError(f"Gemini stream error ({resp.status_code}): {body[:300]}")
            for line in resp.iter_lines():
                if not line or not line.startswith("data:"):
                    continue
                raw_json = line[5:].strip()
                if not raw_json or raw_json == "[DONE]":
                    continue
                try:
                    chunk = json.loads(raw_json)
                except json.JSONDecodeError:
                    continue
                delta = _extract_gemini_text(chunk)
                if delta:
                    accumulated += delta
                    yield CompletionResponse(text=accumulated, delta=delta)


class GeminiEmbedding(BaseEmbedding):
    """LlamaIndex embedding adapter backed by Gemini v1beta REST API over `httpx`."""

    api_key: str = ""
    model_name: str = "models/gemini-embedding-001"
    output_dim: int = 1024
    embed_batch_size: int = 32
    request_timeout: float = 90.0

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model_path = _normalize_gemini_model_path(
            self.model_name, "models/gemini-embedding-001"
        )
        url = f"https://generativelanguage.googleapis.com/v1beta/{model_path}:batchEmbedContents"
        requests_payload = [
            {
                "model": model_path,
                "content": {"parts": [{"text": text}]},
                "outputDimensionality": self.output_dim,
            }
            for text in texts
        ]
        resp = httpx.post(
            url,
            params={"key": self.api_key},
            json={"requests": requests_payload},
            timeout=self.request_timeout,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Gemini embedding error ({resp.status_code}): {resp.text[:300]}")
        raw_embeddings = resp.json().get("embeddings") or []
        vectors = [item.get("values") or [] for item in raw_embeddings]
        if len(vectors) != len(texts):
            raise RuntimeError(
                f"Gemini returned {len(vectors)} embeddings for {len(texts)} inputs."
            )
        return vectors

    def _get_query_embedding(self, query: str) -> list[float]:
        return self._embed_batch([query])[0]

    async def _aget_query_embedding(self, query: str) -> list[float]:
        return self._get_query_embedding(query)

    def _get_text_embedding(self, text: str) -> list[float]:
        return self._embed_batch([text])[0]

    def _get_text_embeddings(self, texts: list[str]) -> list[list[float]]:
        all_vecs: list[list[float]] = []
        for idx in range(0, len(texts), self.embed_batch_size):
            all_vecs.extend(self._embed_batch(texts[idx : idx + self.embed_batch_size]))
        return all_vecs


def generate_json(
    app_settings: AppSettings,
    prompt: str,
    inline_bytes: bytes | None = None,
    mime_type: str | None = None,
) -> dict[str, Any]:
    """Generate structured JSON from Ollama (primary) or Gemini (optional fallback)."""
    if app_settings.active_ai_provider == "ollama":
        msg: dict[str, Any] = {"role": "user", "content": prompt}
        if inline_bytes and mime_type and mime_type.startswith("image/"):
            msg["images"] = [base64.b64encode(inline_bytes).decode("ascii")]
        elif inline_bytes and not mime_type:
            msg["images"] = [base64.b64encode(inline_bytes).decode("ascii")]
        elif inline_bytes and mime_type == "application/pdf":
            raise RuntimeError(
                "Scanned image-only PDF requires a vision OCR tool or text-based PDF when using text Ollama models."
            )

        data = _ollama_chat_request(
            app_settings.OLLAMA_BASE_URL,
            {
                "model": app_settings.OLLAMA_CHAT_MODEL.strip(),
                "messages": [msg],
                "format": "json",
                "stream": False,
                "think": False,
                "keep_alive": "30m",
                "options": {"temperature": 0.0, "num_ctx": 4096},
            },
            timeout=120.0,
        )
        content = (data.get("message") or {}).get("content") or ""
        return extract_json_block(content)

    key = app_settings.GOOGLE_API_KEY.strip()
    if not key or key == "your_google_api_key_here":
        raise RuntimeError("GOOGLE_API_KEY is not configured in .env.")
    parts: list[dict[str, Any]] = []
    if inline_bytes and mime_type:
        parts.append(
            {
                "inline_data": {
                    "mime_type": mime_type,
                    "data": base64.b64encode(inline_bytes).decode("ascii"),
                }
            }
        )
    parts.append({"text": prompt})
    url = f"https://generativelanguage.googleapis.com/v1beta/{_gemini_model_path(app_settings)}:generateContent"
    resp = httpx.post(
        url,
        params={"key": key},
        json={
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": 0.0, "response_mime_type": "application/json"},
        },
        timeout=90.0,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Gemini API error ({resp.status_code}): {resp.text[:300]}")
    candidates = resp.json().get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini returned an empty response.")
    text_parts = [
        p.get("text", "")
        for p in (candidates[0].get("content") or {}).get("parts") or []
        if p.get("text")
    ]
    return extract_json_block("\n".join(text_parts))


def generate_text(
    app_settings: AppSettings,
    system_instruction: str,
    user_prompt: str,
) -> str:
    """Generate a chat response from Ollama (primary) or Gemini (optional fallback)."""
    if app_settings.active_ai_provider == "ollama":
        data = _ollama_chat_request(
            app_settings.OLLAMA_BASE_URL,
            {
                "model": app_settings.OLLAMA_CHAT_MODEL.strip(),
                "messages": [
                    {"role": "system", "content": system_instruction},
                    {"role": "user", "content": user_prompt},
                ],
                "stream": False,
                "think": False,
                "keep_alive": "30m",
                "options": {"temperature": 0.2, "num_ctx": 4096},
            },
            timeout=120.0,
        )
        content = strip_think_tags((data.get("message") or {}).get("content") or "")
        return content or "Unable to generate a response."

    key = app_settings.GOOGLE_API_KEY.strip()
    if not key or key == "your_google_api_key_here":
        raise RuntimeError("GOOGLE_API_KEY is not configured in .env.")
    url = f"https://generativelanguage.googleapis.com/v1beta/{_gemini_model_path(app_settings)}:generateContent"
    resp = httpx.post(
        url,
        params={"key": key},
        json={
            "system_instruction": {"parts": [{"text": system_instruction}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.2},
        },
        timeout=90.0,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Gemini API error ({resp.status_code}): {resp.text[:300]}")
    candidates = resp.json().get("candidates") or []
    if not candidates:
        return "Unable to generate a response."
    text_parts = [
        p.get("text", "")
        for p in (candidates[0].get("content") or {}).get("parts") or []
        if p.get("text")
    ]
    return "\n".join(text_parts).strip()


def warmup_ollama_model(app_settings: AppSettings) -> None:
    """Best-effort background preload of the configured Ollama chat model into memory."""
    if app_settings.active_ai_provider != "ollama":
        return
    base = app_settings.OLLAMA_BASE_URL.rstrip("/")
    model = app_settings.OLLAMA_CHAT_MODEL.strip()
    if not base or not model:
        return
    try:
        httpx.post(
            f"{base}/api/chat",
            json={
                "model": model,
                "messages": [],
                "keep_alive": "30m",
                "options": {"num_ctx": 4096},
            },
            timeout=60.0,
        )
    except Exception:
        pass
