"""Immutable domain value objects, audit trail entries, and errors for BDAT-BA service continuity."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from bdat_ba.models import ValidationViolation

ALLOWED_CONTINUITY_ACTIONS = frozenset({"REGISTER", "UPDATE", "RETIRE"})
ALLOWED_RECOVERY_STRATEGIES = frozenset(
    {
        "active-active",
        "active-passive",
        "warm-standby",
        "cold-standby",
        "backup-restore",
    }
)
GENESIS_AUDIT_HASH = "0" * 64


@dataclass(frozen=True)
class ServiceContinuityRequirement:
    """Canonical banking service continuity requirement in the BDAT-BA catalog."""

    requirement_id: str
    service_id: str
    capability_id: str
    service_name: str
    continuity_tier: str
    rto_minutes: int
    rpo_minutes: int
    recovery_strategy: str
    failover_region: str
    owner: str
    last_dr_test_utc: str = ""
    status: str = "ACTIVE"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ContinuityRequest:
    """Validated service continuity catalog mutation request."""

    request_id: str
    card_id: str
    choreography_ref: str
    actor_role: str
    action: str
    requirements: tuple[ServiceContinuityRequirement, ...]


@dataclass(frozen=True)
class ContinuityAuditEntry:
    """Immutable hash-chained audit trail record for a continuity catalog commit."""

    audit_id: str
    sequence: int
    timestamp_utc: str
    card_id: str
    request_id: str
    choreography_ref: str
    actor_role: str
    action: str
    status: str
    requirement_ids: tuple[str, ...]
    requirement_count: int
    evidence_sha256: str
    previous_hash: str
    entry_hash: str

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["requirement_ids"] = list(self.requirement_ids)
        return data


@dataclass(frozen=True)
class AuditVerificationResult:
    """Structured result of cryptographic audit trail chain verification."""

    valid: bool
    entry_count: int
    head_hash: str
    violations: tuple[ValidationViolation, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "entry_count": self.entry_count,
            "head_hash": self.head_hash,
            "violations": [v.to_dict() for v in self.violations],
        }


@dataclass(frozen=True)
class ContinuityOutcome:
    """Structured result returned when a continuity catalog request commits atomically."""

    status: str
    card_id: str
    request_id: str
    choreography_ref: str
    action: str
    requirements_recorded: int
    audit_entry: ContinuityAuditEntry

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "card_id": self.card_id,
            "request_id": self.request_id,
            "choreography_ref": self.choreography_ref,
            "action": self.action,
            "requirements_recorded": self.requirements_recorded,
            "audit_entry": self.audit_entry.to_dict(),
        }


class ContinuityCatalogError(ValueError):
    """Fail-closed domain error raised when continuity catalog validation or state checks fail."""

    def __init__(
        self,
        card_id: str,
        violations: tuple[ValidationViolation, ...],
    ) -> None:
        self.card_id = card_id
        self.violations = violations
        summary = "; ".join(f"{v.code}({v.field}): {v.message}" for v in violations)
        super().__init__(f"Continuity catalog rejected for {card_id}: {summary}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "REJECTED",
            "card_id": self.card_id,
            "violations": [v.to_dict() for v in self.violations],
        }
