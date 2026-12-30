"""Tamper-evident hash-chained audit trail primitives, verification, and querying."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from typing import Any, Mapping, Sequence

from bdat_ba.models import (
    AuditRecord,
    BankingCapability,
    ServiceCatalogEntry,
    TraceabilityRequest,
    ValidationViolation,
)

GENESIS_HASH = "0" * 64
ALLOWED_TRANSITION_TYPES = frozenset({"CREATED", "UPDATED"})


@dataclass(frozen=True)
class AuditVerificationResult:
    """Structured result of verifying cryptographic continuity of the audit trail."""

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


class AuditTrailVerificationError(ValueError):
    """Fail-closed domain error raised when audit trail hash-chain verification fails."""

    def __init__(self, violations: tuple[ValidationViolation, ...]) -> None:
        self.violations = violations
        summary = "; ".join(f"{v.code}({v.field}): {v.message}" for v in violations)
        super().__init__(f"Audit trail verification failed: {summary}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "TAMPERED",
            "valid": False,
            "violations": [v.to_dict() for v in self.violations],
        }


def compute_state_digest(
    capabilities: Mapping[str, BankingCapability],
    services: Mapping[str, ServiceCatalogEntry],
) -> str:
    """Compute a deterministic SHA-256 digest of the canonical catalog state."""
    canonical = {
        "capabilities": [cap.to_dict() for _, cap in sorted(capabilities.items())],
        "services": [svc.to_dict() for _, svc in sorted(services.items())],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compute_audit_entry_hash(record: AuditRecord) -> str:
    """Compute the deterministic SHA-256 chain hash over all immutable fields of an AuditRecord."""
    canonical = {
        "audit_id": record.audit_id,
        "sequence": record.sequence,
        "timestamp_utc": record.timestamp_utc,
        "card_id": record.card_id,
        "request_id": record.request_id,
        "choreography_ref": record.choreography_ref,
        "actor_role": record.actor_role,
        "status": record.status,
        "capability_count": record.capability_count,
        "service_count": record.service_count,
        "evidence_sha256": record.evidence_sha256,
        "transition_type": record.transition_type,
        "previous_hash": record.previous_hash,
        "before_state_sha256": record.before_state_sha256,
        "after_state_sha256": record.after_state_sha256,
        "capability_ids": list(record.capability_ids),
        "service_ids": list(record.service_ids),
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_audit_record(
    *,
    request: TraceabilityRequest,
    sequence: int,
    timestamp_utc: str,
    evidence_sha256: str,
    transition_type: str,
    previous_hash: str,
    before_state_sha256: str,
    after_state_sha256: str,
) -> AuditRecord:
    """Construct an immutable hash-chained AuditRecord for a committed transition."""
    audit_id = f"AUD-{request.card_id}-{sequence:06d}-{evidence_sha256[:8]}"
    capability_ids = tuple(sorted(cap.capability_id for cap in request.capabilities))
    service_ids = tuple(sorted(svc.service_id for svc in request.services))
    draft = AuditRecord(
        audit_id=audit_id,
        sequence=sequence,
        timestamp_utc=timestamp_utc,
        card_id=request.card_id,
        request_id=request.request_id,
        choreography_ref=request.choreography_ref,
        actor_role=request.actor_role,
        status="RECORDED",
        capability_count=len(request.capabilities),
        service_count=len(request.services),
        evidence_sha256=evidence_sha256,
        transition_type=transition_type,
        previous_hash=previous_hash,
        entry_hash="",
        before_state_sha256=before_state_sha256,
        after_state_sha256=after_state_sha256,
        capability_ids=capability_ids,
        service_ids=service_ids,
    )
    entry_hash = compute_audit_entry_hash(draft)
    return replace(draft, entry_hash=entry_hash)


def verify_audit_chain(records: Sequence[AuditRecord]) -> AuditVerificationResult:
    """Verify monotonic sequencing, hash-chain links, and per-entry digests fail-closed."""
    violations: list[ValidationViolation] = []
    expected_prev = GENESIS_HASH

    for index, record in enumerate(records):
        expected_seq = index + 1
        field_prefix = f"audit_log[{index}]"

        if record.sequence != expected_seq:
            violations.append(
                ValidationViolation(
                    code="AUDIT_SEQUENCE_INVALID",
                    field=f"{field_prefix}.sequence",
                    message=(
                        f"Expected sequence {expected_seq}, found {record.sequence}."
                    ),
                    entity_id=record.audit_id,
                )
            )

        if record.transition_type not in ALLOWED_TRANSITION_TYPES:
            violations.append(
                ValidationViolation(
                    code="AUDIT_INVALID_TRANSITION",
                    field=f"{field_prefix}.transition_type",
                    message=(
                        f"Invalid transition_type {record.transition_type!r}; "
                        f"allowed: {sorted(ALLOWED_TRANSITION_TYPES)}."
                    ),
                    entity_id=record.audit_id,
                )
            )

        if record.previous_hash != expected_prev:
            violations.append(
                ValidationViolation(
                    code="AUDIT_CHAIN_BROKEN",
                    field=f"{field_prefix}.previous_hash",
                    message=(
                        f"Broken chain link at sequence {record.sequence}: "
                        f"expected previous_hash {expected_prev}, found {record.previous_hash}."
                    ),
                    entity_id=record.audit_id,
                )
            )

        recomputed = compute_audit_entry_hash(record)
        if not record.entry_hash or record.entry_hash != recomputed:
            violations.append(
                ValidationViolation(
                    code="AUDIT_CHAIN_TAMPERED",
                    field=f"{field_prefix}.entry_hash",
                    message=(
                        f"Entry hash mismatch at sequence {record.sequence} ({record.audit_id}): "
                        f"record contents have been altered."
                    ),
                    entity_id=record.audit_id,
                )
            )

        expected_prev = record.entry_hash

    head = records[-1].entry_hash if records else GENESIS_HASH
    return AuditVerificationResult(
        valid=len(violations) == 0,
        entry_count=len(records),
        head_hash=head,
        violations=tuple(violations),
    )


def query_audit_records(
    records: Sequence[AuditRecord],
    *,
    card_id: str | None = None,
    request_id: str | None = None,
    capability_id: str | None = None,
    service_id: str | None = None,
    actor_role: str | None = None,
    transition_type: str | None = None,
) -> tuple[AuditRecord, ...]:
    """Filter audit trail records by domain dimensions while preserving sequence order."""
    matched: list[AuditRecord] = []
    for record in records:
        if card_id is not None and record.card_id != card_id:
            continue
        if request_id is not None and record.request_id != request_id:
            continue
        if capability_id is not None and capability_id not in record.capability_ids:
            continue
        if service_id is not None and service_id not in record.service_ids:
            continue
        if actor_role is not None and record.actor_role != actor_role:
            continue
        if transition_type is not None and record.transition_type != transition_type:
            continue
        matched.append(record)
    return tuple(matched)
