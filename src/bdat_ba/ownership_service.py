"""Application service for BDAT-BA business entity data ownership alignment and audit trail."""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from typing import Any, Callable, Sequence, TextIO

from bdat_ba.config import TraceabilityConfig
from bdat_ba.ownership_models import (
    GENESIS_AUDIT_HASH,
    AuditTrailVerificationReport,
    DataOwnershipAuditEntry,
    DataOwnershipOutcome,
    DataOwnershipRequest,
    DataOwnershipValidationError,
    DataOwnershipViolation,
    OwnershipChangeRecord,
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
        "entities": [
            entity.to_dict() for entity in sorted(request.entities, key=lambda e: e.entity_id)
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compute_audit_entry_hash(
    *,
    sequence: int,
    timestamp_utc: str,
    card_id: str,
    request_id: str,
    choreography_ref: str,
    actor_role: str,
    action: str,
    entity_ids: Sequence[str],
    ownership_changes: Sequence[OwnershipChangeRecord],
    previous_hash: str,
    evidence_sha256: str,
) -> str:
    """Compute canonical SHA-256 hash chaining this audit entry to its predecessor."""
    canonical = {
        "sequence": sequence,
        "timestamp_utc": timestamp_utc,
        "card_id": card_id,
        "request_id": request_id,
        "choreography_ref": choreography_ref,
        "actor_role": actor_role,
        "action": action,
        "entity_ids": list(entity_ids),
        "ownership_changes": [change.to_dict() for change in ownership_changes],
        "previous_hash": previous_hash,
        "evidence_sha256": evidence_sha256,
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class BusinessDataOwnershipService:
    """Orchestrates business entity data ownership alignment and tamper-evident audit trails."""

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
        """Validate payload fail-closed without mutating store state."""
        try:
            return validate_and_parse_ownership_request(payload, self.config)
        except DataOwnershipValidationError as exc:
            self._emit_event(
                {
                    "event": "bdat_ba.ownership.rejected",
                    "card_id": exc.card_id,
                    "violation_count": len(exc.violations),
                    "gap_count": len(exc.gaps),
                }
            )
            raise

    def _build_changes(
        self, request: DataOwnershipRequest
    ) -> tuple[str, tuple[OwnershipChangeRecord, ...]]:
        changes: list[OwnershipChangeRecord] = []
        has_transfer = False
        has_created = False
        for entity in sorted(request.entities, key=lambda e: e.entity_id):
            existing = self.store.get_entity(entity.entity_id)
            if existing is None:
                has_created = True
                changes.append(
                    OwnershipChangeRecord(
                        entity_id=entity.entity_id,
                        change_type="CREATED",
                        previous_owner_service_id=None,
                        new_owner_service_id=entity.owning_service_id,
                        previous_schema=None,
                        new_schema=entity.data_store_schema,
                    )
                )
            elif (
                existing.owning_service_id != entity.owning_service_id
                or existing.data_store_schema != entity.data_store_schema
            ):
                has_transfer = True
                changes.append(
                    OwnershipChangeRecord(
                        entity_id=entity.entity_id,
                        change_type="TRANSFERRED",
                        previous_owner_service_id=existing.owning_service_id,
                        new_owner_service_id=entity.owning_service_id,
                        previous_schema=existing.data_store_schema,
                        new_schema=entity.data_store_schema,
                    )
                )
            else:
                changes.append(
                    OwnershipChangeRecord(
                        entity_id=entity.entity_id,
                        change_type="CONFIRMED",
                        previous_owner_service_id=existing.owning_service_id,
                        new_owner_service_id=entity.owning_service_id,
                        previous_schema=existing.data_store_schema,
                        new_schema=entity.data_store_schema,
                    )
                )

        if has_transfer:
            action = "OWNERSHIP_TRANSFERRED"
        elif has_created:
            action = "ALIGN_REGISTERED"
        else:
            action = "ALIGN_CONFIRMED"
        return action, tuple(changes)

    def process_alignment(self, payload: Any) -> DataOwnershipOutcome:
        """Validate, compute ownership diffs and hash-chain link, and commit atomically."""
        request = self.validate_request(payload)
        sequence = self.store.next_sequence()
        previous_hash = self.store.head_hash()
        timestamp_utc = self._clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        evidence_digest = _compute_ownership_evidence_digest(request)
        entity_ids = tuple(sorted(entity.entity_id for entity in request.entities))
        action, changes = self._build_changes(request)
        entry_hash = compute_audit_entry_hash(
            sequence=sequence,
            timestamp_utc=timestamp_utc,
            card_id=request.card_id,
            request_id=request.request_id,
            choreography_ref=request.choreography_ref,
            actor_role=request.actor_role,
            action=action,
            entity_ids=entity_ids,
            ownership_changes=changes,
            previous_hash=previous_hash,
            evidence_sha256=evidence_digest,
        )
        audit_id = f"OWN-AUD-{request.card_id}-{sequence:06d}-{entry_hash[:8]}"
        audit_entry = DataOwnershipAuditEntry(
            audit_id=audit_id,
            sequence=sequence,
            timestamp_utc=timestamp_utc,
            card_id=request.card_id,
            request_id=request.request_id,
            choreography_ref=request.choreography_ref,
            actor_role=request.actor_role,
            action=action,
            entity_ids=entity_ids,
            ownership_changes=changes,
            previous_hash=previous_hash,
            evidence_sha256=evidence_digest,
            entry_sha256=entry_hash,
        )
        self.store.commit_atomic(request, audit_entry)
        self._emit_event(
            {
                "event": "bdat_ba.ownership.aligned",
                "audit_id": audit_id,
                "action": action,
                "card_id": request.card_id,
                "request_id": request.request_id,
                "entities": len(request.entities),
                "entry_sha256": entry_hash,
            }
        )
        return DataOwnershipOutcome(
            status="ALIGNED",
            card_id=request.card_id,
            request_id=request.request_id,
            choreography_ref=request.choreography_ref,
            entities_aligned=len(request.entities),
            audit_entry=audit_entry,
        )

    def verify_audit_trail(
        self, entries: Sequence[DataOwnershipAuditEntry] | None = None
    ) -> AuditTrailVerificationReport:
        """Verify contiguous sequences, hash-chain links, and per-entry SHA-256 digests."""
        chain = tuple(self.store.audit_trail() if entries is None else entries)
        violations: list[DataOwnershipViolation] = []
        expected_prev = GENESIS_AUDIT_HASH

        for idx, entry in enumerate(chain, start=1):
            if entry.sequence != idx:
                violations.append(
                    DataOwnershipViolation(
                        code="SEQUENCE_GAP",
                        field=f"audit_trail[{idx - 1}].sequence",
                        message=f"Expected sequence {idx}, found {entry.sequence}.",
                        entity_id=entry.audit_id,
                    )
                )
            if entry.previous_hash != expected_prev:
                violations.append(
                    DataOwnershipViolation(
                        code="BROKEN_HASH_CHAIN",
                        field=f"audit_trail[{idx - 1}].previous_hash",
                        message=(
                            f"Audit entry '{entry.audit_id}' previous_hash does not match "
                            "predecessor entry_sha256."
                        ),
                        entity_id=entry.audit_id,
                    )
                )
            recomputed = compute_audit_entry_hash(
                sequence=entry.sequence,
                timestamp_utc=entry.timestamp_utc,
                card_id=entry.card_id,
                request_id=entry.request_id,
                choreography_ref=entry.choreography_ref,
                actor_role=entry.actor_role,
                action=entry.action,
                entity_ids=entry.entity_ids,
                ownership_changes=entry.ownership_changes,
                previous_hash=entry.previous_hash,
                evidence_sha256=entry.evidence_sha256,
            )
            if entry.entry_sha256 != recomputed:
                violations.append(
                    DataOwnershipViolation(
                        code="TAMPERED_AUDIT_ENTRY",
                        field=f"audit_trail[{idx - 1}].entry_sha256",
                        message=(
                            f"Audit entry '{entry.audit_id}' digest mismatch; "
                            "committed audit trail has been altered."
                        ),
                        entity_id=entry.audit_id,
                    )
                )
            expected_prev = entry.entry_sha256

        head_hash = chain[-1].entry_sha256 if chain else GENESIS_AUDIT_HASH
        return AuditTrailVerificationReport(
            valid=not violations,
            entries_verified=len(chain),
            head_hash=head_hash,
            violations=tuple(violations),
        )

    def query_audit_trail(
        self,
        *,
        entity_id: str | None = None,
        card_id: str | None = None,
        actor_role: str | None = None,
        owning_service_id: str | None = None,
    ) -> tuple[DataOwnershipAuditEntry, ...]:
        """Return immutable audit trail entries matching all supplied filter criteria."""
        results: list[DataOwnershipAuditEntry] = []
        for entry in self.store.audit_trail():
            if entity_id is not None and entity_id not in entry.entity_ids:
                continue
            if card_id is not None and entry.card_id != card_id:
                continue
            if actor_role is not None and entry.actor_role != actor_role:
                continue
            if owning_service_id is not None and not any(
                change.new_owner_service_id == owning_service_id
                or change.previous_owner_service_id == owning_service_id
                for change in entry.ownership_changes
            ):
                continue
            results.append(entry)
        return tuple(results)

    def report_gaps(self, payload: Any) -> dict[str, Any]:
        """Non-mutating diagnostic report listing all ownership violations and gaps."""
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
            "choreography_ref": parsed.choreography_ref,
            "violations": [],
            "gaps": [],
        }
