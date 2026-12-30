"""Atomic copy-on-write storage port and file-backed adapter for BDAT-BA continuity audit trail."""
from __future__ import annotations

import json
import os
import pathlib
import tempfile
from dataclasses import dataclass, replace
from typing import Protocol

from bdat_ba.continuity_models import (
    GENESIS_AUDIT_HASH,
    ContinuityAuditEntry,
    ContinuityCatalogError,
    ContinuityRequest,
    ServiceContinuityRequirement,
)
from bdat_ba.models import ValidationViolation


@dataclass(frozen=True)
class ContinuityStoreSnapshot:
    """Immutable point-in-time snapshot used to verify zero state corruption."""

    requirements: tuple[tuple[str, ServiceContinuityRequirement], ...]
    audit_log: tuple[ContinuityAuditEntry, ...]
    processed_request_ids: frozenset[str]


class ContinuityStore(Protocol):
    """Storage port for atomic service continuity catalog and hash-chained audit trail persistence."""

    def snapshot(self) -> ContinuityStoreSnapshot: ...

    def next_sequence(self) -> int: ...

    def head_hash(self) -> str: ...

    def commit_atomic(
        self, request: ContinuityRequest, audit_entry: ContinuityAuditEntry
    ) -> None: ...

    def get_requirement(self, requirement_id: str) -> ServiceContinuityRequirement | None: ...

    def audit_entries(self) -> tuple[ContinuityAuditEntry, ...]: ...


class AtomicContinuityStore:
    """In-memory copy-on-write store guaranteeing all-or-nothing atomic continuity commits."""

    def __init__(self) -> None:
        self._requirements: dict[str, ServiceContinuityRequirement] = {}
        self._audit_log: list[ContinuityAuditEntry] = []
        self._processed_requests: set[str] = set()

    def snapshot(self) -> ContinuityStoreSnapshot:
        return ContinuityStoreSnapshot(
            requirements=tuple(sorted(self._requirements.items())),
            audit_log=tuple(self._audit_log),
            processed_request_ids=frozenset(self._processed_requests),
        )

    def next_sequence(self) -> int:
        return len(self._audit_log) + 1

    def head_hash(self) -> str:
        if not self._audit_log:
            return GENESIS_AUDIT_HASH
        return self._audit_log[-1].entry_hash

    def _before_swap_hook(self) -> None:
        """Extension hook invoked after staging and before swapping committed state."""

    def commit_atomic(
        self, request: ContinuityRequest, audit_entry: ContinuityAuditEntry
    ) -> None:
        if request.request_id in self._processed_requests:
            raise ContinuityCatalogError(
                card_id=request.card_id,
                violations=(
                    ValidationViolation(
                        code="DUPLICATE_REQUEST_ID",
                        field="request_id",
                        message=f"Request '{request.request_id}' has already been recorded.",
                        entity_id=request.request_id,
                    ),
                ),
            )

        lifecycle_violations: list[ValidationViolation] = []
        staged_requirements = dict(self._requirements)
        for idx, req in enumerate(request.requirements):
            field = f"requirements[{idx}].requirement_id"
            exists = req.requirement_id in staged_requirements
            if request.action == "REGISTER":
                if exists:
                    lifecycle_violations.append(
                        ValidationViolation(
                            code="DUPLICATE_REQUIREMENT_ID",
                            field=field,
                            message=f"Requirement '{req.requirement_id}' already exists.",
                            entity_id=req.requirement_id,
                        )
                    )
                else:
                    staged_requirements[req.requirement_id] = replace(req, status="ACTIVE")
            elif request.action == "UPDATE":
                if not exists:
                    lifecycle_violations.append(
                        ValidationViolation(
                            code="UNKNOWN_REQUIREMENT_ID",
                            field=field,
                            message=f"Requirement '{req.requirement_id}' does not exist for UPDATE.",
                            entity_id=req.requirement_id,
                        )
                    )
                else:
                    staged_requirements[req.requirement_id] = replace(req, status="ACTIVE")
            elif request.action == "RETIRE":
                if not exists:
                    lifecycle_violations.append(
                        ValidationViolation(
                            code="UNKNOWN_REQUIREMENT_ID",
                            field=field,
                            message=f"Requirement '{req.requirement_id}' does not exist for RETIRE.",
                            entity_id=req.requirement_id,
                        )
                    )
                else:
                    staged_requirements[req.requirement_id] = replace(req, status="RETIRED")

        if lifecycle_violations:
            raise ContinuityCatalogError(
                card_id=request.card_id,
                violations=tuple(lifecycle_violations),
            )

        staged_audit = list(self._audit_log)
        staged_audit.append(audit_entry)

        staged_requests = set(self._processed_requests)
        staged_requests.add(request.request_id)

        self._before_swap_hook()

        self._requirements = staged_requirements
        self._audit_log = staged_audit
        self._processed_requests = staged_requests

    def get_requirement(self, requirement_id: str) -> ServiceContinuityRequirement | None:
        return self._requirements.get(requirement_id)

    def audit_entries(self) -> tuple[ContinuityAuditEntry, ...]:
        return tuple(self._audit_log)


class FileBackedContinuityStore(AtomicContinuityStore):
    """Crash-safe JSON store using temp-file write + fsync + atomic os.replace."""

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
        self._audit_log = [
            ContinuityAuditEntry(
                audit_id=item["audit_id"],
                sequence=item["sequence"],
                timestamp_utc=item["timestamp_utc"],
                card_id=item["card_id"],
                request_id=item["request_id"],
                choreography_ref=item["choreography_ref"],
                actor_role=item["actor_role"],
                action=item["action"],
                status=item["status"],
                requirement_ids=tuple(item["requirement_ids"]),
                requirement_count=item["requirement_count"],
                evidence_sha256=item["evidence_sha256"],
                previous_hash=item["previous_hash"],
                entry_hash=item["entry_hash"],
            )
            for item in raw.get("audit_log", [])
        ]
        self._processed_requests = set(raw.get("processed_request_ids", []))

    def commit_atomic(
        self, request: ContinuityRequest, audit_entry: ContinuityAuditEntry
    ) -> None:
        previous = self.snapshot()
        super().commit_atomic(request, audit_entry)
        try:
            self._persist_atomic()
        except Exception:
            self._requirements = dict(previous.requirements)
            self._audit_log = list(previous.audit_log)
            self._processed_requests = set(previous.processed_request_ids)
            raise

    def _persist_atomic(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "requirements": [req.to_dict() for _, req in sorted(self._requirements.items())],
            "audit_log": [entry.to_dict() for entry in self._audit_log],
            "processed_request_ids": sorted(self._processed_requests),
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
