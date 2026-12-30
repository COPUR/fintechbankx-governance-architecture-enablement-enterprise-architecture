"""Application service for BDAT-BA business entity and data ownership alignment validation."""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from typing import Any, Callable, TextIO

from bdat_ba.config import TraceabilityConfig
from bdat_ba.ownership_models import (
    DataOwnershipAuditRecord,
    DataOwnershipOutcome,
    DataOwnershipRequest,
    DataOwnershipValidationError,
)
from bdat_ba.ownership_store import AtomicDataOwnershipStore, DataOwnershipStore
from bdat_ba.ownership_validation import validate_and_parse_ownership_request


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _compute_ownership_evidence_digest(request: DataOwnershipRequest) -> str:
    canonical = {
        "card_id": request.card_id,
        "request_id": request.request_id,
        "choreography_ref": request.choreography_ref,
        "actor_role": request.actor_role,
        "services": [
            svc.to_dict() for svc in sorted(request.services, key=lambda s: s.service_id)
        ],
        "business_entities": [
            ent.to_dict()
            for ent in sorted(request.business_entities, key=lambda e: e.entity_id)
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class BusinessDataOwnershipService:
    """Orchestrates FP1 (read & record evidence) and FP2 (report missing/conflicting ownership)."""

    def __init__(
        self,
        config: TraceabilityConfig,
        store: DataOwnershipStore | None = None,
        clock: Callable[[], datetime] | None = None,
        log_stream: TextIO | None = None,
    ) -> None:
        self.config = config
        self.store: DataOwnershipStore = (
            store if store is not None else AtomicDataOwnershipStore()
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

    def validate_request(self, payload: Any) -> DataOwnershipRequest:
        """FP2: Validate payload and store ownership invariants fail-closed without mutation."""
        try:
            parsed = validate_and_parse_ownership_request(payload, self.config)
            violations, conflicts = self.store.find_conflicts(parsed)
            if violations or conflicts:
                raise DataOwnershipValidationError(
                    card_id=parsed.card_id,
                    violations=violations,
                    conflicts=conflicts,
                )
            return parsed
        except DataOwnershipValidationError as exc:
            self._emit_event(
                {
                    "event": "bdat_ba.ownership.rejected",
                    "card_id": exc.card_id,
                    "violation_count": len(exc.violations),
                    "conflict_count": len(exc.conflicts),
                    "affected_entities": list(exc.affected_entities),
                }
            )
            raise

    def process_request(self, payload: Any) -> DataOwnershipOutcome:
        """FP1: Validate input, commit entity ownership mappings atomically, record audit."""
        request = self.validate_request(payload)
        sequence = self.store.next_sequence()
        timestamp_utc = self._clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        digest = _compute_ownership_evidence_digest(request)
        audit_id = f"AUD-OWN-{request.card_id}-{sequence:06d}-{digest[:8]}"
        audit_record = DataOwnershipAuditRecord(
            audit_id=audit_id,
            sequence=sequence,
            timestamp_utc=timestamp_utc,
            card_id=request.card_id,
            request_id=request.request_id,
            choreography_ref=request.choreography_ref,
            actor_role=request.actor_role,
            status="RECORDED",
            entity_count=len(request.business_entities),
            service_count=len(request.services),
            evidence_sha256=digest,
        )
        self.store.commit_atomic(request, audit_record)
        self._emit_event(
            {
                "event": "bdat_ba.ownership.recorded",
                "audit_id": audit_id,
                "card_id": request.card_id,
                "request_id": request.request_id,
                "entities": len(request.business_entities),
                "services": len(request.services),
            }
        )
        return DataOwnershipOutcome(
            status="RECORDED",
            card_id=request.card_id,
            request_id=request.request_id,
            choreography_ref=request.choreography_ref,
            entities_recorded=len(request.business_entities),
            services_recorded=len(request.services),
            audit_record=audit_record,
        )

    def report_ownership_issues(self, payload: Any) -> dict[str, Any]:
        """Non-mutating diagnostic report listing violations, conflicts, and affected entities."""
        try:
            parsed = self.validate_request(payload)
        except DataOwnershipValidationError as exc:
            return {
                "valid": False,
                "card_id": exc.card_id,
                "affected_entities": list(exc.affected_entities),
                "violations": [v.to_dict() for v in exc.violations],
                "conflicts": [c.to_dict() for c in exc.conflicts],
            }
        return {
            "valid": True,
            "card_id": parsed.card_id,
            "request_id": parsed.request_id,
            "choreography_ref": parsed.choreography_ref,
            "affected_entities": [],
            "violations": [],
            "conflicts": [],
        }
