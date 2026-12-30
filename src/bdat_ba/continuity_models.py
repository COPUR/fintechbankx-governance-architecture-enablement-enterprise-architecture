"""Immutable domain models, audit records, and errors for BDAT-BA service continuity catalog."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from bdat_ba.models import ValidationViolation

ALLOWED_CONTINUITY_TIERS = frozenset({"tier-0", "tier-1", "tier-2", "tier-3"})
ALLOWED_FAILOVER_MODES = frozenset(
    {"active-active", "active-passive", "pilot-light", "backup-restore"}
)
TIER_MAX_RTO_MINUTES: dict[str, int] = {
    "tier-0": 15,
    "tier-1": 60,
    "tier-2": 240,
    "tier-3": 1440,
}
TIER_MAX_RPO_MINUTES: dict[str, int] = {
    "tier-0": 5,
    "tier-1": 15,
    "tier-2": 60,
    "tier-3": 1440,
}


@dataclass(frozen=True)
class ContinuityGap:
    """Explicit service continuity gap reported when required continuity evidence is missing or out of policy."""

    gap_type: str
    service_id: str
    reason: str
    missing_attribute: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ServiceContinuityRequirement:
    """Canonical banking service continuity requirement entry."""

    requirement_id: str
    service_id: str
    service_name: str
    capability_id: str
    continuity_tier: str
    rto_minutes: int
    rpo_minutes: int
    failover_mode: str
    owner: str
    recovery_runbook_ref: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ContinuityCatalogRequest:
    """Validated banking service continuity requirements registration request."""

    request_id: str
    idempotency_key: str
    card_id: str
    choreography_ref: str
    actor_role: str
    requirements: tuple[ServiceContinuityRequirement, ...]


@dataclass(frozen=True)
class ContinuityAuditRecord:
    """Immutable auditable outcome record for an atomic service continuity commit."""

    audit_id: str
    sequence: int
    timestamp_utc: str
    card_id: str
    request_id: str
    idempotency_key: str
    choreography_ref: str
    actor_role: str
    status: str
    requirement_count: int
    evidence_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ContinuityOutcome:
    """Structured result returned when a continuity catalog request commits or replays idempotently."""

    status: str
    card_id: str
    request_id: str
    idempotency_key: str
    choreography_ref: str
    requirements_recorded: int
    idempotent_replay: bool
    audit_record: ContinuityAuditRecord

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "card_id": self.card_id,
            "request_id": self.request_id,
            "idempotency_key": self.idempotency_key,
            "choreography_ref": self.choreography_ref,
            "requirements_recorded": self.requirements_recorded,
            "idempotent_replay": self.idempotent_replay,
            "audit_record": self.audit_record.to_dict(),
        }


class ContinuityValidationError(ValueError):
    """Fail-closed domain error raised when continuity input validation or policy checks fail."""

    def __init__(
        self,
        card_id: str,
        violations: tuple[ValidationViolation, ...],
        gaps: tuple[ContinuityGap, ...] = (),
    ) -> None:
        self.card_id = card_id
        self.violations = violations
        self.gaps = gaps
        summary = "; ".join(f"{v.code}({v.field}): {v.message}" for v in violations)
        super().__init__(f"Continuity catalog validation rejected for {card_id}: {summary}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "REJECTED",
            "card_id": self.card_id,
            "violations": [v.to_dict() for v in self.violations],
            "gaps": [g.to_dict() for g in self.gaps],
        }


class IdempotencyConflictError(ContinuityValidationError):
    """Fail-closed conflict raised when an idempotency key is reused with a divergent payload."""

    def __init__(
        self,
        card_id: str,
        idempotency_key: str,
        existing_sha256: str,
        incoming_sha256: str,
    ) -> None:
        self.idempotency_key = idempotency_key
        self.existing_sha256 = existing_sha256
        self.incoming_sha256 = incoming_sha256
        violation = ValidationViolation(
            code="IDEMPOTENCY_CONFLICT",
            field="idempotency_key",
            message=(
                f"Idempotency key '{idempotency_key}' was already committed with a different "
                f"payload digest ({existing_sha256[:12]} != {incoming_sha256[:12]})."
            ),
            entity_id=idempotency_key,
        )
        super().__init__(card_id=card_id, violations=(violation,))
