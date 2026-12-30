"""Atomic storage port and copy-on-write adapters for BDAT-BA business data ownership."""
from __future__ import annotations

import json
import os
import pathlib
import tempfile
from dataclasses import dataclass
from typing import Protocol

from bdat_ba.models import ServiceCatalogEntry, ValidationViolation
from bdat_ba.ownership_models import (
    BusinessEntityOwnership,
    DataOwnershipAuditRecord,
    DataOwnershipConflict,
    DataOwnershipRequest,
    DataOwnershipValidationError,
)


@dataclass(frozen=True)
class OwnershipStoreSnapshot:
    """Immutable point-in-time snapshot used to verify zero state corruption."""

    entities: tuple[tuple[str, BusinessEntityOwnership], ...]
    services: tuple[tuple[str, ServiceCatalogEntry], ...]
    audit_log: tuple[DataOwnershipAuditRecord, ...]
    processed_request_ids: frozenset[str]


class DataOwnershipStore(Protocol):
    """Storage port for atomic business entity and data ownership persistence."""

    def snapshot(self) -> OwnershipStoreSnapshot: ...

    def next_sequence(self) -> int: ...

    def find_conflicts(
        self, request: DataOwnershipRequest
    ) -> tuple[tuple[ValidationViolation, ...], tuple[DataOwnershipConflict, ...]]: ...

    def commit_atomic(
        self, request: DataOwnershipRequest, audit_record: DataOwnershipAuditRecord
    ) -> None: ...

    def get_entity(self, entity_id: str) -> BusinessEntityOwnership | None: ...

    def get_service(self, service_id: str) -> ServiceCatalogEntry | None: ...

    def audit_records(self) -> tuple[DataOwnershipAuditRecord, ...]: ...


class AtomicDataOwnershipStore:
    """In-memory copy-on-write store guaranteeing all-or-nothing atomic commits."""

    def __init__(self) -> None:
        self._entities: dict[str, BusinessEntityOwnership] = {}
        self._services: dict[str, ServiceCatalogEntry] = {}
        self._audit_log: list[DataOwnershipAuditRecord] = []
        self._processed_requests: set[str] = set()

    def snapshot(self) -> OwnershipStoreSnapshot:
        return OwnershipStoreSnapshot(
            entities=tuple(sorted(self._entities.items())),
            services=tuple(sorted(self._services.items())),
            audit_log=tuple(self._audit_log),
            processed_request_ids=frozenset(self._processed_requests),
        )

    def next_sequence(self) -> int:
        return len(self._audit_log) + 1

    def _before_swap_hook(self) -> None:
        """Extension hook invoked after staging and before swapping committed state."""

    def find_conflicts(
        self, request: DataOwnershipRequest
    ) -> tuple[tuple[ValidationViolation, ...], tuple[DataOwnershipConflict, ...]]:
        """Detect cross-request ownership or idempotency conflicts against committed state."""
        violations: list[ValidationViolation] = []
        conflicts: list[DataOwnershipConflict] = []

        if request.request_id in self._processed_requests:
            violations.append(
                ValidationViolation(
                    code="DUPLICATE_REQUEST_ID",
                    field="request_id",
                    message=f"Request '{request.request_id}' has already been recorded.",
                    entity_id=request.request_id,
                )
            )

        existing_stores: dict[str, tuple[str, str]] = {
            ent.data_store: (ent.owning_service_id, ent.entity_id)
            for ent in self._entities.values()
        }

        for idx, ent in enumerate(request.business_entities):
            prefix = f"business_entities[{idx}]"
            committed = self._entities.get(ent.entity_id)
            if committed is not None and (
                committed.owning_service_id != ent.owning_service_id
                or committed.data_owner.lower() != ent.data_owner.lower()
            ):
                conflict_svcs = tuple(sorted({committed.owning_service_id, ent.owning_service_id}))
                violations.append(
                    ValidationViolation(
                        code="CONFLICTING_ENTITY_OWNERSHIP",
                        field=f"{prefix}.owning_service_id",
                        message=(
                            f"Business entity '{ent.entity_id}' is already owned by "
                            f"'{committed.owning_service_id}' ({committed.data_owner})."
                        ),
                        entity_id=ent.entity_id,
                    )
                )
                conflicts.append(
                    DataOwnershipConflict(
                        conflict_type="CONFLICTING_ENTITY_OWNERSHIP",
                        entity_id=ent.entity_id,
                        reason=(
                            f"Entity '{ent.entity_id}' is already owned by "
                            f"'{committed.owning_service_id}' and cannot be reassigned to "
                            f"'{ent.owning_service_id}'."
                        ),
                        conflicting_services=conflict_svcs,
                        data_store=ent.data_store,
                    )
                )

            existing_store = existing_stores.get(ent.data_store)
            if existing_store is not None and existing_store[0] != ent.owning_service_id:
                owner_svc, owner_entity = existing_store
                conflict_svcs = tuple(sorted({owner_svc, ent.owning_service_id}))
                violations.append(
                    ValidationViolation(
                        code="CONFLICTING_DATA_STORE_OWNERSHIP",
                        field=f"{prefix}.data_store",
                        message=(
                            f"Data store '{ent.data_store}' is already owned by service "
                            f"'{owner_svc}' (entity '{owner_entity}')."
                        ),
                        entity_id=ent.entity_id,
                    )
                )
                conflicts.append(
                    DataOwnershipConflict(
                        conflict_type="CONFLICTING_DATA_STORE_OWNERSHIP",
                        entity_id=ent.entity_id,
                        reason=(
                            f"Data store '{ent.data_store}' is owned by '{owner_svc}' and "
                            f"cannot be claimed by '{ent.owning_service_id}'."
                        ),
                        conflicting_services=conflict_svcs,
                        data_store=ent.data_store,
                    )
                )

        return tuple(violations), tuple(conflicts)

    def commit_atomic(
        self, request: DataOwnershipRequest, audit_record: DataOwnershipAuditRecord
    ) -> None:
        violations, conflicts = self.find_conflicts(request)
        if violations or conflicts:
            raise DataOwnershipValidationError(
                card_id=request.card_id,
                violations=violations,
                conflicts=conflicts,
            )

        staged_services = dict(self._services)
        for svc in request.services:
            staged_services[svc.service_id] = svc

        staged_entities = dict(self._entities)
        for ent in request.business_entities:
            staged_entities[ent.entity_id] = ent

        staged_audit = list(self._audit_log)
        staged_audit.append(audit_record)

        staged_requests = set(self._processed_requests)
        staged_requests.add(request.request_id)

        self._before_swap_hook()

        self._services = staged_services
        self._entities = staged_entities
        self._audit_log = staged_audit
        self._processed_requests = staged_requests

    def get_entity(self, entity_id: str) -> BusinessEntityOwnership | None:
        return self._entities.get(entity_id)

    def get_service(self, service_id: str) -> ServiceCatalogEntry | None:
        return self._services.get(service_id)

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
        self._services = {
            item["service_id"]: ServiceCatalogEntry(**item) for item in raw.get("services", [])
        }
        self._entities = {
            item["entity_id"]: BusinessEntityOwnership(**item)
            for item in raw.get("business_entities", [])
        }
        self._audit_log = [DataOwnershipAuditRecord(**item) for item in raw.get("audit_log", [])]
        self._processed_requests = set(raw.get("processed_request_ids", []))

    def commit_atomic(
        self, request: DataOwnershipRequest, audit_record: DataOwnershipAuditRecord
    ) -> None:
        previous = self.snapshot()
        super().commit_atomic(request, audit_record)
        try:
            self._persist_atomic()
        except Exception:
            self._services = dict(previous.services)
            self._entities = dict(previous.entities)
            self._audit_log = list(previous.audit_log)
            self._processed_requests = set(previous.processed_request_ids)
            raise

    def _persist_atomic(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "services": [svc.to_dict() for _, svc in sorted(self._services.items())],
            "business_entities": [ent.to_dict() for _, ent in sorted(self._entities.items())],
            "audit_log": [rec.to_dict() for rec in self._audit_log],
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
