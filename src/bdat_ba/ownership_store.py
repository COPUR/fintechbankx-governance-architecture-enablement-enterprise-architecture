"""Thread-safe and process-safe atomic storage for BDAT-BA business entity data ownership."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import pathlib
import tempfile
import threading
import time
from dataclasses import dataclass, replace
from typing import Callable, Iterator, Protocol

from bdat_ba.models import ValidationViolation
from bdat_ba.ownership_models import (
    BusinessEntityOwnership,
    DataOwnershipRequest,
    OwnershipAuditRecord,
    OwnershipConflictError,
)

AuditRecordBuilder = Callable[[int, dict[str, int]], OwnershipAuditRecord]


@dataclass(frozen=True)
class OwnershipStoreSnapshot:
    """Immutable point-in-time snapshot proving zero state corruption under concurrency."""

    entities: tuple[tuple[str, BusinessEntityOwnership], ...]
    schema_owners: tuple[tuple[tuple[str, str], str], ...]
    audit_log: tuple[OwnershipAuditRecord, ...]
    processed_request_ids: frozenset[str]


class OwnershipStore(Protocol):
    """Storage port for linearizable, optimistic-locked business entity data ownership."""

    def snapshot(self) -> OwnershipStoreSnapshot: ...

    def commit_atomic(
        self,
        request: DataOwnershipRequest,
        build_audit_record: AuditRecordBuilder,
        *,
        lock_timeout_seconds: float = 5.0,
    ) -> tuple[OwnershipAuditRecord, dict[str, int]]: ...

    def get_entity(self, entity_id: str) -> BusinessEntityOwnership | None: ...

    def get_schema_owner(self, data_store: str, schema_name: str) -> str | None: ...

    def audit_records(self) -> tuple[OwnershipAuditRecord, ...]: ...


class ConcurrentOwnershipStore:
    """Thread-safe copy-on-write store enforcing optimistic locking and single-owner schemas."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entities: dict[str, BusinessEntityOwnership] = {}
        self._schema_owners: dict[tuple[str, str], str] = {}
        self._audit_log: list[OwnershipAuditRecord] = []
        self._processed_requests: set[str] = set()

    @contextlib.contextmanager
    def acquire_write_lock(self, timeout: float = 5.0) -> Iterator[None]:
        """Acquire the write lock with bounded timeout; raises TimeoutError on contention."""
        acquired = self._lock.acquire(timeout=timeout)
        if not acquired:
            raise TimeoutError(f"Failed to acquire ownership write lock within {timeout:.3f}s")
        try:
            yield
        finally:
            self._lock.release()

    def _snapshot_unlocked(self) -> OwnershipStoreSnapshot:
        return OwnershipStoreSnapshot(
            entities=tuple(sorted(self._entities.items())),
            schema_owners=tuple(sorted(self._schema_owners.items())),
            audit_log=tuple(self._audit_log),
            processed_request_ids=frozenset(self._processed_requests),
        )

    def snapshot(self) -> OwnershipStoreSnapshot:
        with self._lock:
            return self._snapshot_unlocked()

    def _before_swap_hook(self) -> None:
        """Extension hook invoked after staging and before swapping committed state."""

    def _commit_unlocked(
        self,
        request: DataOwnershipRequest,
        build_audit_record: AuditRecordBuilder,
    ) -> tuple[OwnershipAuditRecord, dict[str, int]]:
        if request.request_id in self._processed_requests:
            raise OwnershipConflictError(
                card_id=request.card_id,
                conflict_code="DUPLICATE_REQUEST_ID",
                violations=(
                    ValidationViolation(
                        code="DUPLICATE_REQUEST_ID",
                        field="request_id",
                        message=f"Request '{request.request_id}' has already been committed.",
                        entity_id=request.request_id,
                    ),
                ),
            )

        staged_entities = dict(self._entities)
        staged_schema_owners = dict(self._schema_owners)
        committed_versions: dict[str, int] = {}

        for entity in request.entities:
            existing = staged_entities.get(entity.entity_id)
            if existing is None:
                if entity.expected_version != 0:
                    raise OwnershipConflictError(
                        card_id=request.card_id,
                        conflict_code="OPTIMISTIC_LOCK_CONFLICT",
                        violations=(
                            ValidationViolation(
                                code="OPTIMISTIC_LOCK_CONFLICT",
                                field="entities.expected_version",
                                message=(
                                    f"Entity '{entity.entity_id}' does not exist yet; "
                                    f"expected_version must be 0, got {entity.expected_version}."
                                ),
                                entity_id=entity.entity_id,
                            ),
                        ),
                    )
                next_version = 1
            else:
                if entity.expected_version != existing.version:
                    raise OwnershipConflictError(
                        card_id=request.card_id,
                        conflict_code="OPTIMISTIC_LOCK_CONFLICT",
                        violations=(
                            ValidationViolation(
                                code="OPTIMISTIC_LOCK_CONFLICT",
                                field="entities.expected_version",
                                message=(
                                    f"Optimistic lock conflict for '{entity.entity_id}': "
                                    f"expected version {entity.expected_version}, "
                                    f"actual version {existing.version}."
                                ),
                                entity_id=entity.entity_id,
                            ),
                        ),
                    )
                next_version = existing.version + 1

            schema_key = (entity.data_store, entity.schema_name)
            current_schema_owner = staged_schema_owners.get(schema_key)
            if (
                current_schema_owner is not None
                and current_schema_owner != entity.owner_service_id
            ):
                raise OwnershipConflictError(
                    card_id=request.card_id,
                    conflict_code="SHARED_DATA_STORE_CONFLICT",
                    violations=(
                        ValidationViolation(
                            code="SHARED_DATA_STORE_CONFLICT",
                            field="entities.schema_name",
                            message=(
                                f"Schema '{entity.data_store}.{entity.schema_name}' is already "
                                f"owned by '{current_schema_owner}' and cannot be claimed by "
                                f"'{entity.owner_service_id}'."
                            ),
                            entity_id=entity.entity_id,
                        ),
                    ),
                )

            staged_schema_owners[schema_key] = entity.owner_service_id
            committed = replace(entity, version=next_version)
            staged_entities[entity.entity_id] = committed
            committed_versions[entity.entity_id] = next_version

        sequence = len(self._audit_log) + 1
        audit_record = build_audit_record(sequence, committed_versions)

        staged_audit = list(self._audit_log)
        staged_audit.append(audit_record)

        staged_requests = set(self._processed_requests)
        staged_requests.add(request.request_id)

        self._before_swap_hook()

        self._entities = staged_entities
        self._schema_owners = staged_schema_owners
        self._audit_log = staged_audit
        self._processed_requests = staged_requests
        return audit_record, committed_versions

    def commit_atomic(
        self,
        request: DataOwnershipRequest,
        build_audit_record: AuditRecordBuilder,
        *,
        lock_timeout_seconds: float = 5.0,
    ) -> tuple[OwnershipAuditRecord, dict[str, int]]:
        acquired = self._lock.acquire(timeout=lock_timeout_seconds)
        if not acquired:
            raise OwnershipConflictError(
                card_id=request.card_id,
                conflict_code="CONCURRENCY_LOCK_TIMEOUT",
                violations=(
                    ValidationViolation(
                        code="CONCURRENCY_LOCK_TIMEOUT",
                        field="store",
                        message=(
                            f"Could not acquire ownership write lock within "
                            f"{lock_timeout_seconds:.3f}s."
                        ),
                        entity_id=request.request_id,
                    ),
                ),
            )
        try:
            return self._commit_unlocked(request, build_audit_record)
        finally:
            self._lock.release()

    def get_entity(self, entity_id: str) -> BusinessEntityOwnership | None:
        with self._lock:
            return self._entities.get(entity_id)

    def get_schema_owner(self, data_store: str, schema_name: str) -> str | None:
        with self._lock:
            return self._schema_owners.get((data_store, schema_name))

    def audit_records(self) -> tuple[OwnershipAuditRecord, ...]:
        with self._lock:
            return tuple(self._audit_log)


class FileBackedOwnershipStore(ConcurrentOwnershipStore):
    """Crash-safe and process-safe JSON ownership store using flock + atomic os.replace."""

    def __init__(self, state_path: pathlib.Path) -> None:
        super().__init__()
        self._state_path = state_path.resolve()
        self._lock_path = self._state_path.with_suffix(self._state_path.suffix + ".lock")
        if self._state_path.is_file():
            self._load_unlocked()

    def _load_unlocked(self) -> None:
        raw = json.loads(self._state_path.read_text(encoding="utf-8"))
        self._entities = {
            item["entity_id"]: BusinessEntityOwnership(**item)
            for item in raw.get("entities", [])
        }
        self._schema_owners = {
            (item["data_store"], item["schema_name"]): item["owner_service_id"]
            for item in raw.get("schema_owners", [])
        }
        self._audit_log = [
            OwnershipAuditRecord(
                audit_id=item["audit_id"],
                sequence=item["sequence"],
                timestamp_utc=item["timestamp_utc"],
                card_id=item["card_id"],
                request_id=item["request_id"],
                choreography_ref=item["choreography_ref"],
                actor_role=item["actor_role"],
                status=item["status"],
                entity_count=item["entity_count"],
                entity_versions=tuple(sorted(item["entity_versions"].items())),
                evidence_sha256=item["evidence_sha256"],
            )
            for item in raw.get("audit_log", [])
        ]
        self._processed_requests = set(raw.get("processed_request_ids", []))

    @contextlib.contextmanager
    def _file_lock(self, timeout: float, card_id: str, request_id: str) -> Iterator[None]:
        self._lock_path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + timeout
        with open(self._lock_path, "a+", encoding="utf-8") as lock_file:  # 12f-allow: optional Factor XII one-off CLI lock file
            while True:
                try:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError as exc:
                    if time.monotonic() >= deadline:
                        raise OwnershipConflictError(
                            card_id=card_id,
                            conflict_code="CONCURRENCY_LOCK_TIMEOUT",
                            violations=(
                                ValidationViolation(
                                    code="CONCURRENCY_LOCK_TIMEOUT",
                                    field="store",
                                    message=f"Timed out acquiring file lock after {timeout:.3f}s.",
                                    entity_id=request_id,
                                ),
                            ),
                        ) from exc
                    time.sleep(0.005)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def commit_atomic(
        self,
        request: DataOwnershipRequest,
        build_audit_record: AuditRecordBuilder,
        *,
        lock_timeout_seconds: float = 5.0,
    ) -> tuple[OwnershipAuditRecord, dict[str, int]]:
        acquired = self._lock.acquire(timeout=lock_timeout_seconds)
        if not acquired:
            raise OwnershipConflictError(
                card_id=request.card_id,
                conflict_code="CONCURRENCY_LOCK_TIMEOUT",
                violations=(
                    ValidationViolation(
                        code="CONCURRENCY_LOCK_TIMEOUT",
                        field="store",
                        message=(
                            f"Could not acquire ownership write lock within "
                            f"{lock_timeout_seconds:.3f}s."
                        ),
                        entity_id=request.request_id,
                    ),
                ),
            )
        try:
            with self._file_lock(lock_timeout_seconds, request.card_id, request.request_id):
                if self._state_path.is_file():
                    self._load_unlocked()
                previous = self._snapshot_unlocked()
                audit_record, committed_versions = self._commit_unlocked(
                    request, build_audit_record
                )
                try:
                    self._persist_atomic_unlocked()
                except Exception:
                    self._entities = dict(previous.entities)
                    self._schema_owners = dict(previous.schema_owners)
                    self._audit_log = list(previous.audit_log)
                    self._processed_requests = set(previous.processed_request_ids)
                    raise
                return audit_record, committed_versions
        finally:
            self._lock.release()

    def _persist_atomic_unlocked(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "entities": [ent.to_dict() for _, ent in sorted(self._entities.items())],
            "schema_owners": [
                {"data_store": ds, "schema_name": sc, "owner_service_id": owner}
                for (ds, sc), owner in sorted(self._schema_owners.items())
            ],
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
