"""Fail-closed input validation for BDAT-BA business entity and data ownership alignment."""
from __future__ import annotations

import re
from typing import Any

from bdat_ba.config import TraceabilityConfig
from bdat_ba.models import TraceabilityGap, TraceabilityValidationError, ValidationViolation
from bdat_ba.ownership_models import (
    ALLOWED_ACCESS_POLICIES,
    ALLOWED_DATA_CLASSIFICATIONS,
    FORBIDDEN_ACCESS_POLICIES,
    BusinessEntityOwnership,
    DataOwnershipRequest,
)
from bdat_ba.validation import (
    CARD_ID_RE,
    ENTITY_ID_RE,
    OWNER_ROLE_RE,
    _require_string,
    validate_choreography_ref,
)

BOUNDED_CONTEXT_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
DATA_STORE_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,95}$")
SCHEMA_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,95}$")

ALLOWED_OWNERSHIP_TOP_LEVEL_KEYS = frozenset(
    {"request_id", "card_id", "choreography_ref", "actor_role", "entities"}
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
                message="At least one banking business entity ownership entry is required.",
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
    batch_schema_owners: dict[tuple[str, str], str] = {}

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
                        message=f"Duplicate entity_id '{entity_id}' in alignment batch.",
                        entity_id=entity_id,
                    )
                )
            else:
                seen_entity_ids.add(entity_id)

        entity_name = _require_string(
            entry, "entity_name", f"{prefix}.entity_name", violations, entity_id=entity_id
        )

        bounded_context = _require_string(
            entry,
            "bounded_context",
            f"{prefix}.bounded_context",
            violations,
            entity_id=entity_id,
        )
        if bounded_context is not None and not BOUNDED_CONTEXT_RE.match(bounded_context):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.bounded_context",
                    message=f"bounded_context must be lowercase identifier, got {bounded_context!r}",
                    entity_id=entity_id,
                )
            )

        owner_service_id = _require_string(
            entry,
            "owner_service_id",
            f"{prefix}.owner_service_id",
            violations,
            entity_id=entity_id,
        )
        if owner_service_id is not None and not ENTITY_ID_RE.match(owner_service_id):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.owner_service_id",
                    message=f"Invalid owner_service_id format: {owner_service_id!r}",
                    entity_id=entity_id,
                )
            )

        owner_role = _require_string(
            entry,
            "owner_role",
            f"{prefix}.owner_role",
            violations,
            entity_id=entity_id,
            missing_code="MISSING_OWNER_ROLE",
        )
        if owner_role is None:
            gaps.append(
                TraceabilityGap(
                    gap_type="MISSING_OWNER_ROLE",
                    capability_id=entity_id or prefix,
                    reason="Business entity ownership entry lacks an accountable organizational role.",
                    missing_attribute="owner_role",
                )
            )
        elif not OWNER_ROLE_RE.match(owner_role):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.owner_role",
                    message=f"owner_role must be an organizational role, got {owner_role!r}",
                    entity_id=entity_id,
                )
            )

        data_store = _require_string(
            entry, "data_store", f"{prefix}.data_store", violations, entity_id=entity_id
        )
        if data_store is not None and not DATA_STORE_RE.match(data_store):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.data_store",
                    message=f"Invalid data_store identifier: {data_store!r}",
                    entity_id=entity_id,
                )
            )

        schema_name = _require_string(
            entry, "schema_name", f"{prefix}.schema_name", violations, entity_id=entity_id
        )
        if schema_name is not None and not SCHEMA_NAME_RE.match(schema_name):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.schema_name",
                    message=f"Invalid schema_name identifier: {schema_name!r}",
                    entity_id=entity_id,
                )
            )

        access_policy = _require_string(
            entry, "access_policy", f"{prefix}.access_policy", violations, entity_id=entity_id
        )
        if access_policy is not None:
            normalized_policy = access_policy.lower()
            if normalized_policy in FORBIDDEN_ACCESS_POLICIES:
                violations.append(
                    ValidationViolation(
                        code="DIRECT_DB_ACCESS_FORBIDDEN",
                        field=f"{prefix}.access_policy",
                        message=(
                            f"Cross-context access policy {normalized_policy!r} is forbidden; "
                            f"allowed: {sorted(ALLOWED_ACCESS_POLICIES)}."
                        ),
                        entity_id=entity_id,
                    )
                )
                access_policy = None
            elif normalized_policy not in ALLOWED_ACCESS_POLICIES:
                violations.append(
                    ValidationViolation(
                        code="INVALID_ACCESS_POLICY",
                        field=f"{prefix}.access_policy",
                        message=(
                            f"access_policy must be one of {sorted(ALLOWED_ACCESS_POLICIES)}, "
                            f"got {normalized_policy!r}"
                        ),
                        entity_id=entity_id,
                    )
                )
                access_policy = None
            else:
                access_policy = normalized_policy

        raw_class = entry.get("data_classification", "regulated_financial")
        data_classification = "regulated_financial"
        if (
            not isinstance(raw_class, str)
            or raw_class.strip().lower() not in ALLOWED_DATA_CLASSIFICATIONS
        ):
            violations.append(
                ValidationViolation(
                    code="INVALID_DATA_CLASSIFICATION",
                    field=f"{prefix}.data_classification",
                    message=(
                        "data_classification must be one of "
                        f"{sorted(ALLOWED_DATA_CLASSIFICATIONS)}."
                    ),
                    entity_id=entity_id,
                )
            )
        else:
            data_classification = raw_class.strip().lower()

        raw_ver = entry.get("expected_version", 0)
        expected_version: int | None = None
        if isinstance(raw_ver, bool) or not isinstance(raw_ver, int) or raw_ver < 0:
            violations.append(
                ValidationViolation(
                    code="INVALID_EXPECTED_VERSION",
                    field=f"{prefix}.expected_version",
                    message="expected_version must be a non-negative integer.",
                    entity_id=entity_id,
                )
            )
        else:
            expected_version = raw_ver

        if data_store is not None and schema_name is not None and owner_service_id is not None:
            schema_key = (data_store, schema_name)
            existing_owner = batch_schema_owners.get(schema_key)
            if existing_owner is not None and existing_owner != owner_service_id:
                violations.append(
                    ValidationViolation(
                        code="SHARED_DATA_STORE_CONFLICT",
                        field=f"{prefix}.schema_name",
                        message=(
                            f"Schema '{data_store}.{schema_name}' cannot be owned by both "
                            f"'{existing_owner}' and '{owner_service_id}'."
                        ),
                        entity_id=entity_id,
                    )
                )
            else:
                batch_schema_owners[schema_key] = owner_service_id

        if (
            entity_id is not None
            and entity_name is not None
            and bounded_context is not None
            and owner_service_id is not None
            and owner_role is not None
            and data_store is not None
            and schema_name is not None
            and access_policy is not None
            and expected_version is not None
        ):
            parsed.append(
                BusinessEntityOwnership(
                    entity_id=entity_id,
                    entity_name=entity_name,
                    bounded_context=bounded_context,
                    owner_service_id=owner_service_id,
                    owner_role=owner_role,
                    data_store=data_store,
                    schema_name=schema_name,
                    access_policy=access_policy,
                    data_classification=data_classification,
                    version=expected_version,
                    expected_version=expected_version,
                )
            )

    return parsed


def validate_and_parse_ownership_request(
    payload: Any, config: TraceabilityConfig
) -> DataOwnershipRequest:
    """Validate a business entity and data ownership alignment payload fail-closed."""
    if not isinstance(payload, dict):
        raise TraceabilityValidationError(
            card_id="UNKNOWN",
            violations=(
                ValidationViolation(
                    code="MALFORMED_PAYLOAD",
                    field="$",
                    message="Ownership alignment request payload must be a JSON object.",
                ),
            ),
        )

    violations: list[ValidationViolation] = []
    gaps: list[TraceabilityGap] = []

    raw_card = payload.get("card_id")
    card_hint = raw_card.strip() if isinstance(raw_card, str) and raw_card.strip() else "UNKNOWN"

    if config.strict_mode:
        for extra_key in sorted(set(payload.keys()) - ALLOWED_OWNERSHIP_TOP_LEVEL_KEYS):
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

    entities = _validate_entities(payload.get("entities"), config, violations, gaps)

    if violations or gaps:
        raise TraceabilityValidationError(
            card_id=card_hint,
            violations=tuple(violations),
            gaps=tuple(gaps),
        )

    return DataOwnershipRequest(
        request_id=request_id or "",
        card_id=card_id or "",
        choreography_ref=(choreo_ref or "").strip(),
        actor_role=actor_role or "",
        entities=tuple(entities),
    )
