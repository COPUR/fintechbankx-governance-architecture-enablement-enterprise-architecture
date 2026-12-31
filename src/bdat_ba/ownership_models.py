"""Immutable domain value objects, audit records, and conflict errors for BDAT-BA data ownership."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from bdat_ba.models import TraceabilityGap, TraceabilityValidationError, ValidationViolation

ALLOWED_ACCESS_POLICIES = frozenset({"api", "events", "api_and_events"})
FORBIDDEN_ACCESS_POLICIES = frozenset({"direct_db", "shared_table", "db_link"})
ALLOWED_DATA_CLASSIFICATIONS = frozenset(
    {"public", "internal", "confidential", "restricted_pii", "regulated_financial"}
)


@dataclass(frozen=True)
class BusinessEntityOwnership:
    """Single-owner mapping of a banking business entity to its service, data store, and schema."""

    entity_id: str
    entity_name: str
    bounded_context: str
    owner_service_id: str
    owner_role: str
    data_store: str
    schema_name: str
    access_policy: str
    data_classification: str = "regulated_financial"
    version: int = 0
    expected_version: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DataOwnershipRequest:
    """Validated business entity and data ownership alignment request."""

    request_id: str
    card_id: str
    choreography_ref: str
    actor_role: str
    entities: tuple[BusinessEntityOwnership, ...]


@dataclass(frozen=True)
class OwnershipAuditRecord:
    """Immutable auditable outcome record for an atomic concurrent ownership alignment commit."""

    audit_id: str
    sequence: int
    timestamp_utc: str
    card_id: str
    request_id: str
    choreography_ref: str
    actor_role: str
    status: str
    entity_count: int
    entity_versions: tuple[tuple[str, int], ...]
    evidence_sha256: str

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["entity_versions"] = dict(self.entity_versions)
        return data


@dataclass(frozen=True)
class OwnershipOutcome:
    """Structured result returned when a data ownership alignment commits atomically."""

    status: str
    card_id: str
    request_id: str
    choreography_ref: str
    entities_aligned: int
    entity_versions: dict[str, int]
    audit_record: OwnershipAuditRecord

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "card_id": self.card_id,
            "request_id": self.request_id,
            "choreography_ref": self.choreography_ref,
            "entities_aligned": self.entities_aligned,
            "entity_versions": dict(self.entity_versions),
            "audit_record": self.audit_record.to_dict(),
        }


class OwnershipConflictError(TraceabilityValidationError):
    """Fail-closed concurrency or single-owner conflict error guaranteeing zero state corruption."""

    def __init__(
        self,
        card_id: str,
        conflict_code: str,
        violations: tuple[ValidationViolation, ...],
        gaps: tuple[TraceabilityGap, ...] = (),
    ) -> None:
        self.conflict_code = conflict_code
        super().__init__(card_id=card_id, violations=violations, gaps=gaps)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "CONFLICT",
            "conflict_code": self.conflict_code,
            "card_id": self.card_id,
            "violations": [v.to_dict() for v in self.violations],
            "gaps": [g.to_dict() for g in self.gaps],
        }
