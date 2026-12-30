"""Atomic copy-on-write and file-backed storage for BDAT-BA data ownership and idempotency."""
from __future__ import annotations

import json
import os
import pathlib
import tempfile
from dataclasses import dataclass
from typing import Protocol

from bdat_ba.data_ownership_models import (
    BusinessEntityOwnership,
    DataOwnershipAuditRecord,
    DataOwnershipRequest,
    DataOwnershipValidationError,
    IdempotencyEntry,
)
from bdat_ba.models import ValidationViolation


@dataclass(frozen=True)
class DataOwnershipStoreSnapshot:
    """Immutable point-in-time snapshot used to verify zero state corruption."""

    entities: tuple[tuple[str, BusinessEntityOwnership], ...]
    schema_owners: tuple[tuple[str, str], ...]
    audit_log: tuple[DataOwnershipAuditRecord, ...]
    idempotency_entries: tuple[tuple[str, IdempotencyEntry], ...]


class DataOwnershipStore(Protocol):
    """Storage port for atomic business entity data ownership and idempotency persistence."""

    def snapshot(self) -> DataOwnershipStoreSnapshot: ...

    def next_sequence(self) -> int: ...

    def get_idempotency_entry(self, idempotency_key: str) -> IdempotencyEntry | None: ...

    def commit_atomic(
        self,
        request: DataOwnershipRequest,
        payload_sha256: str,
        audit_record: DataOwnershipAuditRecord,
    ) -> None: ...

    def get_entity(self, entity_id: str) -> BusinessEntityOwnership | None: ...

    def get_schema_owner(self, schema_name: str) -> str | None: ...

    def audit_records(self) -> tuple[DataOwnershipAuditRecord, ...]: ...


class AtomicDataOwnershipStore:
    """In-memory copy-on-write store guaranteeing single-owner invariants and atomic commits."""

    def __init__(self) -> None:
        self._entities: dict[str, BusinessEntityOwnership] = {}
        self._schema_owners: dict[str, str] = {}
        self._audit_log: list[DataOwnershipAuditRecord] = []
        self._idempotency_ledger: dict[str, IdempotencyEntry] = {}

    def snapshot(self) -> DataOwnershipStoreSnapshot:
        return DataOwnershipStoreSnapshot(
            entities=tuple(sorted(self._entities.items())),
            schema_owners=tuple(sorted(self._schema_owners.items())),
            audit_log=tuple(self._audit_log),
            idempotency_entries=tuple(sorted(self._idempotency_ledger.items())),
        )

    def next_sequence(self) -> int:
        return len(self._audit_log) + 1

    def get_idempotency_entry(self, idempotency_key: str) -> IdempotencyEntry | None:
        return self._idempotency_ledger.get(idempotency_key)

    def _before_swap_hook(self) -> None:
        """Extension hook invoked after staging and before swapping committed state."""

    def commit_atomic(
        self,
        request: DataOwnershipRequest,
        payload_sha256: str,
        audit_record: DataOwnershipAuditRecord,
    ) -> None:
        existing = self._idempotency_ledger.get(request.idempotency_key)
        if existing is not None:
            raise DataOwnershipValidationError(
                card_id=request.card_id,
                violations=(
                    ValidationViolation(
                        code="IDEMPOTENCY_KEY_CONFLICT",
                        field="idempotency_key",
                        message=(
                            f"Idempotency key '{request.idempotency_key}' is already committed."
                        ),
                        entity_id=request.idempotency_key,
                    ),
                ),
            )

        staged_entities = dict(self._entities)
        staged_schema_owners = dict(self._schema_owners)

        for entity in request.entities:
            current_owner = staged_schema_owners.get(entity.schema_name)
            if current_owner is not None and current_owner != entity.owning_service_id:
                raise DataOwnershipValidationError(
                    card_id=request.card_id,
                    violations=(
                        ValidationViolation(
                            code="SHARED_SCHEMA_OWNERSHIP_CONFLICT",
                            field="schema_name",
                            message=(
                                f"Schema '{entity.schema_name}' is already owned by "
                                f"'{current_owner}' and cannot be claimed by "
                                f"'{entity.owning_service_id}'."
                            ),
                            entity_id=entity.entity_id,
                        ),
                    ),
                )
            staged_entities[entity.entity_id] = entity
            staged_schema_owners[entity.schema_name] = entity.owning_service_id

        staged_audit = list(self._audit_log)
        staged_audit.append(audit_record)

        staged_ledger = dict(self._idempotency_ledger)
        staged_ledger[request.idempotency_key] = IdempotencyEntry(
            idempotency_key=request.idempotency_key,
            payload_sha256=payload_sha256,
            entities_recorded=len(request.entities),
            audit_record=audit_record,
        )

        self._before_swap_hook()

        self._entities = staged_entities
        self._schema_owners = staged_schema_owners
        self._audit_log = staged_audit
        self._idempotency_ledger = staged_ledger

    def get_entity(self, entity_id: str) -> BusinessEntityOwnership | None:
        return self._entities.get(entity_id)

    def get_schema_owner(self, schema_name: str) -> str | None:
        return self._schema_owners.get(schema_name)

    def audit_records(self) -> tuple[DataOwnershipAuditRecord, ...]:
        return tuple(self._audit_log)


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
        self._schema_owners = dict(raw.get("schema_owners", {}))
        self._audit_log = [
            DataOwnershipAuditRecord(**item) for item in raw.get("audit_log", [])
        ]
        self._idempotency_ledger = {
            item["idempotency_key"]: IdempotencyEntry(
                idempotency_key=item["idempotency_key"],
                payload_sha256=item["payload_sha256"],
                entities_recorded=item["entities_recorded"],
                audit_record=DataOwnershipAuditRecord(**item["audit_record"]),
            )
            for item in raw.get("idempotency_ledger", [])
        }

    def commit_atomic(
        self,
        request: DataOwnershipRequest,
        payload_sha256: str,
        audit_record: DataOwnershipAuditRecord,
    ) -> None:
        previous = self.snapshot()
        super().commit_atomic(request, payload_sha256, audit_record)
        try:
            self._persist_atomic()
        except Exception:
            self._entities = dict(previous.entities)
            self._schema_owners = dict(previous.schema_owners)
            self._audit_log = list(previous.audit_log)
            self._idempotency_ledger = dict(previous.idempotency_entries)
            raise

    def _persist_atomic(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "entities": [ent.to_dict() for _, ent in sorted(self._entities.items())],
            "schema_owners": dict(sorted(self._schema_owners.items())),
            "audit_log": [rec.to_dict() for rec in self._audit_log],
            "idempotency_ledger": [
                entry.to_dict() for _, entry in sorted(self._idempotency_ledger.items())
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
