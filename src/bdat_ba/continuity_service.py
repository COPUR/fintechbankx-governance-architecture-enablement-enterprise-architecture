"""Application service for BDAT-BA banking service continuity catalog and audit trail."""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from typing import Any, Callable, TextIO

from bdat_ba.config import TraceabilityConfig
from bdat_ba.continuity_models import (
    GENESIS_AUDIT_HASH,
    AuditVerificationResult,
    ContinuityAuditEntry,
    ContinuityCatalogError,
    ContinuityOutcome,
    ContinuityRequest,
)
from bdat_ba.continuity_store import AtomicContinuityStore, ContinuityStore
from bdat_ba.continuity_validation import validate_and_parse_continuity_request
from bdat_ba.models import ValidationViolation


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _compute_continuity_evidence_digest(request: ContinuityRequest) -> str:
    canonical = {
        "card_id": request.card_id,
        "request_id": request.request_id,
        "choreography_ref": request.choreography_ref,
        "actor_role": request.actor_role,
        "action": request.action,
        "requirements": [
            req.to_dict()
            for req in sorted(request.requirements, key=lambda r: r.requirement_id)
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compute_audit_entry_hash(
    *,
    audit_id: str,
    sequence: int,
    timestamp_utc: str,
    card_id: str,
    request_id: str,
    choreography_ref: str,
    actor_role: str,
    action: str,
    status: str,
    requirement_ids: tuple[str, ...],
    requirement_count: int,
    evidence_sha256: str,
    previous_hash: str,
) -> str:
    """Compute canonical SHA-256 chain hash for a ContinuityAuditEntry."""
    canonical = {
        "audit_id": audit_id,
        "sequence": sequence,
        "timestamp_utc": timestamp_utc,
        "card_id": card_id,
        "request_id": request_id,
        "choreography_ref": choreography_ref,
        "actor_role": actor_role,
        "action": action,
        "status": status,
        "requirement_ids": list(requirement_ids),
        "requirement_count": requirement_count,
        "evidence_sha256": evidence_sha256,
        "previous_hash": previous_hash,
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ServiceContinuityCatalogService:
    """Orchestrates atomic continuity catalog mutations and tamper-evident audit trail operations."""

    def __init__(
        self,
        config: TraceabilityConfig,
        store: ContinuityStore | None = None,
        clock: Callable[[], datetime] | None = None,
        log_stream: TextIO | None = None,
    ) -> None:
        self.config = config
        self.store: ContinuityStore = store if store is not None else AtomicContinuityStore()
        self._clock = clock if clock is not None else _utc_now
        self._log_stream = log_stream if log_stream is not None else sys.stderr

    def _emit_event(self, event: dict[str, Any]) -> None:
        if self.config.log_format == "json":
            self._log_stream.write(json.dumps(event, sort_keys=True) + "\n")
        else:
            parts = " ".join(f"{k}={v}" for k, v in sorted(event.items()))
            self._log_stream.write(parts + "\n")
        self._log_stream.flush()

    def validate_request(self, payload: Any) -> ContinuityRequest:
        """Validate continuity catalog payload fail-closed without mutating store state."""
        try:
            return validate_and_parse_continuity_request(payload, self.config)
        except ContinuityCatalogError as exc:
            self._emit_event(
                {
                    "event": "bdat_ba.continuity.rejected",
                    "card_id": exc.card_id,
                    "violation_count": len(exc.violations),
                }
            )
            raise

    def process_request(self, payload: Any) -> ContinuityOutcome:
        """Validate, commit continuity requirements atomically, and append hash-chained audit entry."""
        request = self.validate_request(payload)
        sequence = self.store.next_sequence()
        timestamp_utc = self._clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        digest = _compute_continuity_evidence_digest(request)
        previous_hash = self.store.head_hash()
        audit_id = f"AUD-CONT-{request.card_id}-{sequence:06d}-{digest[:8]}"
        req_ids = tuple(sorted(req.requirement_id for req in request.requirements))
        entry_hash = compute_audit_entry_hash(
            audit_id=audit_id,
            sequence=sequence,
            timestamp_utc=timestamp_utc,
            card_id=request.card_id,
            request_id=request.request_id,
            choreography_ref=request.choreography_ref,
            actor_role=request.actor_role,
            action=request.action,
            status="RECORDED",
            requirement_ids=req_ids,
            requirement_count=len(request.requirements),
            evidence_sha256=digest,
            previous_hash=previous_hash,
        )
        audit_entry = ContinuityAuditEntry(
            audit_id=audit_id,
            sequence=sequence,
            timestamp_utc=timestamp_utc,
            card_id=request.card_id,
            request_id=request.request_id,
            choreography_ref=request.choreography_ref,
            actor_role=request.actor_role,
            action=request.action,
            status="RECORDED",
            requirement_ids=req_ids,
            requirement_count=len(request.requirements),
            evidence_sha256=digest,
            previous_hash=previous_hash,
            entry_hash=entry_hash,
        )
        self.store.commit_atomic(request, audit_entry)
        self._emit_event(
            {
                "event": "bdat_ba.continuity.recorded",
                "audit_id": audit_id,
                "card_id": request.card_id,
                "request_id": request.request_id,
                "action": request.action,
                "requirements": len(request.requirements),
                "entry_hash": entry_hash[:16],
            }
        )
        return ContinuityOutcome(
            status="RECORDED",
            card_id=request.card_id,
            request_id=request.request_id,
            choreography_ref=request.choreography_ref,
            action=request.action,
            requirements_recorded=len(request.requirements),
            audit_entry=audit_entry,
        )

    def validate_report(self, payload: Any) -> dict[str, Any]:
        """Non-mutating diagnostic report listing all validation violations."""
        try:
            parsed = self.validate_request(payload)
        except ContinuityCatalogError as exc:
            return {
                "valid": False,
                "card_id": exc.card_id,
                "violations": [v.to_dict() for v in exc.violations],
            }
        return {
            "valid": True,
            "card_id": parsed.card_id,
            "request_id": parsed.request_id,
            "action": parsed.action,
            "choreography_ref": parsed.choreography_ref,
            "violations": [],
        }

    def verify_audit_trail(self) -> AuditVerificationResult:
        """Verify monotonic sequences, previous-hash links, and entry hashes across the entire trail."""
        entries = self.store.audit_entries()
        violations: list[ValidationViolation] = []
        expected_prev = GENESIS_AUDIT_HASH

        for idx, entry in enumerate(entries):
            expected_seq = idx + 1
            field_prefix = f"audit_log[{idx}]"
            if entry.sequence != expected_seq:
                violations.append(
                    ValidationViolation(
                        code="AUDIT_SEQUENCE_GAP",
                        field=f"{field_prefix}.sequence",
                        message=f"Expected sequence {expected_seq}, got {entry.sequence}.",
                        entity_id=entry.audit_id,
                    )
                )
            if entry.previous_hash != expected_prev:
                violations.append(
                    ValidationViolation(
                        code="AUDIT_CHAIN_BROKEN",
                        field=f"{field_prefix}.previous_hash",
                        message=(
                            f"Expected previous_hash {expected_prev[:12]}..., "
                            f"got {entry.previous_hash[:12]}...."
                        ),
                        entity_id=entry.audit_id,
                    )
                )
            recomputed = compute_audit_entry_hash(
                audit_id=entry.audit_id,
                sequence=entry.sequence,
                timestamp_utc=entry.timestamp_utc,
                card_id=entry.card_id,
                request_id=entry.request_id,
                choreography_ref=entry.choreography_ref,
                actor_role=entry.actor_role,
                action=entry.action,
                status=entry.status,
                requirement_ids=entry.requirement_ids,
                requirement_count=entry.requirement_count,
                evidence_sha256=entry.evidence_sha256,
                previous_hash=entry.previous_hash,
            )
            if entry.entry_hash != recomputed:
                violations.append(
                    ValidationViolation(
                        code="AUDIT_HASH_MISMATCH",
                        field=f"{field_prefix}.entry_hash",
                        message="Recomputed SHA-256 entry hash does not match stored entry_hash.",
                        entity_id=entry.audit_id,
                    )
                )
            expected_prev = entry.entry_hash

        head_hash = entries[-1].entry_hash if entries else GENESIS_AUDIT_HASH
        return AuditVerificationResult(
            valid=len(violations) == 0,
            entry_count=len(entries),
            head_hash=head_hash,
            violations=tuple(violations),
        )

    def query_audit_trail(
        self,
        *,
        card_id: str | None = None,
        requirement_id: str | None = None,
        actor_role: str | None = None,
        action: str | None = None,
    ) -> tuple[ContinuityAuditEntry, ...]:
        """Return immutable filtered audit trail entries in monotonic sequence order."""
        results: list[ContinuityAuditEntry] = []
        action_upper = action.upper() if action is not None else None
        for entry in self.store.audit_entries():
            if card_id is not None and entry.card_id != card_id:
                continue
            if requirement_id is not None and requirement_id not in entry.requirement_ids:
                continue
            if actor_role is not None and entry.actor_role != actor_role:
                continue
            if action_upper is not None and entry.action != action_upper:
                continue
            results.append(entry)
        return tuple(results)

    def export_audit_trail(self) -> dict[str, Any]:
        """Export full continuity audit trail alongside cryptographic integrity verification."""
        verification = self.verify_audit_trail()
        return {
            "verification": verification.to_dict(),
            "entries": [entry.to_dict() for entry in self.store.audit_entries()],
        }
