"""Application service for BDAT-BA capability-to-service traceability validation & audit trail."""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from typing import Any, Callable, TextIO

from bdat_ba.audit import (
    AuditTrailVerificationError,
    AuditVerificationResult,
    build_audit_record,
    compute_state_digest,
    query_audit_records,
    verify_audit_chain,
)
from bdat_ba.config import TraceabilityConfig
from bdat_ba.models import (
    AuditRecord,
    TraceabilityOutcome,
    TraceabilityRequest,
    TraceabilityValidationError,
    ValidationViolation,
)
from bdat_ba.store import AtomicTraceabilityStore, TraceabilityStore
from bdat_ba.validation import validate_and_parse_request


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _compute_evidence_digest(request: TraceabilityRequest) -> str:
    canonical = {
        "card_id": request.card_id,
        "request_id": request.request_id,
        "choreography_ref": request.choreography_ref,
        "actor_role": request.actor_role,
        "services": [
            svc.to_dict() for svc in sorted(request.services, key=lambda s: s.service_id)
        ],
        "capabilities": [
            cap.to_dict() for cap in sorted(request.capabilities, key=lambda c: c.capability_id)
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class CapabilityTraceabilityService:
    """Orchestrates FP1 (read & record evidence), FP2 (report missing evidence), and audit trail."""

    def __init__(
        self,
        config: TraceabilityConfig,
        store: TraceabilityStore | None = None,
        clock: Callable[[], datetime] | None = None,
        log_stream: TextIO | None = None,
    ) -> None:
        self.config = config
        self.store: TraceabilityStore = store if store is not None else AtomicTraceabilityStore()
        self._clock = clock if clock is not None else _utc_now
        self._log_stream = log_stream if log_stream is not None else sys.stderr

    def _emit_event(self, event: dict[str, Any]) -> None:
        if self.config.log_format == "json":
            self._log_stream.write(json.dumps(event, sort_keys=True) + "\n")
        else:
            parts = " ".join(f"{k}={v}" for k, v in sorted(event.items()))
            self._log_stream.write(parts + "\n")
        self._log_stream.flush()

    def validate_request(self, payload: Any) -> TraceabilityRequest:
        """FP2: Validate payload fail-closed without mutating store state."""
        try:
            return validate_and_parse_request(payload, self.config)
        except TraceabilityValidationError as exc:
            self._emit_event(
                {
                    "event": "bdat_ba.traceability.rejected",
                    "card_id": exc.card_id,
                    "violation_count": len(exc.violations),
                    "gap_count": len(exc.gaps),
                }
            )
            raise

    def _determine_transition_type(self, request: TraceabilityRequest) -> str:
        for cap in request.capabilities:
            if self.store.get_capability(cap.capability_id) is not None:
                return "UPDATED"
        for svc in request.services:
            if self.store.get_service(svc.service_id) is not None:
                return "UPDATED"
        return "CREATED"

    def _compute_prospective_state_digest(self, request: TraceabilityRequest) -> str:
        snap = self.store.snapshot()
        prospective_caps = dict(snap.capabilities)
        for cap in request.capabilities:
            prospective_caps[cap.capability_id] = cap
        prospective_svcs = dict(snap.services)
        for svc in request.services:
            prospective_svcs[svc.service_id] = svc
        return compute_state_digest(prospective_caps, prospective_svcs)

    def process_request(
        self, payload: Any, *, idempotent: bool = False
    ) -> TraceabilityOutcome:
        """FP1: Validate input, commit capability-to-service mappings atomically, record hash-chained audit."""
        request = self.validate_request(payload)
        digest = _compute_evidence_digest(request)

        if idempotent:
            existing = self.store.get_audit_by_request_id(request.request_id)
            if existing is not None:
                if existing.evidence_sha256 == digest:
                    self._emit_event(
                        {
                            "event": "bdat_ba.traceability.idempotent_replay",
                            "audit_id": existing.audit_id,
                            "card_id": existing.card_id,
                            "request_id": existing.request_id,
                            "evidence_sha256": existing.evidence_sha256,
                        }
                    )
                    return TraceabilityOutcome(
                        status="IDEMPOTENT_REPLAY",
                        card_id=existing.card_id,
                        request_id=existing.request_id,
                        choreography_ref=existing.choreography_ref,
                        capabilities_recorded=existing.capability_count,
                        services_recorded=existing.service_count,
                        audit_record=existing,
                        idempotent_replay=True,
                    )
                self._emit_event(
                    {
                        "event": "bdat_ba.traceability.idempotency_conflict",
                        "card_id": request.card_id,
                        "request_id": request.request_id,
                    }
                )
                raise TraceabilityValidationError(
                    card_id=request.card_id,
                    violations=(
                        ValidationViolation(
                            code="IDEMPOTENCY_CONFLICT",
                            field="request_id",
                            message=(
                                f"Request '{request.request_id}' was already recorded with a "
                                f"different payload digest."
                            ),
                            entity_id=request.request_id,
                        ),
                    ),
                )

        if len(self.store.audit_records()) >= self.config.audit_max_entries:
            raise TraceabilityValidationError(
                card_id=request.card_id,
                violations=(
                    ValidationViolation(
                        code="AUDIT_CAPACITY_EXCEEDED",
                        field="audit_log",
                        message=(
                            f"Audit trail reached configured limit of "
                            f"{self.config.audit_max_entries} entries."
                        ),
                        entity_id=request.request_id,
                    ),
                ),
            )

        sequence = self.store.next_sequence()
        timestamp_utc = self._clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        transition_type = self._determine_transition_type(request)
        before_state = self.store.state_digest()
        after_state = self._compute_prospective_state_digest(request)
        previous_hash = self.store.head_hash()

        audit_record = build_audit_record(
            request=request,
            sequence=sequence,
            timestamp_utc=timestamp_utc,
            evidence_sha256=digest,
            transition_type=transition_type,
            previous_hash=previous_hash,
            before_state_sha256=before_state,
            after_state_sha256=after_state,
        )
        self.store.commit_atomic(request, audit_record)
        self._emit_event(
            {
                "event": "bdat_ba.traceability.recorded",
                "audit_id": audit_record.audit_id,
                "card_id": request.card_id,
                "request_id": request.request_id,
                "transition_type": audit_record.transition_type,
                "sequence": audit_record.sequence,
                "entry_hash": audit_record.entry_hash,
                "previous_hash": audit_record.previous_hash,
                "capabilities": len(request.capabilities),
                "services": len(request.services),
            }
        )
        return TraceabilityOutcome(
            status="RECORDED",
            card_id=request.card_id,
            request_id=request.request_id,
            choreography_ref=request.choreography_ref,
            capabilities_recorded=len(request.capabilities),
            services_recorded=len(request.services),
            audit_record=audit_record,
            idempotent_replay=False,
        )

    def process_idempotent_request(self, payload: Any) -> TraceabilityOutcome:
        """Process a traceability request with deterministic idempotent replay semantics."""
        return self.process_request(payload, idempotent=True)

    def query_audit_trail(
        self,
        *,
        card_id: str | None = None,
        request_id: str | None = None,
        capability_id: str | None = None,
        service_id: str | None = None,
        actor_role: str | None = None,
        transition_type: str | None = None,
    ) -> tuple[AuditRecord, ...]:
        """Return ordered audit trail entries matching optional domain filters."""
        return query_audit_records(
            self.store.audit_records(),
            card_id=card_id,
            request_id=request_id,
            capability_id=capability_id,
            service_id=service_id,
            actor_role=actor_role,
            transition_type=transition_type,
        )

    def verify_audit_trail(self, *, raise_on_error: bool = False) -> AuditVerificationResult:
        """Verify cryptographic hash-chain integrity across all recorded audit entries."""
        result = verify_audit_chain(self.store.audit_records())
        self._emit_event(
            {
                "event": "bdat_ba.audit.verified" if result.valid else "bdat_ba.audit.tampered",
                "valid": result.valid,
                "entry_count": result.entry_count,
                "violation_count": len(result.violations),
            }
        )
        if raise_on_error and not result.valid:
            raise AuditTrailVerificationError(result.violations)
        return result

    def report_gaps(self, payload: Any) -> dict[str, Any]:
        """Non-mutating diagnostic report listing all violations and traceability gaps."""
        try:
            parsed = self.validate_request(payload)
        except TraceabilityValidationError as exc:
            return {
                "valid": False,
                "card_id": exc.card_id,
                "violations": [v.to_dict() for v in exc.violations],
                "gaps": [g.to_dict() for g in exc.gaps],
            }
        return {
            "valid": True,
            "card_id": parsed.card_id,
            "request_id": parsed.request_id,
            "choreography_ref": parsed.choreography_ref,
            "violations": [],
            "gaps": [],
        }
