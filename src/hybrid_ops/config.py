"""Environment-driven configuration loader with zero hardcoded secrets."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppConfig:
    """Application settings loaded from environment variables."""

    api_base_url: str = "https://api.example.com"
    api_token: str = ""
    ollama_host: str = "http://127.0.0.1:11434"
    solver_bin_path: Path = Path("./cpp/optimizer_core")
    request_timeout_s: float = 10.0
    max_retries: int = 4


def load_config(env: dict[str, str] | None = None) -> AppConfig:
    """Load configuration cleanly from environment or an injected mapping."""
    source = env if env is not None else os.environ
    default_solver = "./cpp/optimizer_core.exe" if os.name == "nt" else "./cpp/optimizer_core"
    return AppConfig(
        api_base_url=source.get("API_BASE_URL", "https://api.example.com").rstrip("/"),
        api_token=source.get("API_TOKEN", ""),
        ollama_host=source.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/"),
        solver_bin_path=Path(source.get("SOLVER_BIN_PATH", default_solver)),
        request_timeout_s=float(source.get("REQUEST_TIMEOUT_S", "10.0")),
        max_retries=int(source.get("MAX_RETRIES", "4")),
    )
