"""Application service for BDAT-BA banking service continuity requirements catalog idempotency."""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from typing import Any, Callable, TextIO

from bdat_ba.config import TraceabilityConfig
from bdat_ba.continuity_models import (
    ContinuityAuditRecord,
    ContinuityCatalogRequest,
    ContinuityOutcome,
    ContinuityValidationError,
    IdempotencyConflictError,
)
from bdat_ba.continuity_store import AtomicContinuityStore, ContinuityStore
from bdat_ba.continuity_validation import validate_and_parse_continuity_request


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def compute_continuity_payload_digest(request: ContinuityCatalogRequest) -> str:
    """Compute a deterministic SHA-256 digest of the canonical continuity payload."""
    canonical = {
        "card_id": request.card_id,
        "choreography_ref": request.choreography_ref,
        "actor_role": request.actor_role,
        "requirements": [
            req.to_dict()
            for req in sorted(request.requirements, key=lambda r: r.requirement_id)
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ServiceContinuityCatalogService:
    """Orchestrates fail-closed validation, atomic commits, and deterministic idempotency."""

    def __init__(
        self,
        config: TraceabilityConfig,
        store: ContinuityStore | None = None,
        clock: Callable[[], datetime] | None = None,
        log_stream: TextIO | None = None,
    ) -> None:
        self.config = config
        self.store: ContinuityStore = (
            store if store is not None else AtomicContinuityStore()
        )
        self._clock = clock if clock is not None else _utc_now
        self._log_stream = log_stream if log_stream is not None else sys.stderr

    def _emit_event(self, event: dict[str, Any]) -> None:
        if self.config.log_format == "json":
            self._log_stream.write(json.dumps(event, sort_keys=True) + "\n")
        else:
            parts = " ".join(f"{k}={v}" for k, v in sorted(event.items()))
            self._log_stream.write(parts + "\n")
        self._log_stream.flush()

    def validate_request(self, payload: Any) -> ContinuityCatalogRequest:
        """Validate continuity catalog payload fail-closed without mutating store state."""
        try:
            return validate_and_parse_continuity_request(payload, self.config)
        except ContinuityValidationError as exc:
            self._emit_event(
                {
                    "event": "bdat_ba.continuity.rejected",
                    "card_id": exc.card_id,
                    "violation_count": len(exc.violations),
                    "gap_count": len(exc.gaps),
                }
            )
            raise

    def process_request(self, payload: Any) -> ContinuityOutcome:
        """Validate input, enforce idempotency key semantics, and commit atomically."""
        request = self.validate_request(payload)
        payload_digest = compute_continuity_payload_digest(request)

        existing = self.store.get_idempotency_record(request.idempotency_key)
        if existing is not None:
            if existing.payload_sha256 == payload_digest:
                self._emit_event(
                    {
                        "event": "bdat_ba.continuity.replayed",
                        "audit_id": existing.outcome.audit_record.audit_id,
                        "card_id": request.card_id,
                        "idempotency_key": request.idempotency_key,
                        "request_id": request.request_id,
                    }
                )
                return ContinuityOutcome(
                    status="REPLAYED",
                    card_id=existing.outcome.card_id,
                    request_id=existing.outcome.request_id,
                    idempotency_key=existing.outcome.idempotency_key,
                    choreography_ref=existing.outcome.choreography_ref,
                    requirements_recorded=existing.outcome.requirements_recorded,
                    idempotent_replay=True,
                    audit_record=existing.outcome.audit_record,
                )

            self._emit_event(
                {
                    "event": "bdat_ba.continuity.idempotency_conflict",
                    "card_id": request.card_id,
                    "idempotency_key": request.idempotency_key,
                    "request_id": request.request_id,
                }
            )
            raise IdempotencyConflictError(
                card_id=request.card_id,
                idempotency_key=request.idempotency_key,
                existing_sha256=existing.payload_sha256,
                incoming_sha256=payload_digest,
            )

        sequence = self.store.next_sequence()
        timestamp_utc = self._clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        audit_id = f"AUD-{request.card_id}-{sequence:06d}-{payload_digest[:8]}"
        audit_record = ContinuityAuditRecord(
            audit_id=audit_id,
            sequence=sequence,
            timestamp_utc=timestamp_utc,
            card_id=request.card_id,
            request_id=request.request_id,
            idempotency_key=request.idempotency_key,
            choreography_ref=request.choreography_ref,
            actor_role=request.actor_role,
            status="RECORDED",
            requirement_count=len(request.requirements),
            evidence_sha256=payload_digest,
        )
        outcome = ContinuityOutcome(
            status="RECORDED",
            card_id=request.card_id,
            request_id=request.request_id,
            idempotency_key=request.idempotency_key,
            choreography_ref=request.choreography_ref,
            requirements_recorded=len(request.requirements),
            idempotent_replay=False,
            audit_record=audit_record,
        )
        self.store.commit_atomic(request, audit_record, payload_digest, outcome)
        self._emit_event(
            {
                "event": "bdat_ba.continuity.recorded",
                "audit_id": audit_id,
                "card_id": request.card_id,
                "idempotency_key": request.idempotency_key,
                "request_id": request.request_id,
                "requirements": len(request.requirements),
            }
        )
        return outcome

    def report_gaps(self, payload: Any) -> dict[str, Any]:
        """Non-mutating diagnostic report listing all violations and continuity gaps."""
        try:
            parsed = self.validate_request(payload)
        except ContinuityValidationError as exc:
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
            "idempotency_key": parsed.idempotency_key,
            "choreography_ref": parsed.choreography_ref,
            "violations": [],
            "gaps": [],
        }
