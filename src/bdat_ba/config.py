"""Twelve-Factor environment configuration for BDAT-BA traceability validation."""
from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

_TRUE_VALUES = frozenset({"true", "1", "yes"})
_FALSE_VALUES = frozenset({"false", "0", "no"})
_ALLOWED_LOG_FORMATS = frozenset({"json", "text"})


class ConfigError(ValueError):
    """Raised when runtime environment configuration is invalid."""


def _parse_bool(raw: str, var_name: str) -> bool:
    normalized = raw.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ConfigError(f"{var_name} must be a boolean (true/false), got {raw!r}")


def _parse_bounded_int(raw: str, var_name: str, minimum: int, maximum: int) -> int:
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"{var_name} must be an integer, got {raw!r}") from exc
    if value < minimum or value > maximum:
        raise ConfigError(
            f"{var_name} must be between {minimum} and {maximum}, got {value}"
        )
    return value


def _parse_bounded_float(raw: str, var_name: str, minimum: float, maximum: float) -> float:
    try:
        value = float(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"{var_name} must be a number, got {raw!r}") from exc
    if not math.isfinite(value) or value < minimum or value > maximum:
        raise ConfigError(
            f"{var_name} must be between {minimum} and {maximum}, got {value}"
        )
    return value


@dataclass(frozen=True)
class TraceabilityConfig:
    """Immutable Twelve-Factor configuration resolved strictly from environment variables."""

    repo_root: Path
    default_choreography_ref: str = "docs/README.md"
    strict_mode: bool = True
    max_capabilities: int = 200
    max_services: int = 500
    max_entities: int = 200
    lock_timeout_seconds: float = 5.0
    log_format: str = "json"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "TraceabilityConfig":
        source = os.environ if env is None else env

        raw_root = source.get("BDAT_BA_REPO_ROOT", "").strip()
        repo_root = Path(raw_root).resolve() if raw_root else Path.cwd().resolve()

        choreo_ref = source.get("BDAT_BA_CHOREOGRAPHY_REF", "docs/README.md").strip()
        if not choreo_ref:
            raise ConfigError("BDAT_BA_CHOREOGRAPHY_REF must not be blank")

        strict_raw = source.get("BDAT_BA_STRICT_MODE", "true")
        strict_mode = _parse_bool(strict_raw, "BDAT_BA_STRICT_MODE")

        max_caps = _parse_bounded_int(
            source.get("BDAT_BA_MAX_CAPABILITIES", "200"),
            "BDAT_BA_MAX_CAPABILITIES",
            minimum=1,
            maximum=10000,
        )
        max_svcs = _parse_bounded_int(
            source.get("BDAT_BA_MAX_SERVICES", "500"),
            "BDAT_BA_MAX_SERVICES",
            minimum=1,
            maximum=10000,
        )
        max_entities = _parse_bounded_int(
            source.get("BDAT_BA_MAX_ENTITIES", "200"),
            "BDAT_BA_MAX_ENTITIES",
            minimum=1,
            maximum=10000,
        )
        lock_timeout = _parse_bounded_float(
            source.get("BDAT_BA_LOCK_TIMEOUT_SECONDS", "5.0"),
            "BDAT_BA_LOCK_TIMEOUT_SECONDS",
            minimum=0.01,
            maximum=60.0,
        )

        log_format = source.get("BDAT_BA_LOG_FORMAT", "json").strip().lower()
        if log_format not in _ALLOWED_LOG_FORMATS:
            raise ConfigError(
                f"BDAT_BA_LOG_FORMAT must be one of {sorted(_ALLOWED_LOG_FORMATS)}, got {log_format!r}"
            )

        return cls(
            repo_root=repo_root,
            default_choreography_ref=choreo_ref,
            strict_mode=strict_mode,
            max_capabilities=max_caps,
            max_services=max_svcs,
            max_entities=max_entities,
            lock_timeout_seconds=lock_timeout,
            log_format=log_format,
        )
