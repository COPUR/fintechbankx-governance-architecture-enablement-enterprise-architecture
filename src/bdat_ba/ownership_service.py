"""Application service for concurrent BDAT-BA business entity and data ownership alignment."""
from __future__ import annotations

import hashlib
import json
import sys
import threading
from datetime import datetime, timezone
from typing import Any, Callable, TextIO

from bdat_ba.config import TraceabilityConfig
from bdat_ba.models import TraceabilityValidationError
from bdat_ba.ownership_models import (
    DataOwnershipRequest,
    OwnershipAuditRecord,
    OwnershipConflictError,
    OwnershipOutcome,
)
from bdat_ba.ownership_store import ConcurrentOwnershipStore, OwnershipStore
from bdat_ba.ownership_validation import validate_and_parse_ownership_request


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _compute_ownership_digest(request: DataOwnershipRequest) -> str:
    canonical = {
        "card_id": request.card_id,
        "request_id": request.request_id,
        "choreography_ref": request.choreography_ref,
        "actor_role": request.actor_role,
        "entities": [
            ent.to_dict() for ent in sorted(request.entities, key=lambda item: item.entity_id)
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class BusinessDataOwnershipService:
    """Orchestrates fail-closed validation and concurrent atomic data ownership alignment."""

    def __init__(
        self,
        config: TraceabilityConfig,
        store: OwnershipStore | None = None,
        clock: Callable[[], datetime] | None = None,
        log_stream: TextIO | None = None,
    ) -> None:
        self.config = config
        self.store: OwnershipStore = store if store is not None else ConcurrentOwnershipStore()
        self._clock = clock if clock is not None else _utc_now
        self._log_stream = log_stream if log_stream is not None else sys.stderr
        self._log_lock = threading.Lock()

    def _emit_event(self, event: dict[str, Any]) -> None:
        if self.config.log_format == "json":
            line = json.dumps(event, sort_keys=True) + "\n"
        else:
            line = " ".join(f"{k}={v}" for k, v in sorted(event.items())) + "\n"
        with self._log_lock:
            self._log_stream.write(line)
            self._log_stream.flush()

    def validate_request(self, payload: Any) -> DataOwnershipRequest:
        """Validate ownership alignment payload fail-closed without mutating store state."""
        try:
            return validate_and_parse_ownership_request(payload, self.config)
        except TraceabilityValidationError as exc:
            self._emit_event(
                {
                    "event": "bdat_ba.ownership.rejected",
                    "card_id": exc.card_id,
                    "violation_count": len(exc.violations),
                    "gap_count": len(exc.gaps),
                }
            )
            raise

    def align_ownership(self, payload: Any) -> OwnershipOutcome:
        """Validate and commit banking business entity data ownership atomically under concurrency."""
        request = self.validate_request(payload)
        digest = _compute_ownership_digest(request)

        def _build_audit(sequence: int, committed_versions: dict[str, int]) -> OwnershipAuditRecord:
            timestamp_utc = self._clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            audit_id = f"AUD-OWN-{request.card_id}-{sequence:06d}-{digest[:8]}"
            return OwnershipAuditRecord(
                audit_id=audit_id,
                sequence=sequence,
                timestamp_utc=timestamp_utc,
                card_id=request.card_id,
                request_id=request.request_id,
                choreography_ref=request.choreography_ref,
                actor_role=request.actor_role,
                status="ALIGNED",
                entity_count=len(request.entities),
                entity_versions=tuple(sorted(committed_versions.items())),
                evidence_sha256=digest,
            )

        try:
            audit_record, committed_versions = self.store.commit_atomic(
                request,
                _build_audit,
                lock_timeout_seconds=self.config.lock_timeout_seconds,
            )
        except OwnershipConflictError as exc:
            self._emit_event(
                {
                    "event": "bdat_ba.ownership.conflict",
                    "card_id": exc.card_id,
                    "request_id": request.request_id,
                    "conflict_code": exc.conflict_code,
                }
            )
            raise

        self._emit_event(
            {
                "event": "bdat_ba.ownership.aligned",
                "audit_id": audit_record.audit_id,
                "sequence": audit_record.sequence,
                "card_id": request.card_id,
                "request_id": request.request_id,
                "entities": len(request.entities),
            }
        )
        return OwnershipOutcome(
            status="ALIGNED",
            card_id=request.card_id,
            request_id=request.request_id,
            choreography_ref=request.choreography_ref,
            entities_aligned=len(request.entities),
            entity_versions=committed_versions,
            audit_record=audit_record,
        )

    def report_ownership_gaps(self, payload: Any) -> dict[str, Any]:
        """Non-mutating diagnostic report listing ownership validation violations and gaps."""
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
