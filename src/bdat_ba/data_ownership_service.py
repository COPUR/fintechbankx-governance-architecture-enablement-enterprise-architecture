"""Application service for BDAT-BA business entity data ownership alignment with idempotency."""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from typing import Any, Callable, TextIO

from bdat_ba.config import TraceabilityConfig
from bdat_ba.data_ownership_models import (
    DataOwnershipAuditRecord,
    DataOwnershipOutcome,
    DataOwnershipRequest,
    DataOwnershipValidationError,
)
from bdat_ba.data_ownership_store import AtomicDataOwnershipStore, DataOwnershipStore
from bdat_ba.data_ownership_validation import validate_and_parse_data_ownership_request
from bdat_ba.models import ValidationViolation


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def compute_data_ownership_digest(request: DataOwnershipRequest) -> str:
    """Compute a deterministic SHA-256 fingerprint over the canonical business payload."""
    canonical = {
        "card_id": request.card_id,
        "choreography_ref": request.choreography_ref,
        "actor_role": request.actor_role,
        "entities": [
            ent.to_dict() for ent in sorted(request.entities, key=lambda e: e.entity_id)
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class BusinessDataOwnershipService:
    """Orchestrates fail-closed business entity data ownership alignment with idempotent replay."""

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
        """Validate data ownership payload fail-closed without mutating store state."""
        try:
            return validate_and_parse_data_ownership_request(payload, self.config)
        except DataOwnershipValidationError as exc:
            self._emit_event(
                {
                    "event": "bdat_ba.data_ownership.rejected",
                    "card_id": exc.card_id,
                    "violation_count": len(exc.violations),
                    "gap_count": len(exc.gaps),
                }
            )
            raise

    def process_request(self, payload: Any) -> DataOwnershipOutcome:
        """Validate, check idempotency ledger, and commit atomically or replay safely."""
        request = self.validate_request(payload)
        payload_sha256 = compute_data_ownership_digest(request)

        existing = self.store.get_idempotency_entry(request.idempotency_key)
        if existing is not None:
            if existing.payload_sha256 != payload_sha256:
                self._emit_event(
                    {
                        "event": "bdat_ba.data_ownership.idempotency_conflict",
                        "card_id": request.card_id,
                        "idempotency_key": request.idempotency_key,
                    }
                )
                raise DataOwnershipValidationError(
                    card_id=request.card_id,
                    violations=(
                        ValidationViolation(
                            code="IDEMPOTENCY_KEY_CONFLICT",
                            field="idempotency_key",
                            message=(
                                f"Idempotency key '{request.idempotency_key}' was already "
                                "committed with a different payload digest."
                            ),
                            entity_id=request.idempotency_key,
                        ),
                    ),
                )

            self._emit_event(
                {
                    "event": "bdat_ba.data_ownership.replayed",
                    "audit_id": existing.audit_record.audit_id,
                    "card_id": request.card_id,
                    "idempotency_key": request.idempotency_key,
                    "entities": existing.entities_recorded,
                }
            )
            return DataOwnershipOutcome(
                status="REPLAYED",
                card_id=existing.audit_record.card_id,
                request_id=existing.audit_record.request_id,
                idempotency_key=existing.idempotency_key,
                choreography_ref=existing.audit_record.choreography_ref,
                entities_recorded=existing.entities_recorded,
                payload_sha256=existing.payload_sha256,
                idempotent_replay=True,
                audit_record=existing.audit_record,
            )

        sequence = self.store.next_sequence()
        timestamp_utc = self._clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        audit_id = f"AUD-DATA-{request.card_id}-{sequence:06d}-{payload_sha256[:8]}"
        audit_record = DataOwnershipAuditRecord(
            audit_id=audit_id,
            sequence=sequence,
            timestamp_utc=timestamp_utc,
            card_id=request.card_id,
            request_id=request.request_id,
            idempotency_key=request.idempotency_key,
            choreography_ref=request.choreography_ref,
            actor_role=request.actor_role,
            status="RECORDED",
            entity_count=len(request.entities),
            payload_sha256=payload_sha256,
        )
        self.store.commit_atomic(request, payload_sha256, audit_record)
        self._emit_event(
            {
                "event": "bdat_ba.data_ownership.recorded",
                "audit_id": audit_id,
                "card_id": request.card_id,
                "idempotency_key": request.idempotency_key,
                "entities": len(request.entities),
            }
        )
        return DataOwnershipOutcome(
            status="RECORDED",
            card_id=request.card_id,
            request_id=request.request_id,
            idempotency_key=request.idempotency_key,
            choreography_ref=request.choreography_ref,
            entities_recorded=len(request.entities),
            payload_sha256=payload_sha256,
            idempotent_replay=False,
            audit_record=audit_record,
        )

    def report_gaps(self, payload: Any) -> dict[str, Any]:
        """Non-mutating diagnostic report listing all violations and ownership gaps."""
        try:
            parsed = self.validate_request(payload)
        except DataOwnershipValidationError as exc:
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
