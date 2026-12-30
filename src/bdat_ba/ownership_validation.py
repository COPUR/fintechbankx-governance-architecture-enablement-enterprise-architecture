"""Fail-closed input validation and single-owner enforcement for BDAT-BA data ownership."""
from __future__ import annotations

import re
from typing import Any

from bdat_ba.config import TraceabilityConfig
from bdat_ba.ownership_models import (
    ALLOWED_ACCESS_POLICIES,
    ALLOWED_DATA_CLASSIFICATIONS,
    FORBIDDEN_ACCESS_POLICIES,
    BusinessEntityOwnership,
    DataOwnershipGap,
    DataOwnershipRequest,
    DataOwnershipValidationError,
    DataOwnershipViolation,
)
from bdat_ba.validation import (
    CARD_ID_RE,
    EMAIL_RE,
    ENTITY_ID_RE,
    LOCAL_PATH_RE,
    OWNER_ROLE_RE,
    SECRET_RE,
    validate_choreography_ref,
)

SCHEMA_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
BOUNDED_CONTEXT_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")

ALLOWED_OWNERSHIP_TOP_LEVEL_KEYS = frozenset(
    {"request_id", "card_id", "choreography_ref", "actor_role", "entities"}
)


def _check_policy(
    value: str,
    field: str,
    violations: list[DataOwnershipViolation],
    entity_id: str | None = None,
) -> None:
    if EMAIL_RE.search(value) or LOCAL_PATH_RE.search(value):
        violations.append(
            DataOwnershipViolation(
                code="POLICY_ANONYMITY_VIOLATION",
                field=field,
                message="Personal identifiers and local machine paths are prohibited (roles only).",
                entity_id=entity_id,
            )
        )
    if SECRET_RE.search(value):
        violations.append(
            DataOwnershipViolation(
                code="POLICY_SECRET_VIOLATION",
                field=field,
                message="Secret or private key material is prohibited in ownership payloads.",
                entity_id=entity_id,
            )
        )


def _require_str(
    container: dict[str, Any],
    key: str,
    field: str,
    violations: list[DataOwnershipViolation],
    entity_id: str | None = None,
    missing_code: str = "MISSING_FIELD",
) -> str | None:
    raw = container.get(key)
    if raw is None:
        violations.append(
            DataOwnershipViolation(
                code=missing_code,
                field=field,
                message=f"Required field '{key}' is missing.",
                entity_id=entity_id,
            )
        )
        return None
    if not isinstance(raw, str):
        violations.append(
            DataOwnershipViolation(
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
            DataOwnershipViolation(
                code=missing_code,
                field=field,
                message=f"Field '{key}' must not be blank.",
                entity_id=entity_id,
            )
        )
        return None
    _check_policy(stripped, field, violations, entity_id=entity_id)
    return stripped


def _parse_entities(
    raw_entities: Any,
    config: TraceabilityConfig,
    violations: list[DataOwnershipViolation],
    gaps: list[DataOwnershipGap],
) -> tuple[BusinessEntityOwnership, ...]:
    if not isinstance(raw_entities, list):
        violations.append(
            DataOwnershipViolation(
                code="INVALID_TYPE",
                field="entities",
                message="Field 'entities' must be a list of business entity ownership records.",
            )
        )
        return ()
    if not raw_entities:
        violations.append(
            DataOwnershipViolation(
                code="EMPTY_ENTITIES",
                field="entities",
                message="At least one business entity ownership mapping is required.",
            )
        )
        return ()
    if len(raw_entities) > config.max_entities:
        violations.append(
            DataOwnershipViolation(
                code="ENTITIES_LIMIT_EXCEEDED",
                field="entities",
                message=f"Entity count {len(raw_entities)} exceeds limit {config.max_entities}.",
            )
        )
        return ()

    parsed: list[BusinessEntityOwnership] = []
    seen_ids: set[str] = set()
    schema_owners: dict[str, tuple[str, str]] = {}

    for idx, item in enumerate(raw_entities):
        prefix = f"entities[{idx}]"
        if not isinstance(item, dict):
            violations.append(
                DataOwnershipViolation(
                    code="INVALID_ENTITY_ENTRY",
                    field=prefix,
                    message="Each entity ownership entry must be a JSON object.",
                )
            )
            continue

        entity_id = _require_str(item, "entity_id", f"{prefix}.entity_id", violations)
        if entity_id:
            if not ENTITY_ID_RE.match(entity_id):
                violations.append(
                    DataOwnershipViolation(
                        code="INVALID_ENTITY_ID",
                        field=f"{prefix}.entity_id",
                        message=f"Entity ID {entity_id!r} has invalid format.",
                        entity_id=entity_id,
                    )
                )
            elif entity_id in seen_ids:
                violations.append(
                    DataOwnershipViolation(
                        code="DUPLICATE_ENTITY_ID",
                        field=f"{prefix}.entity_id",
                        message=f"Duplicate business entity ID '{entity_id}'.",
                        entity_id=entity_id,
                    )
                )
            else:
                seen_ids.add(entity_id)

        eid_label = entity_id or prefix
        name = _require_str(item, "name", f"{prefix}.name", violations, entity_id=eid_label)
        bounded_context = _require_str(
            item, "bounded_context", f"{prefix}.bounded_context", violations, entity_id=eid_label
        )
        if bounded_context and not BOUNDED_CONTEXT_RE.match(bounded_context):
            violations.append(
                DataOwnershipViolation(
                    code="INVALID_BOUNDED_CONTEXT",
                    field=f"{prefix}.bounded_context",
                    message=f"Bounded context {bounded_context!r} must be lowercase identifier.",
                    entity_id=eid_label,
                )
            )

        owning_service_id = _require_str(
            item,
            "owning_service_id",
            f"{prefix}.owning_service_id",
            violations,
            entity_id=eid_label,
            missing_code="MISSING_OWNING_SERVICE",
        )
        if owning_service_id is None:
            gaps.append(
                DataOwnershipGap(
                    gap_type="MISSING_DATA_OWNER",
                    entity_id=eid_label,
                    reason="Business entity has no owning bounded-context service.",
                    missing_attribute="owning_service_id",
                )
            )
        elif not ENTITY_ID_RE.match(owning_service_id):
            violations.append(
                DataOwnershipViolation(
                    code="INVALID_SERVICE_ID",
                    field=f"{prefix}.owning_service_id",
                    message=f"Owning service ID {owning_service_id!r} has invalid format.",
                    entity_id=eid_label,
                )
            )

        owner_role = _require_str(
            item,
            "owner_role",
            f"{prefix}.owner_role",
            violations,
            entity_id=eid_label,
            missing_code="MISSING_DATA_OWNER",
        )
        if owner_role is None:
            gaps.append(
                DataOwnershipGap(
                    gap_type="MISSING_DATA_OWNER",
                    entity_id=eid_label,
                    reason="Business entity is missing an accountable data owner role.",
                    missing_attribute="owner_role",
                )
            )
        elif not OWNER_ROLE_RE.match(owner_role):
            violations.append(
                DataOwnershipViolation(
                    code="INVALID_OWNER_ROLE",
                    field=f"{prefix}.owner_role",
                    message=f"Owner role {owner_role!r} must be a role or squad name.",
                    entity_id=eid_label,
                )
            )

        schema = _require_str(
            item, "data_store_schema", f"{prefix}.data_store_schema", violations, entity_id=eid_label
        )
        if schema and not SCHEMA_NAME_RE.match(schema):
            violations.append(
                DataOwnershipViolation(
                    code="INVALID_SCHEMA_NAME",
                    field=f"{prefix}.data_store_schema",
                    message=f"Data store schema {schema!r} must match lowercase snake_case.",
                    entity_id=eid_label,
                )
            )
        elif schema and owning_service_id:
            existing = schema_owners.get(schema)
            if existing is not None and existing[0] != owning_service_id:
                violations.append(
                    DataOwnershipViolation(
                        code="SHARED_SCHEMA_VIOLATION",
                        field=f"{prefix}.data_store_schema",
                        message=(
                            f"Schema '{schema}' is already owned by '{existing[0]}'; "
                            f"service '{owning_service_id}' cannot share the same schema."
                        ),
                        entity_id=eid_label,
                    )
                )
                gaps.append(
                    DataOwnershipGap(
                        gap_type="SHARED_SCHEMA_VIOLATION",
                        entity_id=eid_label,
                        reason=f"Schema '{schema}' violates single-owner persistence rule.",
                        missing_attribute="data_store_schema",
                    )
                )
            else:
                schema_owners[schema] = (owning_service_id, eid_label)

        access_policy = _require_str(
            item, "access_policy", f"{prefix}.access_policy", violations, entity_id=eid_label
        )
        if access_policy:
            normalized_policy = access_policy.lower()
            if normalized_policy in FORBIDDEN_ACCESS_POLICIES:
                violations.append(
                    DataOwnershipViolation(
                        code="DIRECT_DB_ACCESS_FORBIDDEN",
                        field=f"{prefix}.access_policy",
                        message=(
                            f"Access policy {access_policy!r} is forbidden; "
                            "cross-service access must use API contracts or events only."
                        ),
                        entity_id=eid_label,
                    )
                )
                gaps.append(
                    DataOwnershipGap(
                        gap_type="DIRECT_DB_ACCESS_FORBIDDEN",
                        entity_id=eid_label,
                        reason="Direct cross-service database access violates data ownership policy.",
                        missing_attribute="access_policy",
                    )
                )
            elif normalized_policy not in ALLOWED_ACCESS_POLICIES:
                violations.append(
                    DataOwnershipViolation(
                        code="INVALID_ACCESS_POLICY",
                        field=f"{prefix}.access_policy",
                        message=(
                            f"Access policy {access_policy!r} must be one of "
                            f"{sorted(ALLOWED_ACCESS_POLICIES)}."
                        ),
                        entity_id=eid_label,
                    )
                )
            access_policy = normalized_policy

        classification = _require_str(
            item,
            "data_classification",
            f"{prefix}.data_classification",
            violations,
            entity_id=eid_label,
        )
        if classification:
            normalized_cls = classification.lower()
            if normalized_cls not in ALLOWED_DATA_CLASSIFICATIONS:
                violations.append(
                    DataOwnershipViolation(
                        code="INVALID_DATA_CLASSIFICATION",
                        field=f"{prefix}.data_classification",
                        message=(
                            f"Data classification {classification!r} must be one of "
                            f"{sorted(ALLOWED_DATA_CLASSIFICATIONS)}."
                        ),
                        entity_id=eid_label,
                    )
                )
            classification = normalized_cls

        if all(
            (
                entity_id,
                name,
                bounded_context,
                owning_service_id,
                owner_role,
                schema,
                access_policy,
                classification,
            )
        ):
            parsed.append(
                BusinessEntityOwnership(
                    entity_id=entity_id,  # type: ignore[arg-type]
                    name=name,  # type: ignore[arg-type]
                    bounded_context=bounded_context,  # type: ignore[arg-type]
                    owning_service_id=owning_service_id,  # type: ignore[arg-type]
                    owner_role=owner_role,  # type: ignore[arg-type]
                    data_store_schema=schema,  # type: ignore[arg-type]
                    access_policy=access_policy,  # type: ignore[arg-type]
                    data_classification=classification,  # type: ignore[arg-type]
                )
            )

    return tuple(parsed)


def validate_and_parse_ownership_request(
    payload: Any,
    config: TraceabilityConfig,
) -> DataOwnershipRequest:
    """Validate an incoming business entity data ownership payload fail-closed."""
    if not isinstance(payload, dict):
        raise DataOwnershipValidationError(
            card_id="UNKNOWN",
            violations=(
                DataOwnershipViolation(
                    code="MALFORMED_PAYLOAD",
                    field="$",
                    message="Ownership alignment payload must be a JSON object.",
                ),
            ),
        )

    violations: list[DataOwnershipViolation] = []
    gaps: list[DataOwnershipGap] = []

    raw_card_id = payload.get("card_id")
    card_label = raw_card_id.strip() if isinstance(raw_card_id, str) and raw_card_id.strip() else "UNKNOWN"

    if config.strict_mode:
        for key in sorted(set(payload.keys()) - ALLOWED_OWNERSHIP_TOP_LEVEL_KEYS):
            violations.append(
                DataOwnershipViolation(
                    code="UNEXPECTED_FIELD",
                    field=key,
                    message=f"Unexpected top-level field '{key}' is rejected in strict mode.",
                )
            )

    request_id = _require_str(payload, "request_id", "request_id", violations)
    if request_id and not ENTITY_ID_RE.match(request_id):
        violations.append(
            DataOwnershipViolation(
                code="INVALID_REQUEST_ID",
                field="request_id",
                message=f"Request ID {request_id!r} has invalid format.",
            )
        )

    card_id = _require_str(payload, "card_id", "card_id", violations)
    if card_id and not CARD_ID_RE.match(card_id):
        violations.append(
            DataOwnershipViolation(
                code="INVALID_CARD_ID",
                field="card_id",
                message=f"Card ID {card_id!r} must match uppercase identifier format.",
            )
        )

    choreography_ref = payload.get("choreography_ref", config.default_choreography_ref)
    for v in validate_choreography_ref(choreography_ref, config.repo_root):
        violations.append(
            DataOwnershipViolation(
                code=v.code,
                field=v.field,
                message=v.message,
                entity_id=v.entity_id,
            )
        )

    actor_role = _require_str(payload, "actor_role", "actor_role", violations)
    if actor_role and not OWNER_ROLE_RE.match(actor_role):
        violations.append(
            DataOwnershipViolation(
                code="INVALID_ACTOR_ROLE",
                field="actor_role",
                message=f"Actor role {actor_role!r} must be a role or squad identifier.",
            )
        )

    entities = _parse_entities(payload.get("entities"), config, violations, gaps)

    if violations or gaps:
        raise DataOwnershipValidationError(
            card_id=card_label,
            violations=tuple(violations),
            gaps=tuple(gaps),
        )

    return DataOwnershipRequest(
        request_id=request_id,  # type: ignore[arg-type]
        card_id=card_id,  # type: ignore[arg-type]
        choreography_ref=str(choreography_ref).strip(),
        actor_role=actor_role,  # type: ignore[arg-type]
        entities=entities,
    )
