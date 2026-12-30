"""Immutable domain models, idempotency ledger records, and errors for BDAT-BA data ownership."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from bdat_ba.models import TraceabilityGap, ValidationViolation

ALLOWED_ACCESS_MODES = frozenset({"api", "events", "api_and_events"})
ALLOWED_DATA_CLASSIFICATIONS = frozenset({"public", "internal", "confidential", "restricted"})


@dataclass(frozen=True)
class BusinessEntityOwnership:
    """Single-owner banking business entity mapped to its bounded context, service, and schema."""

    entity_id: str
    name: str
    bounded_context: str
    owning_service_id: str
    data_owner: str
    schema_name: str
    access_mode: str
    classification: str = "confidential"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DataOwnershipRequest:
    """Validated business entity and data ownership alignment request with idempotency key."""

    request_id: str
    idempotency_key: str
    card_id: str
    choreography_ref: str
    actor_role: str
    entities: tuple[BusinessEntityOwnership, ...]


@dataclass(frozen=True)
class DataOwnershipAuditRecord:
    """Immutable auditable outcome record for an atomic data ownership commit."""

    audit_id: str
    sequence: int
    timestamp_utc: str
    card_id: str
    request_id: str
    idempotency_key: str
    choreography_ref: str
    actor_role: str
    status: str
    entity_count: int
    payload_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class IdempotencyEntry:
    """Persisted idempotency ledger entry binding a key to its canonical payload digest and audit."""

    idempotency_key: str
    payload_sha256: str
    entities_recorded: int
    audit_record: DataOwnershipAuditRecord

    def to_dict(self) -> dict[str, Any]:
        return {
            "idempotency_key": self.idempotency_key,
            "payload_sha256": self.payload_sha256,
            "entities_recorded": self.entities_recorded,
            "audit_record": self.audit_record.to_dict(),
        }


@dataclass(frozen=True)
class DataOwnershipOutcome:
    """Structured result for an initial commit (RECORDED) or exact idempotent replay (REPLAYED)."""

    status: str
    card_id: str
    request_id: str
    idempotency_key: str
    choreography_ref: str
    entities_recorded: int
    payload_sha256: str
    idempotent_replay: bool
    audit_record: DataOwnershipAuditRecord

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "card_id": self.card_id,
            "request_id": self.request_id,
            "idempotency_key": self.idempotency_key,
            "choreography_ref": self.choreography_ref,
            "entities_recorded": self.entities_recorded,
            "payload_sha256": self.payload_sha256,
            "idempotent_replay": self.idempotent_replay,
            "audit_record": self.audit_record.to_dict(),
        }


class DataOwnershipValidationError(ValueError):
    """Fail-closed domain error raised when data ownership or idempotency checks fail."""

    def __init__(
        self,
        card_id: str,
        violations: tuple[ValidationViolation, ...],
        gaps: tuple[TraceabilityGap, ...] = (),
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
