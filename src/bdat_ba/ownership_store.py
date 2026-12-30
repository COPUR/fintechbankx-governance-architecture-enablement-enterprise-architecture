"""Atomic copy-on-write storage port and crash-safe adapter for data ownership audit trail."""
from __future__ import annotations

import json
import os
import pathlib
import tempfile
from dataclasses import dataclass
from typing import Protocol

from bdat_ba.ownership_models import (
    GENESIS_AUDIT_HASH,
    BusinessEntityOwnership,
    DataOwnershipAuditEntry,
    DataOwnershipGap,
    DataOwnershipRequest,
    DataOwnershipValidationError,
    DataOwnershipViolation,
    OwnershipChangeRecord,
)


@dataclass(frozen=True)
class OwnershipStoreSnapshot:
    """Immutable point-in-time snapshot used to verify zero state corruption."""

    entities: tuple[tuple[str, BusinessEntityOwnership], ...]
    audit_trail: tuple[DataOwnershipAuditEntry, ...]
    processed_request_ids: frozenset[str]


class DataOwnershipStore(Protocol):
    """Storage port for atomic business entity ownership and hash-chained audit trail."""

    def snapshot(self) -> OwnershipStoreSnapshot: ...

    def next_sequence(self) -> int: ...

    def head_hash(self) -> str: ...

    def get_entity(self, entity_id: str) -> BusinessEntityOwnership | None: ...

    def list_entities(self) -> tuple[BusinessEntityOwnership, ...]: ...

    def audit_trail(self) -> tuple[DataOwnershipAuditEntry, ...]: ...

    def commit_atomic(
        self, request: DataOwnershipRequest, audit_entry: DataOwnershipAuditEntry
    ) -> None: ...


class AtomicDataOwnershipStore:
    """In-memory copy-on-write store guaranteeing atomic commits and single-owner schema safety."""

    def __init__(self) -> None:
        self._entities: dict[str, BusinessEntityOwnership] = {}
        self._audit_trail: list[DataOwnershipAuditEntry] = []
        self._processed_requests: set[str] = set()

    def snapshot(self) -> OwnershipStoreSnapshot:
        return OwnershipStoreSnapshot(
            entities=tuple(sorted(self._entities.items())),
            audit_trail=tuple(self._audit_trail),
            processed_request_ids=frozenset(self._processed_requests),
        )

    def next_sequence(self) -> int:
        return len(self._audit_trail) + 1

    def head_hash(self) -> str:
        if not self._audit_trail:
            return GENESIS_AUDIT_HASH
        return self._audit_trail[-1].entry_sha256

    def get_entity(self, entity_id: str) -> BusinessEntityOwnership | None:
        return self._entities.get(entity_id)

    def list_entities(self) -> tuple[BusinessEntityOwnership, ...]:
        return tuple(entity for _, entity in sorted(self._entities.items()))

    def audit_trail(self) -> tuple[DataOwnershipAuditEntry, ...]:
        return tuple(self._audit_trail)

    def _before_swap_hook(self) -> None:
        """Extension hook invoked after staging and before swapping committed state."""

    def commit_atomic(
        self, request: DataOwnershipRequest, audit_entry: DataOwnershipAuditEntry
    ) -> None:
        if request.request_id in self._processed_requests:
            raise DataOwnershipValidationError(
                card_id=request.card_id,
                violations=(
                    DataOwnershipViolation(
                        code="DUPLICATE_REQUEST_ID",
                        field="request_id",
                        message=f"Request '{request.request_id}' has already been recorded.",
                        entity_id=request.request_id,
                    ),
                ),
            )

        staged_entities = dict(self._entities)
        for entity in request.entities:
            staged_entities[entity.entity_id] = entity

        # Enforce global single-owner schema invariant across the committed entity catalog
        schema_to_service: dict[str, str] = {}
        schema_violations: list[DataOwnershipViolation] = []
        schema_gaps: list[DataOwnershipGap] = []
        for entity in staged_entities.values():
            owner_svc = schema_to_service.get(entity.data_store_schema)
            if owner_svc is not None and owner_svc != entity.owning_service_id:
                schema_violations.append(
                    DataOwnershipViolation(
                        code="SHARED_SCHEMA_VIOLATION",
                        field="data_store_schema",
                        message=(
                            f"Schema '{entity.data_store_schema}' is already owned by "
                            f"'{owner_svc}'; cannot also be owned by '{entity.owning_service_id}'."
                        ),
                        entity_id=entity.entity_id,
                    )
                )
                schema_gaps.append(
                    DataOwnershipGap(
                        gap_type="SHARED_SCHEMA_VIOLATION",
                        entity_id=entity.entity_id,
                        reason="Cross-service shared schema violates single-owner persistence rule.",
                        missing_attribute="data_store_schema",
                    )
                )
            else:
                schema_to_service[entity.data_store_schema] = entity.owning_service_id

        if schema_violations:
            raise DataOwnershipValidationError(
                card_id=request.card_id,
                violations=tuple(schema_violations),
                gaps=tuple(schema_gaps),
            )

        staged_audit = list(self._audit_trail)
        staged_audit.append(audit_entry)

        staged_requests = set(self._processed_requests)
        staged_requests.add(request.request_id)

        self._before_swap_hook()

        self._entities = staged_entities
        self._audit_trail = staged_audit
        self._processed_requests = staged_requests


class FileBackedDataOwnershipStore(AtomicDataOwnershipStore):
    """Crash-safe JSON store using temp-file write + fsync + atomic os.replace."""

    def __init__(self, state_path: pathlib.Path) -> None:
        super().__init__()
        self._state_path = state_path.resolve()
        if self._state_path.is_file():
            self._load()

    def _load(self) -> None:
        raw = json.loads(self._state_path.read_text(encoding="utf-8"))
        self._entities = {
            item["entity_id"]: BusinessEntityOwnership(**item)
            for item in raw.get("entities", [])
        }
        self._audit_trail = [
            DataOwnershipAuditEntry(
                audit_id=item["audit_id"],
                sequence=item["sequence"],
                timestamp_utc=item["timestamp_utc"],
                card_id=item["card_id"],
                request_id=item["request_id"],
                choreography_ref=item["choreography_ref"],
                actor_role=item["actor_role"],
                action=item["action"],
                entity_ids=tuple(item["entity_ids"]),
                ownership_changes=tuple(
                    OwnershipChangeRecord(**change) for change in item["ownership_changes"]
                ),
                previous_hash=item["previous_hash"],
                evidence_sha256=item["evidence_sha256"],
                entry_sha256=item["entry_sha256"],
            )
            for item in raw.get("audit_trail", [])
        ]
        self._processed_requests = set(raw.get("processed_request_ids", []))

    def commit_atomic(
        self, request: DataOwnershipRequest, audit_entry: DataOwnershipAuditEntry
    ) -> None:
        previous = self.snapshot()
        super().commit_atomic(request, audit_entry)
        try:
            self._persist_atomic()
        except Exception:
            self._entities = dict(previous.entities)
            self._audit_trail = list(previous.audit_trail)
            self._processed_requests = set(previous.processed_request_ids)
            raise

    def _persist_atomic(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "entities": [entity.to_dict() for _, entity in sorted(self._entities.items())],
            "audit_trail": [entry.to_dict() for entry in self._audit_trail],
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
