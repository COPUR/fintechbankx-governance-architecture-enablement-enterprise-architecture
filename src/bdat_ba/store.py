"""Atomic, thread-safe, and process-safe traceability storage port and adapters."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import pathlib
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Callable, Iterator, Protocol

from bdat_ba.models import (
    AuditRecord,
    BankingCapability,
    ServiceCatalogEntry,
    TraceabilityConcurrencyError,
    TraceabilityRequest,
    ValidationViolation,
)


@dataclass(frozen=True)
class StoreSnapshot:
    """Immutable point-in-time snapshot used to verify zero state corruption."""

    capabilities: tuple[tuple[str, BankingCapability], ...]
    services: tuple[tuple[str, ServiceCatalogEntry], ...]
    audit_log: tuple[AuditRecord, ...]
    processed_request_ids: frozenset[str]
    version: int = 0


class TraceabilityStore(Protocol):
    """Storage port for atomic capability-to-service traceability persistence."""

    def snapshot(self) -> StoreSnapshot: ...

    def version(self) -> int: ...

    def next_sequence(self) -> int: ...

    def acquire_exclusive(
        self, timeout_seconds: float | None = None, *, card_id: str = "UNKNOWN"
    ) -> contextlib.AbstractContextManager[None]: ...

    def commit_atomic(
        self,
        request: TraceabilityRequest,
        audit_record: AuditRecord,
        timeout_seconds: float | None = None,
    ) -> None: ...

    def execute_atomic(
        self,
        request: TraceabilityRequest,
        build_audit: Callable[[int, int], AuditRecord],
        timeout_seconds: float | None = None,
    ) -> AuditRecord: ...

    def get_capability(self, capability_id: str) -> BankingCapability | None: ...

    def get_service(self, service_id: str) -> ServiceCatalogEntry | None: ...

    def audit_records(self) -> tuple[AuditRecord, ...]: ...


class AtomicTraceabilityStore:
    """In-memory copy-on-write store guaranteeing linearizable, atomic concurrent commits."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._capabilities: dict[str, BankingCapability] = {}
        self._services: dict[str, ServiceCatalogEntry] = {}
        self._audit_log: list[AuditRecord] = []
        self._processed_requests: set[str] = set()
        self._version: int = 0

    @contextlib.contextmanager
    def acquire_exclusive(
        self, timeout_seconds: float | None = None, *, card_id: str = "UNKNOWN"
    ) -> Iterator[None]:
        """Acquire exclusive store lock with optional bounded timeout."""
        acquired = (
            self._lock.acquire()
            if timeout_seconds is None
            else self._lock.acquire(timeout=timeout_seconds)
        )
        if not acquired:
            raise TraceabilityConcurrencyError(
                card_id=card_id,
                violations=(
                    ValidationViolation(
                        code="CONCURRENCY_LOCK_TIMEOUT",
                        field="store_lock",
                        message=(
                            f"Failed to acquire exclusive catalog lock within "
                            f"{timeout_seconds:.3f}s."
                        ),
                    ),
                ),
            )
        try:
            yield
        finally:
            self._lock.release()

    def snapshot(self) -> StoreSnapshot:
        with self._lock:
            return StoreSnapshot(
                capabilities=tuple(sorted(self._capabilities.items())),
                services=tuple(sorted(self._services.items())),
                audit_log=tuple(self._audit_log),
                processed_request_ids=frozenset(self._processed_requests),
                version=self._version,
            )

    def version(self) -> int:
        with self._lock:
            return self._version

    def next_sequence(self) -> int:
        with self._lock:
            return len(self._audit_log) + 1

    def _before_swap_hook(self) -> None:
        """Extension hook invoked after staging and before swapping committed state."""

    def _validate_concurrency_preconditions(self, request: TraceabilityRequest) -> None:
        if request.request_id in self._processed_requests:
            raise TraceabilityConcurrencyError(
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
        if request.expected_version is not None and request.expected_version != self._version:
            raise TraceabilityConcurrencyError(
                card_id=request.card_id,
                violations=(
                    ValidationViolation(
                        code="CONCURRENT_MODIFICATION_CONFLICT",
                        field="expected_version",
                        message=(
                            f"Expected catalog version {request.expected_version}, "
                            f"but current version is {self._version}."
                        ),
                        entity_id=request.request_id,
                    ),
                ),
            )

    def commit_atomic(
        self,
        request: TraceabilityRequest,
        audit_record: AuditRecord,
        timeout_seconds: float | None = None,
    ) -> None:
        with self.acquire_exclusive(timeout_seconds=timeout_seconds, card_id=request.card_id):
            self._validate_concurrency_preconditions(request)

            staged_services = dict(self._services)
            for svc in request.services:
                staged_services[svc.service_id] = svc

            staged_capabilities = dict(self._capabilities)
            for cap in request.capabilities:
                staged_capabilities[cap.capability_id] = cap

            staged_audit = list(self._audit_log)
            staged_audit.append(audit_record)

            staged_requests = set(self._processed_requests)
            staged_requests.add(request.request_id)

            self._before_swap_hook()

            self._services = staged_services
            self._capabilities = staged_capabilities
            self._audit_log = staged_audit
            self._processed_requests = staged_requests
            self._version += 1

    def execute_atomic(
        self,
        request: TraceabilityRequest,
        build_audit: Callable[[int, int], AuditRecord],
        timeout_seconds: float | None = None,
    ) -> AuditRecord:
        with self.acquire_exclusive(timeout_seconds=timeout_seconds, card_id=request.card_id):
            self._validate_concurrency_preconditions(request)
            sequence = len(self._audit_log) + 1
            next_version = self._version + 1
            audit_record = build_audit(sequence, next_version)
            self.commit_atomic(request, audit_record, timeout_seconds=timeout_seconds)
            return audit_record

    def get_capability(self, capability_id: str) -> BankingCapability | None:
        with self._lock:
            return self._capabilities.get(capability_id)

    def get_service(self, service_id: str) -> ServiceCatalogEntry | None:
        with self._lock:
            return self._services.get(service_id)

    def audit_records(self) -> tuple[AuditRecord, ...]:
        with self._lock:
            return tuple(self._audit_log)


class FileBackedTraceabilityStore(AtomicTraceabilityStore):
    """Crash-safe JSON store using advisory file locking + temp-file + fsync + os.replace."""

    def __init__(self, state_path: pathlib.Path) -> None:
        super().__init__()
        self._state_path = state_path.resolve()
        self._lock_path = self._state_path.with_name(f"{self._state_path.name}.lock")
        self._file_lock_depth = 0
        if self._state_path.is_file():
            self._load()

    @contextlib.contextmanager
    def acquire_exclusive(
        self, timeout_seconds: float | None = None, *, card_id: str = "UNKNOWN"
    ) -> Iterator[None]:
        deadline = None if timeout_seconds is None else time.monotonic() + timeout_seconds
        with super().acquire_exclusive(timeout_seconds=timeout_seconds, card_id=card_id):
            if self._file_lock_depth > 0:
                self._file_lock_depth += 1
                try:
                    yield
                finally:
                    self._file_lock_depth -= 1
                return

            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            lock_fd = os.open(str(self._lock_path), os.O_CREAT | os.O_RDWR, 0o600)
            locked = False
            try:
                while True:
                    try:
                        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                        break
                    except BlockingIOError:
                        if deadline is not None and time.monotonic() >= deadline:
                            raise TraceabilityConcurrencyError(
                                card_id=card_id,
                                violations=(
                                    ValidationViolation(
                                        code="CONCURRENCY_LOCK_TIMEOUT",
                                        field="store_lock",
                                        message=(
                                            f"Failed to acquire file lock within "
                                            f"{timeout_seconds:.3f}s."
                                        ),
                                    ),
                                ),
                            ) from None
                        time.sleep(0.005)
                self._file_lock_depth = 1
                yield
            finally:
                if locked:
                    self._file_lock_depth = 0
                    fcntl.flock(lock_fd, fcntl.LOCK_UN)
                os.close(lock_fd)

    def _load(self) -> None:
        raw = json.loads(self._state_path.read_text(encoding="utf-8"))
        self._services = {
            item["service_id"]: ServiceCatalogEntry(**item) for item in raw.get("services", [])
        }
        self._capabilities = {
            item["capability_id"]: BankingCapability(
                capability_id=item["capability_id"],
                name=item["name"],
                bdat_layer=item["bdat_layer"],
                owner=item["owner"],
                supporting_service_ids=tuple(item["supporting_service_ids"]),
                criticality=item.get("criticality", "tier-1"),
            )
            for item in raw.get("capabilities", [])
        }
        self._audit_log = [AuditRecord(**item) for item in raw.get("audit_log", [])]
        self._processed_requests = set(raw.get("processed_request_ids", []))
        self._version = int(raw.get("version", len(self._audit_log)))

    def execute_atomic(
        self,
        request: TraceabilityRequest,
        build_audit: Callable[[int, int], AuditRecord],
        timeout_seconds: float | None = None,
    ) -> AuditRecord:
        with self.acquire_exclusive(timeout_seconds=timeout_seconds, card_id=request.card_id):
            if self._state_path.is_file():
                self._load()
            return super().execute_atomic(request, build_audit, timeout_seconds=timeout_seconds)

    def commit_atomic(
        self,
        request: TraceabilityRequest,
        audit_record: AuditRecord,
        timeout_seconds: float | None = None,
    ) -> None:
        with self.acquire_exclusive(timeout_seconds=timeout_seconds, card_id=request.card_id):
            if self._state_path.is_file():
                self._load()
            previous = self.snapshot()
            super().commit_atomic(request, audit_record, timeout_seconds=timeout_seconds)
            try:
                self._persist_atomic()
            except Exception:
                self._services = dict(previous.services)
                self._capabilities = dict(previous.capabilities)
                self._audit_log = list(previous.audit_log)
                self._processed_requests = set(previous.processed_request_ids)
                self._version = previous.version
                raise

    def _persist_atomic(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": self._version,
            "services": [svc.to_dict() for _, svc in sorted(self._services.items())],
            "capabilities": [cap.to_dict() for _, cap in sorted(self._capabilities.items())],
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
