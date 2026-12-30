"""Immutable domain value objects, audit records, and errors for BDAT-BA traceability."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

ALLOWED_BDAT_LAYERS = frozenset(
    {"business", "data", "application", "technology", "enabling", "governance"}
)
ALLOWED_CRITICALITY = frozenset({"tier-0", "tier-1", "tier-2", "tier-3"})


@dataclass(frozen=True)
class ValidationViolation:
    """Explicit structured input validation or policy violation."""

    code: str
    field: str
    message: str
    entity_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TraceabilityGap:
    """Explicit architecture traceability gap reported when evidence is missing."""

    gap_type: str
    capability_id: str
    reason: str
    missing_attribute: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ServiceCatalogEntry:
    """Canonical service catalog entry supporting one or more banking capabilities."""

    service_id: str
    name: str
    repo_slug: str
    owner: str
    bounded_context: str
    data_owner: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class BankingCapability:
    """Banking capability mapped to its BDAT layer, accountable owner, and supporting services."""

    capability_id: str
    name: str
    bdat_layer: str
    owner: str
    supporting_service_ids: tuple[str, ...]
    criticality: str = "tier-1"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["supporting_service_ids"] = list(self.supporting_service_ids)
        return data


@dataclass(frozen=True)
class TraceabilityRequest:
    """Validated capability-to-service traceability registration request."""

    request_id: str
    card_id: str
    choreography_ref: str
    actor_role: str
    capabilities: tuple[BankingCapability, ...]
    services: tuple[ServiceCatalogEntry, ...]


@dataclass(frozen=True)
class AuditRecord:
    """Immutable hash-chained auditable outcome record for an atomic traceability commit."""

    audit_id: str
    sequence: int
    timestamp_utc: str
    card_id: str
    request_id: str
    choreography_ref: str
    actor_role: str
    status: str
    capability_count: int
    service_count: int
    evidence_sha256: str
    transition_type: str = "CREATED"
    previous_hash: str = "0" * 64
    entry_hash: str = ""
    before_state_sha256: str = ""
    after_state_sha256: str = ""
    capability_ids: tuple[str, ...] = ()
    service_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["capability_ids"] = list(self.capability_ids)
        data["service_ids"] = list(self.service_ids)
        return data


@dataclass(frozen=True)
class TraceabilityOutcome:
    """Structured result returned when a valid traceability request commits atomically."""

    status: str
    card_id: str
    request_id: str
    choreography_ref: str
    capabilities_recorded: int
    services_recorded: int
    audit_record: AuditRecord
    idempotent_replay: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "card_id": self.card_id,
            "request_id": self.request_id,
            "choreography_ref": self.choreography_ref,
            "capabilities_recorded": self.capabilities_recorded,
            "services_recorded": self.services_recorded,
            "idempotent_replay": self.idempotent_replay,
            "audit_record": self.audit_record.to_dict(),
        }


class TraceabilityValidationError(ValueError):
    """Fail-closed domain error raised when input validation or traceability checks fail."""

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
        super().__init__(f"Traceability validation rejected for {card_id}: {summary}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "REJECTED",
            "card_id": self.card_id,
            "violations": [v.to_dict() for v in self.violations],
            "gaps": [g.to_dict() for g in self.gaps],
        }
