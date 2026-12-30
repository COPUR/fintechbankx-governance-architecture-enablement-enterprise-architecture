"""Fail-closed input validation and continuity gap detection for BDAT-BA service continuity catalog."""
from __future__ import annotations

import pathlib
import re
from typing import Any

from bdat_ba.config import TraceabilityConfig
from bdat_ba.continuity_models import (
    ALLOWED_CONTINUITY_TIERS,
    ALLOWED_FAILOVER_MODES,
    TIER_MAX_RPO_MINUTES,
    TIER_MAX_RTO_MINUTES,
    ContinuityCatalogRequest,
    ContinuityGap,
    ContinuityValidationError,
    ServiceContinuityRequirement,
)
from bdat_ba.models import ValidationViolation
from bdat_ba.validation import (
    CARD_ID_RE,
    ENTITY_ID_RE,
    OWNER_ROLE_RE,
    _check_policy_text,
    _require_string,
    validate_choreography_ref,
)

IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{5,127}$")

ALLOWED_CONTINUITY_TOP_LEVEL_KEYS = frozenset(
    {
        "request_id",
        "idempotency_key",
        "card_id",
        "choreography_ref",
        "actor_role",
        "requirements",
    }
)


def _validate_non_negative_int(
    container: dict[str, Any],
    key: str,
    field: str,
    code: str,
    violations: list[ValidationViolation],
    entity_id: str | None = None,
) -> int | None:
    raw = container.get(key)
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        violations.append(
            ValidationViolation(
                code=code,
                field=field,
                message=f"Field '{key}' must be a non-negative integer.",
                entity_id=entity_id,
            )
        )
        return None
    return raw


def _validate_runbook_ref(
    raw_ref: Any,
    field: str,
    violations: list[ValidationViolation],
    entity_id: str | None = None,
) -> str:
    if raw_ref is None or raw_ref == "":
        return ""
    if not isinstance(raw_ref, str):
        violations.append(
            ValidationViolation(
                code="INVALID_RUNBOOK_REF",
                field=field,
                message="Recovery runbook reference must be a repo-relative POSIX string.",
                entity_id=entity_id,
            )
        )
        return ""
    ref = raw_ref.strip()
    _check_policy_text(ref, field, violations, entity_id=entity_id)
    if ref.startswith("/") or "\\" in ref or ".." in pathlib.PurePosixPath(ref).parts:
        violations.append(
            ValidationViolation(
                code="INVALID_RUNBOOK_REF",
                field=field,
                message="Recovery runbook reference must be a safe repo-relative path without traversal.",
                entity_id=entity_id,
            )
        )
        return ""
    return ref


def _validate_requirements(
    raw_requirements: Any,
    config: TraceabilityConfig,
    violations: list[ValidationViolation],
    gaps: list[ContinuityGap],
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

    if len(raw_requirements) > config.max_continuity_requirements:
        violations.append(
            ValidationViolation(
                code="COLLECTION_LIMIT_EXCEEDED",
                field="requirements",
                message=(
                    f"Requirement count {len(raw_requirements)} exceeds limit "
                    f"{config.max_continuity_requirements}."
                ),
            )
        )

    parsed: list[ServiceContinuityRequirement] = []
    seen_req_ids: set[str] = set()
    seen_service_ids: set[str] = set()

    for idx, item in enumerate(raw_requirements):
        prefix = f"requirements[{idx}]"
        if not isinstance(item, dict):
            violations.append(
                ValidationViolation(
                    code="INVALID_TYPE",
                    field=prefix,
                    message="Each continuity requirement entry must be a JSON object.",
                )
            )
            continue

        req_id = _require_string(item, "requirement_id", f"{prefix}.requirement_id", violations)
        if req_id is not None:
            if not ENTITY_ID_RE.match(req_id):
                violations.append(
                    ValidationViolation(
                        code="INVALID_FORMAT",
                        field=f"{prefix}.requirement_id",
                        message=f"Invalid requirement_id format: {req_id!r}.",
                        entity_id=req_id,
                    )
                )
            elif req_id in seen_req_ids:
                violations.append(
                    ValidationViolation(
                        code="DUPLICATE_REQUIREMENT_ID",
                        field=f"{prefix}.requirement_id",
                        message=f"Duplicate requirement_id '{req_id}' in request.",
                        entity_id=req_id,
                    )
                )
            else:
                seen_req_ids.add(req_id)

        service_id = _require_string(
            item, "service_id", f"{prefix}.service_id", violations, entity_id=req_id
        )
        if service_id is not None:
            if not ENTITY_ID_RE.match(service_id):
                violations.append(
                    ValidationViolation(
                        code="INVALID_FORMAT",
                        field=f"{prefix}.service_id",
                        message=f"Invalid service_id format: {service_id!r}.",
                        entity_id=service_id,
                    )
                )
            elif service_id in seen_service_ids:
                violations.append(
                    ValidationViolation(
                        code="DUPLICATE_SERVICE_CONTINUITY",
                        field=f"{prefix}.service_id",
                        message=f"Duplicate continuity requirement for service '{service_id}'.",
                        entity_id=service_id,
                    )
                )
            else:
                seen_service_ids.add(service_id)

        service_name = _require_string(
            item, "service_name", f"{prefix}.service_name", violations, entity_id=service_id or req_id
        )
        capability_id = _require_string(
            item, "capability_id", f"{prefix}.capability_id", violations, entity_id=service_id or req_id
        )
        if capability_id is not None and not ENTITY_ID_RE.match(capability_id):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.capability_id",
                    message=f"Invalid capability_id format: {capability_id!r}.",
                    entity_id=service_id or req_id,
                )
            )

        tier = _require_string(
            item,
            "continuity_tier",
            f"{prefix}.continuity_tier",
            violations,
            entity_id=service_id or req_id,
        )
        if tier is not None and tier not in ALLOWED_CONTINUITY_TIERS:
            violations.append(
                ValidationViolation(
                    code="INVALID_CONTINUITY_TIER",
                    field=f"{prefix}.continuity_tier",
                    message=(
                        f"Continuity tier must be one of {sorted(ALLOWED_CONTINUITY_TIERS)}, "
                        f"got {tier!r}."
                    ),
                    entity_id=service_id or req_id,
                )
            )

        rto_minutes = _validate_non_negative_int(
            item,
            "rto_minutes",
            f"{prefix}.rto_minutes",
            "INVALID_RTO_MINUTES",
            violations,
            entity_id=service_id or req_id,
        )
        rpo_minutes = _validate_non_negative_int(
            item,
            "rpo_minutes",
            f"{prefix}.rpo_minutes",
            "INVALID_RPO_MINUTES",
            violations,
            entity_id=service_id or req_id,
        )

        if rto_minutes is not None and rpo_minutes is not None and rpo_minutes > rto_minutes:
            violations.append(
                ValidationViolation(
                    code="RPO_EXCEEDS_RTO",
                    field=f"{prefix}.rpo_minutes",
                    message=(
                        f"RPO ({rpo_minutes}m) cannot exceed RTO ({rto_minutes}m)."
                    ),
                    entity_id=service_id or req_id,
                )
            )
            gaps.append(
                ContinuityGap(
                    gap_type="RPO_EXCEEDS_RTO",
                    service_id=service_id or f"unknown-{idx}",
                    reason=f"RPO ({rpo_minutes}m) exceeds RTO ({rto_minutes}m).",
                    missing_attribute="rpo_minutes",
                )
            )

        if tier in ALLOWED_CONTINUITY_TIERS:
            max_rto = TIER_MAX_RTO_MINUTES[tier]
            max_rpo = TIER_MAX_RPO_MINUTES[tier]
            if rto_minutes is not None and rto_minutes > max_rto:
                violations.append(
                    ValidationViolation(
                        code="RTO_EXCEEDS_TIER_LIMIT",
                        field=f"{prefix}.rto_minutes",
                        message=(
                            f"RTO ({rto_minutes}m) exceeds {tier} ceiling ({max_rto}m)."
                        ),
                        entity_id=service_id or req_id,
                    )
                )
                gaps.append(
                    ContinuityGap(
                        gap_type="RTO_EXCEEDS_TIER_LIMIT",
                        service_id=service_id or f"unknown-{idx}",
                        reason=f"RTO ({rto_minutes}m) exceeds {tier} ceiling ({max_rto}m).",
                        missing_attribute="rto_minutes",
                    )
                )
            if rpo_minutes is not None and rpo_minutes > max_rpo:
                violations.append(
                    ValidationViolation(
                        code="RPO_EXCEEDS_TIER_LIMIT",
                        field=f"{prefix}.rpo_minutes",
                        message=(
                            f"RPO ({rpo_minutes}m) exceeds {tier} ceiling ({max_rpo}m)."
                        ),
                        entity_id=service_id or req_id,
                    )
                )
                gaps.append(
                    ContinuityGap(
                        gap_type="RPO_EXCEEDS_TIER_LIMIT",
                        service_id=service_id or f"unknown-{idx}",
                        reason=f"RPO ({rpo_minutes}m) exceeds {tier} ceiling ({max_rpo}m).",
                        missing_attribute="rpo_minutes",
                    )
                )

        failover_mode = _require_string(
            item,
            "failover_mode",
            f"{prefix}.failover_mode",
            violations,
            entity_id=service_id or req_id,
        )
        if failover_mode is not None and failover_mode not in ALLOWED_FAILOVER_MODES:
            violations.append(
                ValidationViolation(
                    code="INVALID_FAILOVER_MODE",
                    field=f"{prefix}.failover_mode",
                    message=(
                        f"Failover mode must be one of {sorted(ALLOWED_FAILOVER_MODES)}, "
                        f"got {failover_mode!r}."
                    ),
                    entity_id=service_id or req_id,
                )
            )

        owner = _require_string(
            item,
            "owner",
            f"{prefix}.owner",
            violations,
            entity_id=service_id or req_id,
            missing_code="MISSING_CONTINUITY_OWNER",
        )
        if owner is None:
            gaps.append(
                ContinuityGap(
                    gap_type="MISSING_CONTINUITY_OWNER",
                    service_id=service_id or f"unknown-{idx}",
                    reason="Service continuity requirement has no accountable role/squad owner.",
                    missing_attribute="owner",
                )
            )
        elif not OWNER_ROLE_RE.match(owner):
            violations.append(
                ValidationViolation(
                    code="INVALID_OWNER_ROLE",
                    field=f"{prefix}.owner",
                    message="Continuity owner must be a role, squad, or tribe label (no personal identifiers).",
                    entity_id=service_id or req_id,
                )
            )

        runbook_ref = _validate_runbook_ref(
            item.get("recovery_runbook_ref"),
            f"{prefix}.recovery_runbook_ref",
            violations,
            entity_id=service_id or req_id,
        )

        if (
            req_id
            and service_id
            and service_name
            and capability_id
            and tier in ALLOWED_CONTINUITY_TIERS
            and rto_minutes is not None
            and rpo_minutes is not None
            and failover_mode in ALLOWED_FAILOVER_MODES
            and owner
        ):
            parsed.append(
                ServiceContinuityRequirement(
                    requirement_id=req_id,
                    service_id=service_id,
                    service_name=service_name,
                    capability_id=capability_id,
                    continuity_tier=tier,
                    rto_minutes=rto_minutes,
                    rpo_minutes=rpo_minutes,
                    failover_mode=failover_mode,
                    owner=owner,
                    recovery_runbook_ref=runbook_ref,
                )
            )

    return parsed


def validate_and_parse_continuity_request(
    payload: Any, config: TraceabilityConfig
) -> ContinuityCatalogRequest:
    """Validate raw continuity catalog payload fail-closed and return an immutable request."""
    if not isinstance(payload, dict):
        raise ContinuityValidationError(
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
    gaps: list[ContinuityGap] = []

    if config.strict_mode:
        extra_keys = sorted(set(payload.keys()) - ALLOWED_CONTINUITY_TOP_LEVEL_KEYS)
        for key in extra_keys:
            violations.append(
                ValidationViolation(
                    code="UNEXPECTED_FIELD",
                    field=key,
                    message=f"Unexpected top-level field '{key}' is rejected in strict mode.",
                )
            )

    card_id = _require_string(payload, "card_id", "card_id", violations) or "UNKNOWN"
    if card_id != "UNKNOWN" and not CARD_ID_RE.match(card_id):
        violations.append(
            ValidationViolation(
                code="INVALID_FORMAT",
                field="card_id",
                message=f"Invalid card_id format: {card_id!r}.",
            )
        )

    request_id = _require_string(payload, "request_id", "request_id", violations)
    if request_id is not None and not ENTITY_ID_RE.match(request_id):
        violations.append(
            ValidationViolation(
                code="INVALID_FORMAT",
                field="request_id",
                message=f"Invalid request_id format: {request_id!r}.",
            )
        )

    idempotency_key = _require_string(
        payload,
        "idempotency_key",
        "idempotency_key",
        violations,
        missing_code="MISSING_IDEMPOTENCY_KEY",
    )
    if idempotency_key is not None and not IDEMPOTENCY_KEY_RE.match(idempotency_key):
        violations.append(
            ValidationViolation(
                code="INVALID_IDEMPOTENCY_KEY",
                field="idempotency_key",
                message=(
                    "Field 'idempotency_key' must be 6-128 safe identifier characters "
                    f"([A-Za-z0-9._:-]), got {idempotency_key!r}."
                ),
            )
        )

    actor_role = _require_string(payload, "actor_role", "actor_role", violations)
    if actor_role is not None and not OWNER_ROLE_RE.match(actor_role):
        violations.append(
            ValidationViolation(
                code="INVALID_OWNER_ROLE",
                field="actor_role",
                message="Actor role must be a role/squad identifier (no personal identifiers).",
            )
        )

    raw_choreo = payload.get("choreography_ref", config.default_choreography_ref)
    violations.extend(validate_choreography_ref(raw_choreo, config.repo_root))
    choreography_ref = raw_choreo.strip() if isinstance(raw_choreo, str) else ""

    requirements = _validate_requirements(
        payload.get("requirements"), config, violations, gaps
    )

    if violations or gaps:
        raise ContinuityValidationError(
            card_id=card_id,
            violations=tuple(violations),
            gaps=tuple(gaps),
        )

    return ContinuityCatalogRequest(
        request_id=request_id or "",
        idempotency_key=idempotency_key or "",
        card_id=card_id,
        choreography_ref=choreography_ref,
        actor_role=actor_role or "",
        requirements=tuple(requirements),
    )
