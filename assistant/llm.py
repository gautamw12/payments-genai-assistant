"""Thin client for a local Ollama server. No framework: two HTTP calls are all this project needs."""
from __future__ import annotations

import requests

from .config import settings


class LLMError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, host: str | None = None, model: str | None = None, embed_model: str | None = None,
                 num_ctx: int | None = None, timeout: int = 900):
        s = settings()
        self.host = host or s.ollama_host
        self.model = model or s.sql_model
        self.embed_model = embed_model or s.embed_model
        self.num_ctx = num_ctx or s.num_ctx
        self.timeout = timeout

    def chat(self, messages: list[dict], max_tokens: int = 500, temperature: float = 0.0) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": "30m",
            # temperature 0 and a fixed seed make runs repeatable, which the evaluation relies on
            "options": {"temperature": temperature, "seed": 7, "num_ctx": self.num_ctx, "num_predict": max_tokens},
        }
        data = self._post("/api/chat", payload)
        return data.get("message", {}).get("content", "")

    def embed(self, texts: list[str]) -> list[list[float]]:
        data = self._post("/api/embed", {"model": self.embed_model, "input": texts, "keep_alive": "30m"})
        return data["embeddings"]

    def available_models(self) -> list[str]:
        try:
            r = requests.get(self.host + "/api/tags", timeout=10)
            r.raise_for_status()
            return [m["name"] for m in r.json().get("models", [])]
        except requests.RequestException as exc:
            raise LLMError(f"Cannot reach Ollama at {self.host}. Is `ollama serve` running? ({exc})") from exc

    def _post(self, path: str, payload: dict) -> dict:
        try:
            r = requests.post(self.host + path, json=payload, timeout=self.timeout)
        except requests.RequestException as exc:
            raise LLMError(f"Cannot reach Ollama at {self.host}. Is `ollama serve` running? ({exc})") from exc
        if r.status_code != 200:
            raise LLMError(f"Ollama returned {r.status_code}: {r.text[:300]}")
        return r.json()
