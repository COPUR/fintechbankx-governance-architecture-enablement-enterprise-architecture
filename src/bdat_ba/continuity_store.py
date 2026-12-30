"""Atomic service continuity catalog storage port and copy-on-write idempotent adapters."""
from __future__ import annotations

import json
import os
import pathlib
import tempfile
from dataclasses import dataclass
from typing import Any, Protocol

from bdat_ba.continuity_models import (
    ContinuityAuditRecord,
    ContinuityCatalogRequest,
    ContinuityOutcome,
    IdempotencyConflictError,
    ServiceContinuityRequirement,
)


@dataclass(frozen=True)
class IdempotencyRecord:
    """Committed idempotency ledger entry binding a key to its canonical payload digest and outcome."""

    idempotency_key: str
    request_id: str
    payload_sha256: str
    outcome: ContinuityOutcome

    def to_dict(self) -> dict[str, Any]:
        return {
            "idempotency_key": self.idempotency_key,
            "request_id": self.request_id,
            "payload_sha256": self.payload_sha256,
            "outcome": self.outcome.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "IdempotencyRecord":
        raw_outcome = data["outcome"]
        audit = ContinuityAuditRecord(**raw_outcome["audit_record"])
        outcome = ContinuityOutcome(
            status=raw_outcome["status"],
            card_id=raw_outcome["card_id"],
            request_id=raw_outcome["request_id"],
            idempotency_key=raw_outcome["idempotency_key"],
            choreography_ref=raw_outcome["choreography_ref"],
            requirements_recorded=raw_outcome["requirements_recorded"],
            idempotent_replay=raw_outcome["idempotent_replay"],
            audit_record=audit,
        )
        return cls(
            idempotency_key=data["idempotency_key"],
            request_id=data["request_id"],
            payload_sha256=data["payload_sha256"],
            outcome=outcome,
        )


@dataclass(frozen=True)
class ContinuityStoreSnapshot:
    """Immutable point-in-time snapshot used to verify zero state corruption."""

    requirements: tuple[tuple[str, ServiceContinuityRequirement], ...]
    audit_log: tuple[ContinuityAuditRecord, ...]
    idempotency_records: tuple[tuple[str, IdempotencyRecord], ...]


class ContinuityStore(Protocol):
    """Storage port for atomic, idempotent service continuity catalog persistence."""

    def snapshot(self) -> ContinuityStoreSnapshot: ...

    def next_sequence(self) -> int: ...

    def get_idempotency_record(self, idempotency_key: str) -> IdempotencyRecord | None: ...

    def commit_atomic(
        self,
        request: ContinuityCatalogRequest,
        audit_record: ContinuityAuditRecord,
        payload_sha256: str,
        outcome: ContinuityOutcome,
    ) -> None: ...

    def get_requirement(self, requirement_id: str) -> ServiceContinuityRequirement | None: ...

    def audit_records(self) -> tuple[ContinuityAuditRecord, ...]: ...


class AtomicContinuityStore:
    """In-memory copy-on-write store guaranteeing atomic commits and idempotency integrity."""

    def __init__(self) -> None:
        self._requirements: dict[str, ServiceContinuityRequirement] = {}
        self._audit_log: list[ContinuityAuditRecord] = []
        self._idempotency: dict[str, IdempotencyRecord] = {}

    def snapshot(self) -> ContinuityStoreSnapshot:
        return ContinuityStoreSnapshot(
            requirements=tuple(sorted(self._requirements.items())),
            audit_log=tuple(self._audit_log),
            idempotency_records=tuple(sorted(self._idempotency.items())),
        )

    def next_sequence(self) -> int:
        return len(self._audit_log) + 1

    def get_idempotency_record(self, idempotency_key: str) -> IdempotencyRecord | None:
        return self._idempotency.get(idempotency_key)

    def _before_swap_hook(self) -> None:
        """Extension hook invoked after staging and before swapping committed state."""

    def commit_atomic(
        self,
        request: ContinuityCatalogRequest,
        audit_record: ContinuityAuditRecord,
        payload_sha256: str,
        outcome: ContinuityOutcome,
    ) -> None:
        existing = self._idempotency.get(request.idempotency_key)
        if existing is not None:
            raise IdempotencyConflictError(
                card_id=request.card_id,
                idempotency_key=request.idempotency_key,
                existing_sha256=existing.payload_sha256,
                incoming_sha256=payload_sha256,
            )

        staged_requirements = dict(self._requirements)
        for req in request.requirements:
            staged_requirements[req.requirement_id] = req

        staged_audit = list(self._audit_log)
        staged_audit.append(audit_record)

        staged_idempotency = dict(self._idempotency)
        staged_idempotency[request.idempotency_key] = IdempotencyRecord(
            idempotency_key=request.idempotency_key,
            request_id=request.request_id,
            payload_sha256=payload_sha256,
            outcome=outcome,
        )

        self._before_swap_hook()

        self._requirements = staged_requirements
        self._audit_log = staged_audit
        self._idempotency = staged_idempotency

    def get_requirement(self, requirement_id: str) -> ServiceContinuityRequirement | None:
        return self._requirements.get(requirement_id)

    def audit_records(self) -> tuple[ContinuityAuditRecord, ...]:
        return tuple(self._audit_log)


class FileBackedContinuityStore(AtomicContinuityStore):
    """Crash-safe JSON continuity store using temp-file write + fsync + atomic os.replace."""

    def __init__(self, state_path: pathlib.Path) -> None:
        super().__init__()
        self._state_path = state_path.resolve()
        if self._state_path.is_file():
            self._load()

    def _load(self) -> None:
        raw = json.loads(self._state_path.read_text(encoding="utf-8"))
        self._requirements = {
            item["requirement_id"]: ServiceContinuityRequirement(**item)
            for item in raw.get("requirements", [])
        }
        self._audit_log = [ContinuityAuditRecord(**item) for item in raw.get("audit_log", [])]
        self._idempotency = {
            item["idempotency_key"]: IdempotencyRecord.from_dict(item)
            for item in raw.get("idempotency_records", [])
        }

    def commit_atomic(
        self,
        request: ContinuityCatalogRequest,
        audit_record: ContinuityAuditRecord,
        payload_sha256: str,
        outcome: ContinuityOutcome,
    ) -> None:
        previous = self.snapshot()
        super().commit_atomic(request, audit_record, payload_sha256, outcome)
        try:
            self._persist_atomic()
        except Exception:
            self._requirements = dict(previous.requirements)
            self._audit_log = list(previous.audit_log)
            self._idempotency = dict(previous.idempotency_records)
            raise

    def _persist_atomic(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "requirements": [req.to_dict() for _, req in sorted(self._requirements.items())],
            "audit_log": [rec.to_dict() for rec in self._audit_log],
            "idempotency_records": [
                rec.to_dict() for _, rec in sorted(self._idempotency.items())
            ],
        }
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self._state_path.parent),
            prefix=f".{self._state_path.name}.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:  # 12f-allow: optional Factor XII one-off CLI state file
                json.dump(payload, handle, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self._state_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
