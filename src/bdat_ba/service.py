"""Application service for BDAT-BA capability-to-service traceability validation."""
from __future__ import annotations

import hashlib
import json
import sys
import threading
from datetime import datetime, timezone
from typing import Any, Callable, TextIO

from bdat_ba.config import TraceabilityConfig
from bdat_ba.models import (
    AuditRecord,
    TraceabilityConcurrencyError,
    TraceabilityOutcome,
    TraceabilityRequest,
    TraceabilityValidationError,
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
    """Orchestrates FP1 (read & record evidence) and FP2 (report missing evidence)."""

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
        self._log_lock = threading.Lock()

    def _emit_event(self, event: dict[str, Any]) -> None:
        if self.config.log_format == "json":
            line = json.dumps(event, sort_keys=True) + "\n"
        else:
            parts = " ".join(f"{k}={v}" for k, v in sorted(event.items()))
            line = parts + "\n"
        with self._log_lock:
            self._log_stream.write(line)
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

    def process_request(self, payload: Any) -> TraceabilityOutcome:
        """FP1: Validate input, commit capability-to-service mappings atomically, record audit."""
        request = self.validate_request(payload)
        digest = _compute_evidence_digest(request)

        def _build_audit(sequence: int, catalog_version: int) -> AuditRecord:
            timestamp_utc = self._clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            audit_id = f"AUD-{request.card_id}-{sequence:06d}-{digest[:8]}"
            return AuditRecord(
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
                evidence_sha256=digest,
                catalog_version=catalog_version,
            )

        try:
            audit_record = self.store.execute_atomic(
                request,
                _build_audit,
                timeout_seconds=self.config.lock_timeout_seconds,
            )
        except TraceabilityConcurrencyError as exc:
            self._emit_event(
                {
                    "event": "bdat_ba.traceability.concurrency_rejected",
                    "card_id": exc.card_id,
                    "request_id": request.request_id,
                    "violation_count": len(exc.violations),
                }
            )
            raise

        self._emit_event(
            {
                "event": "bdat_ba.traceability.recorded",
                "audit_id": audit_record.audit_id,
                "card_id": request.card_id,
                "request_id": request.request_id,
                "catalog_version": audit_record.catalog_version,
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
            catalog_version=audit_record.catalog_version,
        )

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
