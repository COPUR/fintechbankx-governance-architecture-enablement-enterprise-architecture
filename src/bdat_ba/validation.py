"""Fail-closed input validation and traceability gap detection for BDAT-BA."""
from __future__ import annotations

import pathlib
import re
from typing import Any

from bdat_ba.config import TraceabilityConfig
from bdat_ba.models import (
    ALLOWED_BDAT_LAYERS,
    ALLOWED_CRITICALITY,
    BankingCapability,
    ServiceCatalogEntry,
    TraceabilityGap,
    TraceabilityRequest,
    TraceabilityValidationError,
    ValidationViolation,
)

CARD_ID_RE = re.compile(r"^[A-Z][A-Z0-9_-]{1,31}$")
ENTITY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,95}$")
REPO_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)+$")
OWNER_ROLE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 &/_-]{1,79}$")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Patterns constructed dynamically to avoid self-matching static repo leak scanners.
LOCAL_PATH_RE = re.compile(
    r"(?:/" + "Users" + r"/|/" + "home" + r"/|\\\\" + "Users" + r"\\\\|[A-Za-z]:\\\\)"
)
SECRET_RE = re.compile(
    r"(?:BEGIN "
    + "(?:RSA|EC|OPENSSH|PRIVATE"
    + r" KEY)|AKIA[0-9A-Z]{16}|ghp"
    + r"_[A-Za-z0-9]{36}|github_"
    + r"pat_[A-Za-z0-9_]{20,})"
)

ALLOWED_TOP_LEVEL_KEYS = frozenset(
    {
        "request_id",
        "card_id",
        "choreography_ref",
        "actor_role",
        "services",
        "capabilities",
        "expected_version",
    }
)


def _check_policy_text(
    value: str,
    field: str,
    violations: list[ValidationViolation],
    entity_id: str | None = None,
) -> None:
    if EMAIL_RE.search(value) or LOCAL_PATH_RE.search(value):
        violations.append(
            ValidationViolation(
                code="POLICY_ANONYMITY_VIOLATION",
                field=field,
                message="Personal identifiers and local machine paths are prohibited (roles only).",
                entity_id=entity_id,
            )
        )
    if SECRET_RE.search(value):
        violations.append(
            ValidationViolation(
                code="POLICY_SECRET_VIOLATION",
                field=field,
                message="Secret or private key material is prohibited in traceability payloads.",
                entity_id=entity_id,
            )
        )


def _require_string(
    container: dict[str, Any],
    key: str,
    field: str,
    violations: list[ValidationViolation],
    entity_id: str | None = None,
    missing_code: str = "MISSING_FIELD",
) -> str | None:
    if key not in container or container[key] is None:
        violations.append(
            ValidationViolation(
                code=missing_code,
                field=field,
                message=f"Required field '{key}' is missing.",
                entity_id=entity_id,
            )
        )
        return None
    raw = container[key]
    if not isinstance(raw, str):
        violations.append(
            ValidationViolation(
                code="INVALID_TYPE",
                field=field,
                message=f"Field '{key}' must be a string.",
                entity_id=entity_id,
            )
        )
        return None
    stripped = raw.strip()
    if not stripped:
        violations.append(
            ValidationViolation(
                code=missing_code,
                field=field,
                message=f"Field '{key}' must not be blank.",
                entity_id=entity_id,
            )
        )
        return None
    _check_policy_text(stripped, field, violations, entity_id=entity_id)
    return stripped


def validate_choreography_ref(
    choreography_ref: Any, repo_root: pathlib.Path
) -> list[ValidationViolation]:
    """Validate that choreography_ref is a safe repo-relative path to an existing file."""
    violations: list[ValidationViolation] = []
    if not isinstance(choreography_ref, str) or not choreography_ref.strip():
        violations.append(
            ValidationViolation(
                code="INVALID_CHOREOGRAPHY_REF",
                field="choreography_ref",
                message="Choreography reference must be a non-empty relative path.",
            )
        )
        return violations

    ref = choreography_ref.strip()
    _check_policy_text(ref, "choreography_ref", violations)
    if ref.startswith("/") or "\\" in ref or ".." in pathlib.PurePosixPath(ref).parts:
        violations.append(
            ValidationViolation(
                code="INVALID_CHOREOGRAPHY_REF",
                field="choreography_ref",
                message="Choreography reference must be a repo-relative POSIX path without traversal.",
            )
        )
        return violations

    resolved_root = repo_root.resolve()
    candidate = (resolved_root / ref).resolve()
    try:
        candidate.relative_to(resolved_root)
    except ValueError:
        violations.append(
            ValidationViolation(
                code="INVALID_CHOREOGRAPHY_REF",
                field="choreography_ref",
                message="Choreography reference resolves outside the repository root.",
            )
        )
        return violations

    if not candidate.is_file():
        violations.append(
            ValidationViolation(
                code="CHOREOGRAPHY_REF_NOT_FOUND",
                field="choreography_ref",
                message=f"Choreography reference file does not exist: {ref}",
            )
        )
    return violations


def _validate_services(
    raw_services: Any,
    config: TraceabilityConfig,
    violations: list[ValidationViolation],
    gaps: list[TraceabilityGap],
) -> tuple[list[ServiceCatalogEntry], set[str]]:
    if not isinstance(raw_services, list):
        violations.append(
            ValidationViolation(
                code="INVALID_TYPE",
                field="services",
                message="Field 'services' must be a list of service catalog entries.",
            )
        )
        return [], set()

    if not raw_services:
        violations.append(
            ValidationViolation(
                code="EMPTY_COLLECTION",
                field="services",
                message="At least one service catalog entry is required.",
            )
        )
        return [], set()

    if len(raw_services) > config.max_services:
        violations.append(
            ValidationViolation(
                code="COLLECTION_LIMIT_EXCEEDED",
                field="services",
                message=f"Service count {len(raw_services)} exceeds limit {config.max_services}.",
            )
        )

    parsed: list[ServiceCatalogEntry] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(raw_services):
        prefix = f"services[{idx}]"
        if not isinstance(entry, dict):
            violations.append(
                ValidationViolation(
                    code="INVALID_TYPE",
                    field=prefix,
                    message="Service catalog entry must be an object.",
                )
            )
            continue

        service_id = _require_string(entry, "service_id", f"{prefix}.service_id", violations)
        if service_id is not None:
            if not ENTITY_ID_RE.match(service_id):
                violations.append(
                    ValidationViolation(
                        code="INVALID_FORMAT",
                        field=f"{prefix}.service_id",
                        message=f"Invalid service_id format: {service_id!r}",
                        entity_id=service_id,
                    )
                )
            elif service_id in seen_ids:
                violations.append(
                    ValidationViolation(
                        code="DUPLICATE_SERVICE_ID",
                        field=f"{prefix}.service_id",
                        message=f"Duplicate service_id '{service_id}'.",
                        entity_id=service_id,
                    )
                )
            else:
                seen_ids.add(service_id)

        name = _require_string(entry, "name", f"{prefix}.name", violations, entity_id=service_id)
        repo_slug = _require_string(
            entry, "repo_slug", f"{prefix}.repo_slug", violations, entity_id=service_id
        )
        if repo_slug is not None and not REPO_SLUG_RE.match(repo_slug):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.repo_slug",
                    message=f"repo_slug must be lowercase kebab-case, got {repo_slug!r}",
                    entity_id=service_id,
                )
            )

        owner = _require_string(
            entry,
            "owner",
            f"{prefix}.owner",
            violations,
            entity_id=service_id,
            missing_code="MISSING_SERVICE_OWNER",
        )
        if owner is None:
            gaps.append(
                TraceabilityGap(
                    gap_type="MISSING_SERVICE_OWNER",
                    capability_id=service_id or prefix,
                    reason="Service catalog entry is missing an accountable owning squad/role.",
                    missing_attribute="owner",
                )
            )
        elif not OWNER_ROLE_RE.match(owner):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.owner",
                    message=f"Service owner must be an organizational role, got {owner!r}",
                    entity_id=service_id,
                )
            )

        bounded_context = _require_string(
            entry,
            "bounded_context",
            f"{prefix}.bounded_context",
            violations,
            entity_id=service_id,
        )

        data_owner_raw = entry.get("data_owner", "")
        data_owner = ""
        if data_owner_raw is not None:
            if not isinstance(data_owner_raw, str):
                violations.append(
                    ValidationViolation(
                        code="INVALID_TYPE",
                        field=f"{prefix}.data_owner",
                        message="Field 'data_owner' must be a string.",
                        entity_id=service_id,
                    )
                )
            else:
                data_owner = data_owner_raw.strip()
                if data_owner:
                    _check_policy_text(
                        data_owner, f"{prefix}.data_owner", violations, entity_id=service_id
                    )

        if (
            service_id is not None
            and name is not None
            and repo_slug is not None
            and owner is not None
            and bounded_context is not None
        ):
            parsed.append(
                ServiceCatalogEntry(
                    service_id=service_id,
                    name=name,
                    repo_slug=repo_slug,
                    owner=owner,
                    bounded_context=bounded_context,
                    data_owner=data_owner,
                )
            )

    return parsed, seen_ids


def _validate_capabilities(
    raw_capabilities: Any,
    known_service_ids: set[str],
    config: TraceabilityConfig,
    violations: list[ValidationViolation],
    gaps: list[TraceabilityGap],
) -> list[BankingCapability]:
    if not isinstance(raw_capabilities, list):
        violations.append(
            ValidationViolation(
                code="INVALID_TYPE",
                field="capabilities",
                message="Field 'capabilities' must be a list of banking capabilities.",
            )
        )
        return []

    if not raw_capabilities:
        violations.append(
            ValidationViolation(
                code="EMPTY_COLLECTION",
                field="capabilities",
                message="At least one banking capability is required.",
            )
        )
        return []

    if len(raw_capabilities) > config.max_capabilities:
        violations.append(
            ValidationViolation(
                code="COLLECTION_LIMIT_EXCEEDED",
                field="capabilities",
                message=(
                    f"Capability count {len(raw_capabilities)} exceeds limit "
                    f"{config.max_capabilities}."
                ),
            )
        )

    parsed: list[BankingCapability] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(raw_capabilities):
        prefix = f"capabilities[{idx}]"
        if not isinstance(entry, dict):
            violations.append(
                ValidationViolation(
                    code="INVALID_TYPE",
                    field=prefix,
                    message="Banking capability entry must be an object.",
                )
            )
            continue

        cap_id = _require_string(entry, "capability_id", f"{prefix}.capability_id", violations)
        if cap_id is not None:
            if not ENTITY_ID_RE.match(cap_id):
                violations.append(
                    ValidationViolation(
                        code="INVALID_FORMAT",
                        field=f"{prefix}.capability_id",
                        message=f"Invalid capability_id format: {cap_id!r}",
                        entity_id=cap_id,
                    )
                )
            elif cap_id in seen_ids:
                violations.append(
                    ValidationViolation(
                        code="DUPLICATE_CAPABILITY_ID",
                        field=f"{prefix}.capability_id",
                        message=f"Duplicate capability_id '{cap_id}'.",
                        entity_id=cap_id,
                    )
                )
            else:
                seen_ids.add(cap_id)

        name = _require_string(entry, "name", f"{prefix}.name", violations, entity_id=cap_id)
        bdat_layer = _require_string(
            entry, "bdat_layer", f"{prefix}.bdat_layer", violations, entity_id=cap_id
        )
        if bdat_layer is not None:
            bdat_layer = bdat_layer.lower()
            if bdat_layer not in ALLOWED_BDAT_LAYERS:
                violations.append(
                    ValidationViolation(
                        code="INVALID_BDAT_LAYER",
                        field=f"{prefix}.bdat_layer",
                        message=(
                            f"bdat_layer must be one of {sorted(ALLOWED_BDAT_LAYERS)}, "
                            f"got {bdat_layer!r}"
                        ),
                        entity_id=cap_id,
                    )
                )

        owner = _require_string(
            entry,
            "owner",
            f"{prefix}.owner",
            violations,
            entity_id=cap_id,
            missing_code="MISSING_CAPABILITY_OWNER",
        )
        if owner is None:
            gaps.append(
                TraceabilityGap(
                    gap_type="MISSING_OWNER",
                    capability_id=cap_id or prefix,
                    reason="Banking capability lacks an accountable owner role.",
                    missing_attribute="owner",
                )
            )
        elif not OWNER_ROLE_RE.match(owner):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.owner",
                    message=f"Capability owner must be an organizational role, got {owner!r}",
                    entity_id=cap_id,
                )
            )

        criticality_raw = entry.get("criticality", "tier-1")
        criticality = "tier-1"
        if not isinstance(criticality_raw, str) or criticality_raw.strip().lower() not in ALLOWED_CRITICALITY:
            violations.append(
                ValidationViolation(
                    code="INVALID_CRITICALITY",
                    field=f"{prefix}.criticality",
                    message=f"criticality must be one of {sorted(ALLOWED_CRITICALITY)}.",
                    entity_id=cap_id,
                )
            )
        else:
            criticality = criticality_raw.strip().lower()

        raw_refs = entry.get("supporting_service_ids")
        valid_refs: list[str] = []
        if not isinstance(raw_refs, list) or len(raw_refs) == 0:
            violations.append(
                ValidationViolation(
                    code="MISSING_SUPPORTING_SERVICE",
                    field=f"{prefix}.supporting_service_ids",
                    message="Banking capability must map to at least one supporting service.",
                    entity_id=cap_id,
                )
            )
            gaps.append(
                TraceabilityGap(
                    gap_type="MISSING_SUPPORTING_SERVICE",
                    capability_id=cap_id or prefix,
                    reason="Banking capability has no supporting service mapped in catalog.",
                    missing_attribute="supporting_service_ids",
                )
            )
        else:
            seen_refs: set[str] = set()
            for r_idx, ref_id in enumerate(raw_refs):
                ref_field = f"{prefix}.supporting_service_ids[{r_idx}]"
                if not isinstance(ref_id, str) or not ref_id.strip():
                    violations.append(
                        ValidationViolation(
                            code="INVALID_TYPE",
                            field=ref_field,
                            message="Supporting service reference must be a non-blank string.",
                            entity_id=cap_id,
                        )
                    )
                    continue
                clean_ref = ref_id.strip()
                if clean_ref in seen_refs:
                    violations.append(
                        ValidationViolation(
                            code="DUPLICATE_SERVICE_REFERENCE",
                            field=ref_field,
                            message=f"Duplicate supporting service reference '{clean_ref}'.",
                            entity_id=cap_id,
                        )
                    )
                    continue
                seen_refs.add(clean_ref)
                if clean_ref not in known_service_ids:
                    violations.append(
                        ValidationViolation(
                            code="UNKNOWN_SUPPORTING_SERVICE",
                            field=ref_field,
                            message=f"Referenced service '{clean_ref}' is not in the service catalog.",
                            entity_id=cap_id,
                        )
                    )
                    gaps.append(
                        TraceabilityGap(
                            gap_type="UNMAPPED_SUPPORTING_SERVICE",
                            capability_id=cap_id or prefix,
                            reason=f"Supporting service '{clean_ref}' is missing from service catalog.",
                            missing_attribute=f"supporting_service_ids[{r_idx}]",
                        )
                    )
                else:
                    valid_refs.append(clean_ref)

        if (
            cap_id is not None
            and name is not None
            and bdat_layer is not None
            and owner is not None
            and valid_refs
        ):
            parsed.append(
                BankingCapability(
                    capability_id=cap_id,
                    name=name,
                    bdat_layer=bdat_layer,
                    owner=owner,
                    supporting_service_ids=tuple(valid_refs),
                    criticality=criticality,
                )
            )

    return parsed


def validate_and_parse_request(
    payload: Any, config: TraceabilityConfig
) -> TraceabilityRequest:
    """Validate raw traceability payload fail-closed and return an immutable TraceabilityRequest."""
    if not isinstance(payload, dict):
        raise TraceabilityValidationError(
            card_id="UNKNOWN",
            violations=(
                ValidationViolation(
                    code="MALFORMED_PAYLOAD",
                    field="$",
                    message="Traceability request payload must be a JSON object.",
                ),
            ),
        )

    violations: list[ValidationViolation] = []
    gaps: list[TraceabilityGap] = []

    raw_card = payload.get("card_id")
    card_hint = raw_card.strip() if isinstance(raw_card, str) and raw_card.strip() else "UNKNOWN"

    if config.strict_mode:
        for extra_key in sorted(set(payload.keys()) - ALLOWED_TOP_LEVEL_KEYS):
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

    choreo_ref = payload.get("choreography_ref")
    violations.extend(validate_choreography_ref(choreo_ref, config.repo_root))

    expected_version_raw = payload.get("expected_version")
    expected_version: int | None = None
    if expected_version_raw is not None:
        if isinstance(expected_version_raw, bool) or not isinstance(expected_version_raw, int) or expected_version_raw < 0:
            violations.append(
                ValidationViolation(
                    code="INVALID_EXPECTED_VERSION",
                    field="expected_version",
                    message=(
                        "expected_version must be a non-negative integer when provided, "
                        f"got {expected_version_raw!r}"
                    ),
                )
            )
        else:
            expected_version = expected_version_raw

    services, known_service_ids = _validate_services(
        payload.get("services"), config, violations, gaps
    )
    capabilities = _validate_capabilities(
        payload.get("capabilities"), known_service_ids, config, violations, gaps
    )

    if violations or gaps:
        raise TraceabilityValidationError(
            card_id=card_hint,
            violations=tuple(violations),
            gaps=tuple(gaps),
        )

    return TraceabilityRequest(
        request_id=request_id or "",
        card_id=card_id or "",
        choreography_ref=(choreo_ref or "").strip(),
        actor_role=actor_role or "",
        capabilities=tuple(capabilities),
        services=tuple(services),
        expected_version=expected_version,
    )
