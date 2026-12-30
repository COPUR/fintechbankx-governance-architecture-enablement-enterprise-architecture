"""Fail-closed validation for BDAT-BA banking business entity and data ownership alignment."""
from __future__ import annotations

import re
from typing import Any

from bdat_ba.config import TraceabilityConfig
from bdat_ba.data_ownership_models import (
    ALLOWED_ACCESS_MODES,
    ALLOWED_DATA_CLASSIFICATIONS,
    BusinessEntityOwnership,
    DataOwnershipRequest,
    DataOwnershipValidationError,
)
from bdat_ba.models import TraceabilityGap, ValidationViolation
from bdat_ba.validation import (
    CARD_ID_RE,
    ENTITY_ID_RE,
    OWNER_ROLE_RE,
    _require_string,
    validate_choreography_ref,
)

SCHEMA_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
ALLOWED_DATA_OWNERSHIP_TOP_LEVEL_KEYS = frozenset(
    {
        "request_id",
        "idempotency_key",
        "card_id",
        "choreography_ref",
        "actor_role",
        "entities",
    }
)


def _validate_entities(
    raw_entities: Any,
    config: TraceabilityConfig,
    violations: list[ValidationViolation],
    gaps: list[TraceabilityGap],
) -> list[BusinessEntityOwnership]:
    if not isinstance(raw_entities, list):
        violations.append(
            ValidationViolation(
                code="INVALID_TYPE",
                field="entities",
                message="Field 'entities' must be a list of business entity ownership entries.",
            )
        )
        return []

    if not raw_entities:
        violations.append(
            ValidationViolation(
                code="EMPTY_COLLECTION",
                field="entities",
                message="At least one business entity ownership entry is required.",
            )
        )
        return []

    if len(raw_entities) > config.max_entities:
        violations.append(
            ValidationViolation(
                code="COLLECTION_LIMIT_EXCEEDED",
                field="entities",
                message=f"Entity count {len(raw_entities)} exceeds limit {config.max_entities}.",
            )
        )

    parsed: list[BusinessEntityOwnership] = []
    seen_entity_ids: set[str] = set()
    schema_owners: dict[str, str] = {}

    for idx, entry in enumerate(raw_entities):
        prefix = f"entities[{idx}]"
        if not isinstance(entry, dict):
            violations.append(
                ValidationViolation(
                    code="INVALID_TYPE",
                    field=prefix,
                    message="Business entity ownership entry must be an object.",
                )
            )
            continue

        entity_id = _require_string(entry, "entity_id", f"{prefix}.entity_id", violations)
        if entity_id is not None:
            if not ENTITY_ID_RE.match(entity_id):
                violations.append(
                    ValidationViolation(
                        code="INVALID_FORMAT",
                        field=f"{prefix}.entity_id",
                        message=f"Invalid entity_id format: {entity_id!r}",
                        entity_id=entity_id,
                    )
                )
            elif entity_id in seen_entity_ids:
                violations.append(
                    ValidationViolation(
                        code="DUPLICATE_ENTITY_ID",
                        field=f"{prefix}.entity_id",
                        message=f"Duplicate entity_id '{entity_id}'.",
                        entity_id=entity_id,
                    )
                )
            else:
                seen_entity_ids.add(entity_id)

        name = _require_string(entry, "name", f"{prefix}.name", violations, entity_id=entity_id)
        bounded_context = _require_string(
            entry,
            "bounded_context",
            f"{prefix}.bounded_context",
            violations,
            entity_id=entity_id,
        )

        owning_service_id = _require_string(
            entry,
            "owning_service_id",
            f"{prefix}.owning_service_id",
            violations,
            entity_id=entity_id,
            missing_code="MISSING_OWNING_SERVICE",
        )
        if owning_service_id is None:
            gaps.append(
                TraceabilityGap(
                    gap_type="MISSING_OWNING_SERVICE",
                    capability_id=entity_id or prefix,
                    reason="Business entity lacks a single accountable owning service.",
                    missing_attribute="owning_service_id",
                )
            )
        elif not ENTITY_ID_RE.match(owning_service_id):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.owning_service_id",
                    message=f"Invalid owning_service_id format: {owning_service_id!r}",
                    entity_id=entity_id,
                )
            )

        data_owner = _require_string(
            entry,
            "data_owner",
            f"{prefix}.data_owner",
            violations,
            entity_id=entity_id,
            missing_code="MISSING_DATA_OWNER",
        )
        if data_owner is None:
            gaps.append(
                TraceabilityGap(
                    gap_type="MISSING_DATA_OWNER",
                    capability_id=entity_id or prefix,
                    reason="Business entity lacks an accountable data owner role.",
                    missing_attribute="data_owner",
                )
            )
        elif not OWNER_ROLE_RE.match(data_owner):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.data_owner",
                    message=f"Data owner must be an organizational role, got {data_owner!r}",
                    entity_id=entity_id,
                )
            )

        schema_name = _require_string(
            entry, "schema_name", f"{prefix}.schema_name", violations, entity_id=entity_id
        )
        if schema_name is not None:
            if not SCHEMA_NAME_RE.match(schema_name):
                violations.append(
                    ValidationViolation(
                        code="INVALID_FORMAT",
                        field=f"{prefix}.schema_name",
                        message=f"schema_name must be lowercase snake_case, got {schema_name!r}",
                        entity_id=entity_id,
                    )
                )
            elif owning_service_id is not None:
                existing_owner = schema_owners.get(schema_name)
                if existing_owner is not None and existing_owner != owning_service_id:
                    violations.append(
                        ValidationViolation(
                            code="SHARED_SCHEMA_OWNERSHIP_CONFLICT",
                            field=f"{prefix}.schema_name",
                            message=(
                                f"Schema '{schema_name}' cannot be owned by both "
                                f"'{existing_owner}' and '{owning_service_id}'."
                            ),
                            entity_id=entity_id,
                        )
                    )
                    gaps.append(
                        TraceabilityGap(
                            gap_type="SHARED_SCHEMA_OWNERSHIP_CONFLICT",
                            capability_id=entity_id or prefix,
                            reason=f"Schema '{schema_name}' has multiple claiming services.",
                            missing_attribute="schema_name",
                        )
                    )
                else:
                    schema_owners[schema_name] = owning_service_id

        access_mode = _require_string(
            entry, "access_mode", f"{prefix}.access_mode", violations, entity_id=entity_id
        )
        if access_mode is not None:
            access_mode = access_mode.lower()
            if access_mode not in ALLOWED_ACCESS_MODES:
                violations.append(
                    ValidationViolation(
                        code="DIRECT_DB_ACCESS_FORBIDDEN",
                        field=f"{prefix}.access_mode",
                        message=(
                            f"access_mode must be one of {sorted(ALLOWED_ACCESS_MODES)} "
                            f"(no direct DB access), got {access_mode!r}"
                        ),
                        entity_id=entity_id,
                    )
                )

        classification_raw = entry.get("classification", "confidential")
        classification = "confidential"
        if (
            not isinstance(classification_raw, str)
            or classification_raw.strip().lower() not in ALLOWED_DATA_CLASSIFICATIONS
        ):
            violations.append(
                ValidationViolation(
                    code="INVALID_CLASSIFICATION",
                    field=f"{prefix}.classification",
                    message=(
                        f"classification must be one of "
                        f"{sorted(ALLOWED_DATA_CLASSIFICATIONS)}."
                    ),
                    entity_id=entity_id,
                )
            )
        else:
            classification = classification_raw.strip().lower()

        if (
            entity_id is not None
            and name is not None
            and bounded_context is not None
            and owning_service_id is not None
            and data_owner is not None
            and schema_name is not None
            and access_mode is not None
        ):
            parsed.append(
                BusinessEntityOwnership(
                    entity_id=entity_id,
                    name=name,
                    bounded_context=bounded_context,
                    owning_service_id=owning_service_id,
                    data_owner=data_owner,
                    schema_name=schema_name,
                    access_mode=access_mode,
                    classification=classification,
                )
            )

    return parsed


def validate_and_parse_data_ownership_request(
    payload: Any, config: TraceabilityConfig
) -> DataOwnershipRequest:
    """Validate raw data ownership payload fail-closed and return DataOwnershipRequest."""
    if not isinstance(payload, dict):
        raise DataOwnershipValidationError(
            card_id="UNKNOWN",
            violations=(
                ValidationViolation(
                    code="MALFORMED_PAYLOAD",
                    field="$",
                    message="Data ownership request payload must be a JSON object.",
                ),
            ),
        )

    violations: list[ValidationViolation] = []
    gaps: list[TraceabilityGap] = []

    raw_card = payload.get("card_id")
    card_hint = raw_card.strip() if isinstance(raw_card, str) and raw_card.strip() else "UNKNOWN"

    if config.strict_mode:
        for extra_key in sorted(set(payload.keys()) - ALLOWED_DATA_OWNERSHIP_TOP_LEVEL_KEYS):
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

    idempotency_key = _require_string(
        payload,
        "idempotency_key",
        "idempotency_key",
        violations,
        missing_code="MISSING_IDEMPOTENCY_KEY",
    )
    if idempotency_key is not None and not ENTITY_ID_RE.match(idempotency_key):
        violations.append(
            ValidationViolation(
                code="INVALID_FORMAT",
                field="idempotency_key",
                message=f"Invalid idempotency_key format: {idempotency_key!r}",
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

    entities = _validate_entities(payload.get("entities"), config, violations, gaps)

    if violations or gaps:
        raise DataOwnershipValidationError(
            card_id=card_hint,
            violations=tuple(violations),
            gaps=tuple(gaps),
        )

    return DataOwnershipRequest(
        request_id=request_id or "",
        idempotency_key=idempotency_key or "",
        card_id=card_id or "",
        choreography_ref=(choreo_ref or "").strip(),
        actor_role=actor_role or "",
        entities=tuple(entities),
    )
