"""Immutable domain value objects, audit records, and errors for BDAT-BA data ownership alignment."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from bdat_ba.models import ServiceCatalogEntry, ValidationViolation

ALLOWED_ACCESS_POLICIES = frozenset({"api-only", "events-only", "api-and-events"})
ALLOWED_DATA_CLASSIFICATIONS = frozenset(
    {"public", "internal", "confidential", "restricted", "pci-dss"}
)


@dataclass(frozen=True)
class BusinessEntityOwnership:
    """Banking business entity mapped to its single owning service, schema, and access policy."""

    entity_id: str
    entity_name: str
    aggregate_root: str
    bounded_context: str
    owning_service_id: str
    data_owner: str
    data_store: str
    access_policy: str
    data_classification: str = "confidential"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DataOwnershipConflict:
    """Explicit missing or conflicting data ownership finding naming the affected business entity."""

    conflict_type: str
    entity_id: str
    reason: str
    conflicting_services: tuple[str, ...] = ()
    data_store: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["conflicting_services"] = list(self.conflicting_services)
        return data


@dataclass(frozen=True)
class DataOwnershipRequest:
    """Validated business entity and data ownership alignment registration request."""

    request_id: str
    card_id: str
    choreography_ref: str
    actor_role: str
    services: tuple[ServiceCatalogEntry, ...]
    business_entities: tuple[BusinessEntityOwnership, ...]


@dataclass(frozen=True)
class DataOwnershipAuditRecord:
    """Immutable auditable outcome record for an atomic data ownership commit."""

    audit_id: str
    sequence: int
    timestamp_utc: str
    card_id: str
    request_id: str
    choreography_ref: str
    actor_role: str
    status: str
    entity_count: int
    service_count: int
    evidence_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DataOwnershipOutcome:
    """Structured result returned when a valid data ownership request commits atomically."""

    status: str
    card_id: str
    request_id: str
    choreography_ref: str
    entities_recorded: int
    services_recorded: int
    audit_record: DataOwnershipAuditRecord

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "card_id": self.card_id,
            "request_id": self.request_id,
            "choreography_ref": self.choreography_ref,
            "entities_recorded": self.entities_recorded,
            "services_recorded": self.services_recorded,
            "audit_record": self.audit_record.to_dict(),
        }


class DataOwnershipValidationError(ValueError):
    """Fail-closed domain error raised when business entity or data ownership checks fail."""

    def __init__(
        self,
        card_id: str,
        violations: tuple[ValidationViolation, ...],
        conflicts: tuple[DataOwnershipConflict, ...] = (),
    ) -> None:
        self.card_id = card_id
        self.violations = violations
        self.conflicts = conflicts
        affected = {c.entity_id for c in conflicts if c.entity_id}
        affected.update(v.entity_id for v in violations if v.entity_id)
        self.affected_entities: tuple[str, ...] = tuple(sorted(affected))
        summary = "; ".join(f"{v.code}({v.field}): {v.message}" for v in violations)
        super().__init__(f"Data ownership validation rejected for {card_id}: {summary}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "REJECTED",
            "card_id": self.card_id,
            "affected_entities": list(self.affected_entities),
            "violations": [v.to_dict() for v in self.violations],
            "conflicts": [c.to_dict() for c in self.conflicts],
        }
