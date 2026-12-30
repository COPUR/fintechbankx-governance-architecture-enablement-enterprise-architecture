"""Fail-closed input validation for BDAT-BA banking service continuity requirements catalog."""
from __future__ import annotations

import re
from typing import Any

from bdat_ba.config import TraceabilityConfig
from bdat_ba.continuity_models import (
    ALLOWED_CONTINUITY_ACTIONS,
    ALLOWED_RECOVERY_STRATEGIES,
    ContinuityCatalogError,
    ContinuityRequest,
    ServiceContinuityRequirement,
)
from bdat_ba.models import ALLOWED_CRITICALITY, ValidationViolation
from bdat_ba.validation import (
    CARD_ID_RE,
    ENTITY_ID_RE,
    OWNER_ROLE_RE,
    _check_policy_text,
    _require_string,
    validate_choreography_ref,
)

UTC_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
MAX_OBJECTIVE_MINUTES = 43200
ALLOWED_CONTINUITY_TOP_LEVEL_KEYS = frozenset(
    {"request_id", "card_id", "choreography_ref", "actor_role", "action", "requirements"}
)


def _validate_minutes(
    entry: dict[str, Any],
    key: str,
    field: str,
    minimum: int,
    code: str,
    violations: list[ValidationViolation],
    entity_id: str | None,
) -> int | None:
    raw = entry.get(key)
    if isinstance(raw, bool) or not isinstance(raw, int):
        violations.append(
            ValidationViolation(
                code=code,
                field=field,
                message=f"Field '{key}' must be an integer.",
                entity_id=entity_id,
            )
        )
        return None
    if raw < minimum or raw > MAX_OBJECTIVE_MINUTES:
        violations.append(
            ValidationViolation(
                code=code,
                field=field,
                message=f"Field '{key}' must be between {minimum} and {MAX_OBJECTIVE_MINUTES}, got {raw}.",
                entity_id=entity_id,
            )
        )
        return None
    return raw


def _validate_requirements(
    raw_requirements: Any,
    config: TraceabilityConfig,
    violations: list[ValidationViolation],
) -> list[ServiceContinuityRequirement]:
    if not isinstance(raw_requirements, list):
        violations.append(
            ValidationViolation(
                code="INVALID_TYPE",
                field="requirements",
                message="Field 'requirements' must be a list of service continuity requirements.",
            )
        )
        return []

    if not raw_requirements:
        violations.append(
            ValidationViolation(
                code="EMPTY_COLLECTION",
                field="requirements",
                message="At least one service continuity requirement is required.",
            )
        )
        return []

    if len(raw_requirements) > config.max_capabilities:
        violations.append(
            ValidationViolation(
                code="COLLECTION_LIMIT_EXCEEDED",
                field="requirements",
                message=(
                    f"Requirement count {len(raw_requirements)} exceeds limit "
                    f"{config.max_capabilities}."
                ),
            )
        )

    parsed: list[ServiceContinuityRequirement] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(raw_requirements):
        prefix = f"requirements[{idx}]"
        if not isinstance(entry, dict):
            violations.append(
                ValidationViolation(
                    code="INVALID_TYPE",
                    field=prefix,
                    message="Service continuity requirement entry must be an object.",
                )
            )
            continue

        req_id = _require_string(entry, "requirement_id", f"{prefix}.requirement_id", violations)
        if req_id is not None:
            if not ENTITY_ID_RE.match(req_id):
                violations.append(
                    ValidationViolation(
                        code="INVALID_FORMAT",
                        field=f"{prefix}.requirement_id",
                        message=f"Invalid requirement_id format: {req_id!r}",
                        entity_id=req_id,
                    )
                )
            elif req_id in seen_ids:
                violations.append(
                    ValidationViolation(
                        code="DUPLICATE_REQUIREMENT_ID",
                        field=f"{prefix}.requirement_id",
                        message=f"Duplicate requirement_id '{req_id}'.",
                        entity_id=req_id,
                    )
                )
            else:
                seen_ids.add(req_id)

        service_id = _require_string(
            entry, "service_id", f"{prefix}.service_id", violations, entity_id=req_id
        )
        if service_id is not None and not ENTITY_ID_RE.match(service_id):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.service_id",
                    message=f"Invalid service_id format: {service_id!r}",
                    entity_id=req_id,
                )
            )

        capability_id = _require_string(
            entry, "capability_id", f"{prefix}.capability_id", violations, entity_id=req_id
        )
        if capability_id is not None and not ENTITY_ID_RE.match(capability_id):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.capability_id",
                    message=f"Invalid capability_id format: {capability_id!r}",
                    entity_id=req_id,
                )
            )

        service_name = _require_string(
            entry, "service_name", f"{prefix}.service_name", violations, entity_id=req_id
        )

        tier = _require_string(
            entry, "continuity_tier", f"{prefix}.continuity_tier", violations, entity_id=req_id
        )
        if tier is not None:
            tier = tier.lower()
            if tier not in ALLOWED_CRITICALITY:
                violations.append(
                    ValidationViolation(
                        code="INVALID_CONTINUITY_TIER",
                        field=f"{prefix}.continuity_tier",
                        message=f"continuity_tier must be one of {sorted(ALLOWED_CRITICALITY)}, got {tier!r}",
                        entity_id=req_id,
                    )
                )

        rto_minutes = _validate_minutes(
            entry,
            "rto_minutes",
            f"{prefix}.rto_minutes",
            minimum=1,
            code="INVALID_RTO_MINUTES",
            violations=violations,
            entity_id=req_id,
        )
        rpo_minutes = _validate_minutes(
            entry,
            "rpo_minutes",
            f"{prefix}.rpo_minutes",
            minimum=0,
            code="INVALID_RPO_MINUTES",
            violations=violations,
            entity_id=req_id,
        )
        if rto_minutes is not None and rpo_minutes is not None and rpo_minutes > rto_minutes:
            violations.append(
                ValidationViolation(
                    code="RPO_EXCEEDS_RTO",
                    field=f"{prefix}.rpo_minutes",
                    message=f"rpo_minutes ({rpo_minutes}) must not exceed rto_minutes ({rto_minutes}).",
                    entity_id=req_id,
                )
            )

        strategy = _require_string(
            entry, "recovery_strategy", f"{prefix}.recovery_strategy", violations, entity_id=req_id
        )
        if strategy is not None:
            strategy = strategy.lower()
            if strategy not in ALLOWED_RECOVERY_STRATEGIES:
                violations.append(
                    ValidationViolation(
                        code="INVALID_RECOVERY_STRATEGY",
                        field=f"{prefix}.recovery_strategy",
                        message=(
                            f"recovery_strategy must be one of "
                            f"{sorted(ALLOWED_RECOVERY_STRATEGIES)}, got {strategy!r}"
                        ),
                        entity_id=req_id,
                    )
                )

        failover_region = _require_string(
            entry, "failover_region", f"{prefix}.failover_region", violations, entity_id=req_id
        )
        if failover_region is not None and not ENTITY_ID_RE.match(failover_region):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.failover_region",
                    message=f"Invalid failover_region format: {failover_region!r}",
                    entity_id=req_id,
                )
            )

        owner = _require_string(
            entry,
            "owner",
            f"{prefix}.owner",
            violations,
            entity_id=req_id,
            missing_code="MISSING_REQUIREMENT_OWNER",
        )
        if owner is not None and not OWNER_ROLE_RE.match(owner):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.owner",
                    message=f"Requirement owner must be an organizational role, got {owner!r}",
                    entity_id=req_id,
                )
            )

        last_dr_raw = entry.get("last_dr_test_utc", "")
        last_dr_test_utc = ""
        if last_dr_raw is not None:
            if not isinstance(last_dr_raw, str):
                violations.append(
                    ValidationViolation(
                        code="INVALID_TIMESTAMP",
                        field=f"{prefix}.last_dr_test_utc",
                        message="Field 'last_dr_test_utc' must be an ISO-8601 UTC string.",
                        entity_id=req_id,
                    )
                )
            else:
                last_dr_test_utc = last_dr_raw.strip()
                if last_dr_test_utc:
                    _check_policy_text(
                        last_dr_test_utc,
                        f"{prefix}.last_dr_test_utc",
                        violations,
                        entity_id=req_id,
                    )
                    if not UTC_TIMESTAMP_RE.match(last_dr_test_utc):
                        violations.append(
                            ValidationViolation(
                                code="INVALID_TIMESTAMP",
                                field=f"{prefix}.last_dr_test_utc",
                                message="Field 'last_dr_test_utc' must match YYYY-MM-DDTHH:MM:SSZ.",
                                entity_id=req_id,
                            )
                        )

        if (
            req_id is not None
            and service_id is not None
            and capability_id is not None
            and service_name is not None
            and tier is not None
            and rto_minutes is not None
            and rpo_minutes is not None
            and strategy is not None
            and failover_region is not None
            and owner is not None
        ):
            parsed.append(
                ServiceContinuityRequirement(
                    requirement_id=req_id,
                    service_id=service_id,
                    capability_id=capability_id,
                    service_name=service_name,
                    continuity_tier=tier,
                    rto_minutes=rto_minutes,
                    rpo_minutes=rpo_minutes,
                    recovery_strategy=strategy,
                    failover_region=failover_region,
                    owner=owner,
                    last_dr_test_utc=last_dr_test_utc,
                )
            )

    return parsed


def validate_and_parse_continuity_request(
    payload: Any, config: TraceabilityConfig
) -> ContinuityRequest:
    """Validate raw continuity catalog payload fail-closed and return an immutable ContinuityRequest."""
    if not isinstance(payload, dict):
        raise ContinuityCatalogError(
            card_id="UNKNOWN",
            violations=(
                ValidationViolation(
                    code="MALFORMED_PAYLOAD",
                    field="$",
                    message="Continuity catalog request payload must be a JSON object.",
                ),
            ),
        )

    violations: list[ValidationViolation] = []
    raw_card = payload.get("card_id")
    card_hint = raw_card.strip() if isinstance(raw_card, str) and raw_card.strip() else "UNKNOWN"

    if config.strict_mode:
        for extra_key in sorted(set(payload.keys()) - ALLOWED_CONTINUITY_TOP_LEVEL_KEYS):
            violations.append(
                ValidationViolation(
                    code="UNEXPECTED_FIELD",
                    field=extra_key,
                    message=f"Unexpected top-level field '{extra_key}' rejected in strict mode.",
                )
            )

    card_id = _require_string(payload, "card_id", "card_id", violations)
    if card_id is not None and not CARD_ID_RE.match(card_id):
        violations.append(
            ValidationViolation(
                code="INVALID_FORMAT",
                field="card_id",
                message=f"card_id must match ^[A-Z][A-Z0-9_-]{{1,31}}$, got {card_id!r}",
            )
        )

    request_id = _require_string(payload, "request_id", "request_id", violations)
    if request_id is not None and not ENTITY_ID_RE.match(request_id):
        violations.append(
            ValidationViolation(
                code="INVALID_FORMAT",
                field="request_id",
                message=f"Invalid request_id format: {request_id!r}",
            )
        )

    actor_role = _require_string(payload, "actor_role", "actor_role", violations)
    if actor_role is not None and not OWNER_ROLE_RE.match(actor_role):
        violations.append(
            ValidationViolation(
                code="INVALID_FORMAT",
                field="actor_role",
                message=f"actor_role must be an organizational role, got {actor_role!r}",
            )
        )

    action = _require_string(payload, "action", "action", violations)
    if action is not None:
        action = action.upper()
        if action not in ALLOWED_CONTINUITY_ACTIONS:
            violations.append(
                ValidationViolation(
                    code="INVALID_ACTION",
                    field="action",
                    message=f"action must be one of {sorted(ALLOWED_CONTINUITY_ACTIONS)}, got {action!r}",
                )
            )

    choreo_ref = payload.get("choreography_ref")
    violations.extend(validate_choreography_ref(choreo_ref, config.repo_root))

    requirements = _validate_requirements(payload.get("requirements"), config, violations)

    if violations:
        raise ContinuityCatalogError(
            card_id=card_hint,
            violations=tuple(violations),
        )

    return ContinuityRequest(
        request_id=request_id or "",
        card_id=card_id or "",
        choreography_ref=(choreo_ref or "").strip(),
        actor_role=actor_role or "",
        action=action or "REGISTER",
        requirements=tuple(requirements),
    )
