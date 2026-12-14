"""Hybrid Ops Engine: Resilient B2B API pipeline, deterministic reconciliation, and exact MILP/C++ optimization."""

from .config import AppConfig, load_config
from .http_client import ResilientAPIClient, TCPNoDelayHTTPAdapter, fast_dumps_bytes
from .llm_fallback import LocalLLMFallback
from .optimizer import (
    OptimizationResult,
    PersistentCppOptimizer,
    solve_greedy_fallback,
    solve_hybrid,
    solve_milp,
    validate_selection,
)
from .validators import (
    load_csv_file,
    load_json_file,
    parse_csv_text,
    reconcile_records,
    require_column,
    resolve_column,
)

__all__ = [
    "AppConfig",
    "LocalLLMFallback",
    "OptimizationResult",
    "PersistentCppOptimizer",
    "ResilientAPIClient",
    "TCPNoDelayHTTPAdapter",
    "fast_dumps_bytes",
    "load_config",
    "load_csv_file",
    "load_json_file",
    "parse_csv_text",
    "reconcile_records",
    "require_column",
    "resolve_column",
    "solve_greedy_fallback",
    "solve_hybrid",
    "solve_milp",
    "validate_selection",
]
