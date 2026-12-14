"""Optional local Ollama LLM fallback for unfamiliar data schemas."""

from __future__ import annotations

import json
from typing import Any

import requests


class LocalLLMFallback:
    """Delegates unfamiliar schema/rule interpretation to a local Ollama model with graceful offline fallback."""

    PREFERRED_MODELS = ("qwen2.5-coder:7b", "qwen2.5-coder", "llama3.2", "mistral")

    def __init__(self, ollama_host: str = "http://127.0.0.1:11434", timeout_s: float = 20.0) -> None:
        self.ollama_host = ollama_host.rstrip("/")
        self.timeout_s = timeout_s

    def pick_available_model(self) -> str | None:
        """Query local Ollama /api/tags and select the best coding/reasoning model."""
        try:
            resp = requests.get(f"{self.ollama_host}/api/tags", timeout=2.5)
            if not resp.ok:
                return None
            names = [m["name"] for m in resp.json().get("models", []) if "embed" not in m.get("name", "")]
            for prefix in self.PREFERRED_MODELS:
                for name in names:
                    if name.startswith(prefix):
                        return name
            return names[0] if names else None
        except Exception:
            return None

    def analyze_unknown_schema(self, schema_summary: str, rule_question: str) -> dict[str, Any] | None:
        """Request structured JSON guidance from local Ollama when deterministic rules cannot match a schema."""
        model = self.pick_available_model()
        if not model:
            return None

        prompt = (
            "You are a senior data integration assistant.\n"
            "Return ONLY valid JSON with keys: 'recommended_join_key', 'aggregation', 'confidence', 'notes'.\n\n"
            f"Business question:\n{rule_question}\n\n"
            f"Schema summary & sample rows:\n{schema_summary}\n"
        )
        try:
            resp = requests.post(
                f"{self.ollama_host}/api/generate",
                json={
                    "model": model,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                    "keep_alive": "15m",
                    "options": {"temperature": 0.0},
                },
                timeout=self.timeout_s,
            )
            resp.raise_for_status()
            raw_text = str(resp.json().get("response") or "").strip()
            if not raw_text:
                return None
            parsed = json.loads(raw_text)
            if isinstance(parsed, dict):
                parsed["model"] = model
                return parsed
            return None
        except Exception:
            return None
