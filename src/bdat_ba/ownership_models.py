"""Immutable domain value objects, hash-chained audit entries, and errors for data ownership."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

ALLOWED_ACCESS_POLICIES = frozenset({"api-and-events", "api-only", "events-only"})
FORBIDDEN_ACCESS_POLICIES = frozenset({"direct-db", "shared-db", "direct-table"})
ALLOWED_DATA_CLASSIFICATIONS = frozenset(
    {"public", "internal", "confidential", "restricted", "pci-dss", "pii"}
)
GENESIS_AUDIT_HASH = "0" * 64


@dataclass(frozen=True)
class DataOwnershipViolation:
    """Explicit structured input validation, policy, or audit-chain violation."""

    code: str
    field: str
    message: str
    entity_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DataOwnershipGap:
    """Explicit business entity data ownership gap reported when invariants fail."""

    gap_type: str
    entity_id: str
    reason: str
    missing_attribute: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class BusinessEntityOwnership:
    """Canonical single-owner mapping for a banking business entity and its data store schema."""

    entity_id: str
    name: str
    bounded_context: str
    owning_service_id: str
    owner_role: str
    data_store_schema: str
    access_policy: str
    data_classification: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class OwnershipChangeRecord:
    """Immutable diff record capturing how a business entity's ownership changed."""

    entity_id: str
    change_type: str
    previous_owner_service_id: str | None
    new_owner_service_id: str
    previous_schema: str | None
    new_schema: str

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
class DataOwnershipAuditEntry:
    """Tamper-evident hash-chained audit trail entry for an atomic ownership alignment."""

    audit_id: str
    sequence: int
    timestamp_utc: str
    card_id: str
    request_id: str
    choreography_ref: str
    actor_role: str
    action: str
    entity_ids: tuple[str, ...]
    ownership_changes: tuple[OwnershipChangeRecord, ...]
    previous_hash: str
    evidence_sha256: str
    entry_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "audit_id": self.audit_id,
            "sequence": self.sequence,
            "timestamp_utc": self.timestamp_utc,
            "card_id": self.card_id,
            "request_id": self.request_id,
            "choreography_ref": self.choreography_ref,
            "actor_role": self.actor_role,
            "action": self.action,
            "entity_ids": list(self.entity_ids),
            "ownership_changes": [change.to_dict() for change in self.ownership_changes],
            "previous_hash": self.previous_hash,
            "evidence_sha256": self.evidence_sha256,
            "entry_sha256": self.entry_sha256,
        }


@dataclass(frozen=True)
class DataOwnershipOutcome:
    """Structured outcome returned when a valid ownership alignment commits atomically."""

    status: str
    card_id: str
    request_id: str
    choreography_ref: str
    entities_aligned: int
    audit_entry: DataOwnershipAuditEntry

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "card_id": self.card_id,
            "request_id": self.request_id,
            "choreography_ref": self.choreography_ref,
            "entities_aligned": self.entities_aligned,
            "audit_entry": self.audit_entry.to_dict(),
        }


@dataclass(frozen=True)
class AuditTrailVerificationReport:
    """Structured result from cryptographic verification of the ownership audit trail."""

    valid: bool
    entries_verified: int
    head_hash: str
    violations: tuple[DataOwnershipViolation, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "entries_verified": self.entries_verified,
            "head_hash": self.head_hash,
            "violations": [v.to_dict() for v in self.violations],
        }


class DataOwnershipValidationError(ValueError):
    """Fail-closed domain error raised when data ownership alignment validation fails."""

    def __init__(
        self,
        card_id: str,
        violations: tuple[DataOwnershipViolation, ...],
        gaps: tuple[DataOwnershipGap, ...] = (),
    ) -> None:
        self.card_id = card_id
        self.violations = violations
        self.gaps = gaps
        summary = "; ".join(f"{v.code}({v.field}): {v.message}" for v in violations)
        super().__init__(f"Data ownership validation rejected for {card_id}: {summary}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "REJECTED",
            "card_id": self.card_id,
            "violations": [v.to_dict() for v in self.violations],
            "gaps": [g.to_dict() for g in self.gaps],
        }
