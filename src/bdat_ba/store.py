"""Atomic traceability storage port and copy-on-write adapters."""
from __future__ import annotations

import json
import os
import pathlib
import tempfile
from dataclasses import dataclass
from typing import Protocol

from bdat_ba.audit import (
    GENESIS_HASH,
    AuditTrailVerificationError,
    compute_state_digest,
    verify_audit_chain,
)
from bdat_ba.models import (
    AuditRecord,
    BankingCapability,
    ServiceCatalogEntry,
    TraceabilityRequest,
    TraceabilityValidationError,
    ValidationViolation,
)


@dataclass(frozen=True)
class StoreSnapshot:
    """Immutable point-in-time snapshot used to verify zero state corruption."""

    capabilities: tuple[tuple[str, BankingCapability], ...]
    services: tuple[tuple[str, ServiceCatalogEntry], ...]
    audit_log: tuple[AuditRecord, ...]
    processed_request_ids: frozenset[str]


class TraceabilityStore(Protocol):
    """Storage port for atomic capability-to-service traceability persistence."""

    def snapshot(self) -> StoreSnapshot: ...

    def next_sequence(self) -> int: ...

    def head_hash(self) -> str: ...

    def state_digest(self) -> str: ...

    def commit_atomic(self, request: TraceabilityRequest, audit_record: AuditRecord) -> None: ...

    def get_capability(self, capability_id: str) -> BankingCapability | None: ...

    def get_service(self, service_id: str) -> ServiceCatalogEntry | None: ...

    def get_audit_by_request_id(self, request_id: str) -> AuditRecord | None: ...

    def audit_records(self) -> tuple[AuditRecord, ...]: ...


class AtomicTraceabilityStore:
    """In-memory copy-on-write store guaranteeing all-or-nothing atomic commits."""

    def __init__(self) -> None:
        self._capabilities: dict[str, BankingCapability] = {}
        self._services: dict[str, ServiceCatalogEntry] = {}
        self._audit_log: list[AuditRecord] = []
        self._processed_requests: set[str] = set()
        self._audit_by_request_id: dict[str, AuditRecord] = {}

    def snapshot(self) -> StoreSnapshot:
        return StoreSnapshot(
            capabilities=tuple(sorted(self._capabilities.items())),
            services=tuple(sorted(self._services.items())),
            audit_log=tuple(self._audit_log),
            processed_request_ids=frozenset(self._processed_requests),
        )

    def next_sequence(self) -> int:
        return len(self._audit_log) + 1

    def head_hash(self) -> str:
        if not self._audit_log:
            return GENESIS_HASH
        return self._audit_log[-1].entry_hash

    def state_digest(self) -> str:
        return compute_state_digest(self._capabilities, self._services)

    def _before_swap_hook(self) -> None:
        """Extension hook invoked after staging and before swapping committed state."""

    def commit_atomic(self, request: TraceabilityRequest, audit_record: AuditRecord) -> None:
        if request.request_id in self._processed_requests:
            raise TraceabilityValidationError(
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

        staged_audit_index = dict(self._audit_by_request_id)
        staged_audit_index[request.request_id] = audit_record

        self._before_swap_hook()

        self._services = staged_services
        self._capabilities = staged_capabilities
        self._audit_log = staged_audit
        self._processed_requests = staged_requests
        self._audit_by_request_id = staged_audit_index

    def get_capability(self, capability_id: str) -> BankingCapability | None:
        return self._capabilities.get(capability_id)

    def get_service(self, service_id: str) -> ServiceCatalogEntry | None:
        return self._services.get(service_id)

    def get_audit_by_request_id(self, request_id: str) -> AuditRecord | None:
        return self._audit_by_request_id.get(request_id)

    def audit_records(self) -> tuple[AuditRecord, ...]:
        return tuple(self._audit_log)


class FileBackedTraceabilityStore(AtomicTraceabilityStore):
    """Crash-safe JSON store using temp-file write + fsync + atomic os.replace."""

    def __init__(self, state_path: pathlib.Path, *, verify_on_load: bool = True) -> None:
        super().__init__()
        self._state_path = state_path.resolve()
        self._verify_on_load = verify_on_load
        if self._state_path.is_file():
            self._load()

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
        loaded_audit: list[AuditRecord] = []
        for item in raw.get("audit_log", []):
            record_data = dict(item)
            if "capability_ids" in record_data:
                record_data["capability_ids"] = tuple(record_data["capability_ids"])
            if "service_ids" in record_data:
                record_data["service_ids"] = tuple(record_data["service_ids"])
            loaded_audit.append(AuditRecord(**record_data))
        self._audit_log = loaded_audit
        self._processed_requests = set(raw.get("processed_request_ids", []))
        self._audit_by_request_id = {rec.request_id: rec for rec in self._audit_log}
        if self._verify_on_load and self._audit_log:
            verification = verify_audit_chain(self._audit_log)
            if not verification.valid:
                raise AuditTrailVerificationError(verification.violations)

    def commit_atomic(self, request: TraceabilityRequest, audit_record: AuditRecord) -> None:
        previous = self.snapshot()
        previous_index = dict(self._audit_by_request_id)
        super().commit_atomic(request, audit_record)
        try:
            self._persist_atomic()
        except Exception:
            self._services = dict(previous.services)
            self._capabilities = dict(previous.capabilities)
            self._audit_log = list(previous.audit_log)
            self._processed_requests = set(previous.processed_request_ids)
            self._audit_by_request_id = previous_index
            raise

    def _persist_atomic(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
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
