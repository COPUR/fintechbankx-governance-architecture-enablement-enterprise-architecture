"""Fail-closed input validation and data ownership conflict detection for BDAT-BA."""
from __future__ import annotations

import re
from typing import Any

from bdat_ba.config import TraceabilityConfig
from bdat_ba.models import ServiceCatalogEntry, TraceabilityGap, ValidationViolation
from bdat_ba.ownership_models import (
    ALLOWED_ACCESS_POLICIES,
    ALLOWED_DATA_CLASSIFICATIONS,
    BusinessEntityOwnership,
    DataOwnershipConflict,
    DataOwnershipRequest,
    DataOwnershipValidationError,
)
from bdat_ba.validation import (
    CARD_ID_RE,
    ENTITY_ID_RE,
    OWNER_ROLE_RE,
    _require_string,
    _validate_services,
    validate_choreography_ref,
)

DATA_STORE_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
ALLOWED_OWNERSHIP_TOP_LEVEL_KEYS = frozenset(
    {
        "request_id",
        "card_id",
        "choreography_ref",
        "actor_role",
        "services",
        "business_entities",
    }
)


def _validate_business_entities(
    raw_entities: Any,
    services_by_id: dict[str, ServiceCatalogEntry],
    config: TraceabilityConfig,
    violations: list[ValidationViolation],
    conflicts: list[DataOwnershipConflict],
) -> list[BusinessEntityOwnership]:
    if not isinstance(raw_entities, list):
        violations.append(
            ValidationViolation(
                code="INVALID_TYPE",
                field="business_entities",
                message="Field 'business_entities' must be a list of business entity entries.",
            )
        )
        return []

    if not raw_entities:
        violations.append(
            ValidationViolation(
                code="EMPTY_COLLECTION",
                field="business_entities",
                message="At least one banking business entity is required.",
            )
        )
        return []

    if len(raw_entities) > config.max_entities:
        violations.append(
            ValidationViolation(
                code="COLLECTION_LIMIT_EXCEEDED",
                field="business_entities",
                message=(
                    f"Business entity count {len(raw_entities)} exceeds limit "
                    f"{config.max_entities}."
                ),
            )
        )

    parsed: list[BusinessEntityOwnership] = []
    seen_entities: dict[str, tuple[str, str]] = {}
    store_owners: dict[str, tuple[str, str]] = {}

    for idx, entry in enumerate(raw_entities):
        prefix = f"business_entities[{idx}]"
        if not isinstance(entry, dict):
            violations.append(
                ValidationViolation(
                    code="INVALID_TYPE",
                    field=prefix,
                    message="Business entity entry must be an object.",
                )
            )
            continue

        entity_id = _require_string(entry, "entity_id", f"{prefix}.entity_id", violations)
        entity_label = entity_id or prefix
        if entity_id is not None and not ENTITY_ID_RE.match(entity_id):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.entity_id",
                    message=f"Invalid entity_id format: {entity_id!r}",
                    entity_id=entity_id,
                )
            )

        entity_name = _require_string(
            entry, "entity_name", f"{prefix}.entity_name", violations, entity_id=entity_id
        )
        aggregate_root = _require_string(
            entry, "aggregate_root", f"{prefix}.aggregate_root", violations, entity_id=entity_id
        )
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
        owning_service: ServiceCatalogEntry | None = None
        if owning_service_id is None:
            conflicts.append(
                DataOwnershipConflict(
                    conflict_type="MISSING_OWNING_SERVICE",
                    entity_id=entity_label,
                    reason="Business entity is missing an owning bounded-context service.",
                )
            )
        elif owning_service_id not in services_by_id:
            violations.append(
                ValidationViolation(
                    code="UNKNOWN_OWNING_SERVICE",
                    field=f"{prefix}.owning_service_id",
                    message=(
                        f"Owning service '{owning_service_id}' for entity '{entity_label}' "
                        "is not registered in the service catalog."
                    ),
                    entity_id=entity_label,
                )
            )
            conflicts.append(
                DataOwnershipConflict(
                    conflict_type="UNKNOWN_OWNING_SERVICE",
                    entity_id=entity_label,
                    reason=f"Owning service '{owning_service_id}' is not in the service catalog.",
                    conflicting_services=(owning_service_id,),
                )
            )
        else:
            owning_service = services_by_id[owning_service_id]

        data_owner = _require_string(
            entry,
            "data_owner",
            f"{prefix}.data_owner",
            violations,
            entity_id=entity_id,
            missing_code="MISSING_DATA_OWNER",
        )
        if data_owner is None:
            conflicts.append(
                DataOwnershipConflict(
                    conflict_type="MISSING_DATA_OWNER",
                    entity_id=entity_label,
                    reason="Business entity is missing an accountable data owner role.",
                )
            )
        elif not OWNER_ROLE_RE.match(data_owner):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.data_owner",
                    message=f"data_owner must be an organizational role, got {data_owner!r}",
                    entity_id=entity_label,
                )
            )

        data_store = _require_string(
            entry,
            "data_store",
            f"{prefix}.data_store",
            violations,
            entity_id=entity_id,
        )
        if data_store is not None and not DATA_STORE_RE.match(data_store):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.data_store",
                    message=f"data_store must be lowercase snake_case, got {data_store!r}",
                    entity_id=entity_label,
                )
            )

        access_policy_raw = _require_string(
            entry,
            "access_policy",
            f"{prefix}.access_policy",
            violations,
            entity_id=entity_id,
        )
        access_policy: str | None = None
        if access_policy_raw is not None:
            normalized_policy = access_policy_raw.lower()
            if normalized_policy not in ALLOWED_ACCESS_POLICIES:
                violations.append(
                    ValidationViolation(
                        code="FORBIDDEN_ACCESS_POLICY",
                        field=f"{prefix}.access_policy",
                        message=(
                            f"Access policy {normalized_policy!r} violates API/events-only rule; "
                            f"allowed: {sorted(ALLOWED_ACCESS_POLICIES)}."
                        ),
                        entity_id=entity_label,
                    )
                )
                conflicts.append(
                    DataOwnershipConflict(
                        conflict_type="FORBIDDEN_ACCESS_POLICY",
                        entity_id=entity_label,
                        reason=(
                            f"Entity '{entity_label}' declares forbidden access policy "
                            f"'{normalized_policy}' (cross-service direct DB access prohibited)."
                        ),
                        conflicting_services=(owning_service_id,) if owning_service_id else (),
                        data_store=data_store,
                    )
                )
            else:
                access_policy = normalized_policy

        classification_raw = entry.get("data_classification", "confidential")
        data_classification = "confidential"
        if (
            not isinstance(classification_raw, str)
            or classification_raw.strip().lower() not in ALLOWED_DATA_CLASSIFICATIONS
        ):
            violations.append(
                ValidationViolation(
                    code="INVALID_DATA_CLASSIFICATION",
                    field=f"{prefix}.data_classification",
                    message=(
                        "data_classification must be one of "
                        f"{sorted(ALLOWED_DATA_CLASSIFICATIONS)}."
                    ),
                    entity_id=entity_label,
                )
            )
        else:
            data_classification = classification_raw.strip().lower()

        if owning_service is not None and bounded_context is not None:
            if owning_service.bounded_context.lower() != bounded_context.lower():
                violations.append(
                    ValidationViolation(
                        code="BOUNDED_CONTEXT_MISMATCH",
                        field=f"{prefix}.bounded_context",
                        message=(
                            f"Entity '{entity_label}' bounded_context '{bounded_context}' "
                            f"conflicts with owning service '{owning_service.service_id}' "
                            f"context '{owning_service.bounded_context}'."
                        ),
                        entity_id=entity_label,
                    )
                )
                conflicts.append(
                    DataOwnershipConflict(
                        conflict_type="BOUNDED_CONTEXT_MISMATCH",
                        entity_id=entity_label,
                        reason=(
                            f"Bounded context '{bounded_context}' does not match owning service "
                            f"'{owning_service.service_id}' ('{owning_service.bounded_context}')."
                        ),
                        conflicting_services=(owning_service.service_id,),
                        data_store=data_store,
                    )
                )

        if owning_service is not None and data_owner is not None and owning_service.data_owner:
            if owning_service.data_owner.lower() != data_owner.lower():
                violations.append(
                    ValidationViolation(
                        code="CONFLICTING_DATA_OWNER",
                        field=f"{prefix}.data_owner",
                        message=(
                            f"Entity '{entity_label}' data_owner '{data_owner}' contradicts "
                            f"owning service data_owner '{owning_service.data_owner}'."
                        ),
                        entity_id=entity_label,
                    )
                )
                conflicts.append(
                    DataOwnershipConflict(
                        conflict_type="CONFLICTING_DATA_OWNER",
                        entity_id=entity_label,
                        reason=(
                            f"Data owner '{data_owner}' contradicts service catalog owner "
                            f"'{owning_service.data_owner}'."
                        ),
                        conflicting_services=(owning_service.service_id,),
                        data_store=data_store,
                    )
                )

        if entity_id is not None and owning_service_id is not None:
            owner_key = (owning_service_id, (data_owner or "").lower())
            if entity_id in seen_entities:
                prev_service, prev_owner = seen_entities[entity_id]
                if prev_service != owning_service_id or prev_owner != owner_key[1]:
                    conflict_svcs = tuple(sorted({prev_service, owning_service_id}))
                    violations.append(
                        ValidationViolation(
                            code="CONFLICTING_ENTITY_OWNERSHIP",
                            field=f"{prefix}.owning_service_id",
                            message=(
                                f"Business entity '{entity_id}' has conflicting ownership claims "
                                f"between services {list(conflict_svcs)}."
                            ),
                            entity_id=entity_id,
                        )
                    )
                    conflicts.append(
                        DataOwnershipConflict(
                            conflict_type="CONFLICTING_ENTITY_OWNERSHIP",
                            entity_id=entity_id,
                            reason=(
                                f"Multiple services claim ownership of business entity "
                                f"'{entity_id}': {', '.join(conflict_svcs)}."
                            ),
                            conflicting_services=conflict_svcs,
                            data_store=data_store,
                        )
                    )
                else:
                    violations.append(
                        ValidationViolation(
                            code="DUPLICATE_ENTITY_ID",
                            field=f"{prefix}.entity_id",
                            message=f"Duplicate business entity '{entity_id}' in request.",
                            entity_id=entity_id,
                        )
                    )
                    conflicts.append(
                        DataOwnershipConflict(
                            conflict_type="DUPLICATE_ENTITY_ID",
                            entity_id=entity_id,
                            reason=f"Business entity '{entity_id}' is declared multiple times.",
                            conflicting_services=(owning_service_id,),
                            data_store=data_store,
                        )
                    )
            else:
                seen_entities[entity_id] = owner_key

        if data_store is not None and owning_service_id is not None:
            if data_store in store_owners:
                existing_svc, existing_entity = store_owners[data_store]
                if existing_svc != owning_service_id:
                    conflict_svcs = tuple(sorted({existing_svc, owning_service_id}))
                    violations.append(
                        ValidationViolation(
                            code="CONFLICTING_DATA_STORE_OWNERSHIP",
                            field=f"{prefix}.data_store",
                            message=(
                                f"Data store '{data_store}' is shared across services "
                                f"{list(conflict_svcs)} (violates single-owner schema rule)."
                            ),
                            entity_id=entity_label,
                        )
                    )
                    conflicts.append(
                        DataOwnershipConflict(
                            conflict_type="CONFLICTING_DATA_STORE_OWNERSHIP",
                            entity_id=entity_label,
                            reason=(
                                f"Data store '{data_store}' already owned by '{existing_svc}' "
                                f"(entity '{existing_entity}') cannot be shared with "
                                f"'{owning_service_id}'."
                            ),
                            conflicting_services=conflict_svcs,
                            data_store=data_store,
                        )
                    )
            else:
                store_owners[data_store] = (owning_service_id, entity_label)

        if (
            entity_id is not None
            and entity_name is not None
            and aggregate_root is not None
            and bounded_context is not None
            and owning_service_id is not None
            and data_owner is not None
            and data_store is not None
            and access_policy is not None
        ):
            parsed.append(
                BusinessEntityOwnership(
                    entity_id=entity_id,
                    entity_name=entity_name,
                    aggregate_root=aggregate_root,
                    bounded_context=bounded_context,
                    owning_service_id=owning_service_id,
                    data_owner=data_owner,
                    data_store=data_store,
                    access_policy=access_policy,
                    data_classification=data_classification,
                )
            )

    return parsed


def validate_and_parse_ownership_request(
    payload: Any, config: TraceabilityConfig
) -> DataOwnershipRequest:
    """Validate a business entity & data ownership alignment payload fail-closed."""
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
    conflicts: list[DataOwnershipConflict] = []
    service_gaps: list[TraceabilityGap] = []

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

    services, _known_service_ids = _validate_services(
        payload.get("services"), config, violations, service_gaps
    )
    services_by_id = {svc.service_id: svc for svc in services}

    entities = _validate_business_entities(
        payload.get("business_entities"),
        services_by_id,
        config,
        violations,
        conflicts,
    )

    if violations or conflicts or service_gaps:
        raise DataOwnershipValidationError(
            card_id=card_hint,
            violations=tuple(violations),
            conflicts=tuple(conflicts),
        )

    return DataOwnershipRequest(
        request_id=request_id or "",
        card_id=card_id or "",
        choreography_ref=(choreo_ref or "").strip(),
        actor_role=actor_role or "",
        services=tuple(services),
        business_entities=tuple(entities),
    )
