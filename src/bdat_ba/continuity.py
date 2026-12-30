"""Fail-closed service continuity requirements catalog validation, atomic store, and service."""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import sys
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Protocol, TextIO

from bdat_ba.config import TraceabilityConfig
from bdat_ba.models import ALLOWED_CRITICALITY, ValidationViolation
from bdat_ba.validation import (
    CARD_ID_RE,
    ENTITY_ID_RE,
    OWNER_ROLE_RE,
    _check_policy_text,
    _require_string,
    validate_choreography_ref,
)

ALLOWED_FAILOVER_MODES = frozenset(
    {"active-active", "active-passive", "warm-standby", "cold-standby", "backup-restore"}
)
REGION_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)+$")
ALLOWED_CONTINUITY_TOP_LEVEL_KEYS = frozenset(
    {"request_id", "card_id", "choreography_ref", "actor_role", "requirements"}
)

TIER_CONTINUITY_POLICY: dict[str, dict[str, Any]] = {
    "tier-0": {
        "max_rto": 15,
        "max_rpo": 5,
        "max_dr_cadence": 90,
        "min_regions": 2,
        "allowed_failover": frozenset({"active-active", "active-passive"}),
    },
    "tier-1": {
        "max_rto": 60,
        "max_rpo": 15,
        "max_dr_cadence": 180,
        "min_regions": 2,
        "allowed_failover": frozenset({"active-active", "active-passive", "warm-standby"}),
    },
    "tier-2": {
        "max_rto": 240,
        "max_rpo": 60,
        "max_dr_cadence": 365,
        "min_regions": 1,
        "allowed_failover": ALLOWED_FAILOVER_MODES,
    },
    "tier-3": {
        "max_rto": 1440,
        "max_rpo": 1440,
        "max_dr_cadence": 365,
        "min_regions": 1,
        "allowed_failover": ALLOWED_FAILOVER_MODES,
    },
}


@dataclass(frozen=True)
class ContinuityGap:
    """Explicit continuity catalog gap reported when mandatory resilience evidence is missing."""

    gap_type: str
    requirement_id: str
    reason: str
    missing_attribute: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ServiceContinuityRequirement:
    """Validated banking service continuity requirement entry."""

    requirement_id: str
    service_id: str
    capability_id: str
    service_name: str
    owner: str
    criticality: str
    rto_minutes: int
    rpo_minutes: int
    mtpd_minutes: int
    failover_mode: str
    dr_test_cadence_days: int
    runbook_ref: str
    backup_regions: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["backup_regions"] = list(self.backup_regions)
        return data


@dataclass(frozen=True)
class ContinuityCatalogRequest:
    """Validated banking service continuity catalog registration request."""

    request_id: str
    card_id: str
    choreography_ref: str
    actor_role: str
    requirements: tuple[ServiceContinuityRequirement, ...]


@dataclass(frozen=True)
class ContinuityAuditRecord:
    """Immutable auditable outcome record for an atomic continuity catalog commit."""

    audit_id: str
    sequence: int
    timestamp_utc: str
    card_id: str
    request_id: str
    choreography_ref: str
    actor_role: str
    status: str
    requirement_count: int
    evidence_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ContinuityOutcome:
    """Structured result returned when a valid continuity catalog request commits atomically."""

    status: str
    card_id: str
    request_id: str
    choreography_ref: str
    requirements_recorded: int
    audit_record: ContinuityAuditRecord

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "card_id": self.card_id,
            "request_id": self.request_id,
            "choreography_ref": self.choreography_ref,
            "requirements_recorded": self.requirements_recorded,
            "audit_record": self.audit_record.to_dict(),
        }


class ContinuityValidationError(ValueError):
    """Fail-closed domain error raised when continuity catalog validation fails."""

    def __init__(
        self,
        card_id: str,
        violations: tuple[ValidationViolation, ...],
        gaps: tuple[ContinuityGap, ...] = (),
    ) -> None:
        self.card_id = card_id
        self.violations = violations
        self.gaps = gaps
        summary = "; ".join(f"{v.code}({v.field}): {v.message}" for v in violations)
        super().__init__(f"Continuity validation rejected for {card_id}: {summary}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "REJECTED",
            "card_id": self.card_id,
            "violations": [v.to_dict() for v in self.violations],
            "gaps": [g.to_dict() for g in self.gaps],
        }


def _require_non_negative_int(
    container: dict[str, Any],
    key: str,
    field: str,
    minimum: int,
    violations: list[ValidationViolation],
    entity_id: str | None = None,
) -> int | None:
    if key not in container or container[key] is None:
        violations.append(
            ValidationViolation(
                code="MISSING_FIELD",
                field=field,
                message=f"Required integer field '{key}' is missing.",
                entity_id=entity_id,
            )
        )
        return None
    raw = container[key]
    if isinstance(raw, bool) or not isinstance(raw, int):
        violations.append(
            ValidationViolation(
                code="INVALID_TYPE",
                field=field,
                message=f"Field '{key}' must be an integer.",
                entity_id=entity_id,
            )
        )
        return None
    if raw < minimum:
        violations.append(
            ValidationViolation(
                code="INVALID_METRIC_VALUE",
                field=field,
                message=f"Field '{key}' must be >= {minimum}, got {raw}.",
                entity_id=entity_id,
            )
        )
        return None
    return raw


def _validate_runbook_ref(
    raw_ref: str,
    field: str,
    repo_root: pathlib.Path,
    violations: list[ValidationViolation],
    entity_id: str | None = None,
) -> str | None:
    if raw_ref.startswith("/") or "\\" in raw_ref or ".." in pathlib.PurePosixPath(raw_ref).parts:
        violations.append(
            ValidationViolation(
                code="INVALID_RUNBOOK_REF",
                field=field,
                message="runbook_ref must be a repo-relative POSIX path without traversal.",
                entity_id=entity_id,
            )
        )
        return None
    resolved_root = repo_root.resolve()
    candidate = (resolved_root / raw_ref).resolve()
    try:
        candidate.relative_to(resolved_root)
    except ValueError:
        violations.append(
            ValidationViolation(
                code="INVALID_RUNBOOK_REF",
                field=field,
                message="runbook_ref resolves outside the repository root.",
                entity_id=entity_id,
            )
        )
        return None
    if not candidate.is_file():
        violations.append(
            ValidationViolation(
                code="INVALID_RUNBOOK_REF",
                field=field,
                message=f"Runbook reference file does not exist: {raw_ref}",
                entity_id=entity_id,
            )
        )
        return None
    return raw_ref


def _validate_backup_regions(
    raw_regions: Any,
    prefix: str,
    min_regions: int,
    violations: list[ValidationViolation],
    gaps: list[ContinuityGap],
    entity_id: str | None,
) -> tuple[str, ...]:
    field = f"{prefix}.backup_regions"
    if not isinstance(raw_regions, list):
        violations.append(
            ValidationViolation(
                code="INVALID_TYPE",
                field=field,
                message="Field 'backup_regions' must be a list of region identifiers.",
                entity_id=entity_id,
            )
        )
        return ()

    seen: set[str] = set()
    valid_regions: list[str] = []
    for r_idx, raw_region in enumerate(raw_regions):
        r_field = f"{field}[{r_idx}]"
        if not isinstance(raw_region, str) or not raw_region.strip():
            violations.append(
                ValidationViolation(
                    code="INVALID_TYPE",
                    field=r_field,
                    message="Backup region entry must be a non-blank string.",
                    entity_id=entity_id,
                )
            )
            continue
        clean = raw_region.strip().lower()
        _check_policy_text(clean, r_field, violations, entity_id=entity_id)
        if not REGION_ID_RE.match(clean):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=r_field,
                    message=f"Backup region must be lowercase kebab-case, got {clean!r}",
                    entity_id=entity_id,
                )
            )
            continue
        if clean in seen:
            violations.append(
                ValidationViolation(
                    code="DUPLICATE_BACKUP_REGION",
                    field=r_field,
                    message=f"Duplicate backup region '{clean}'.",
                    entity_id=entity_id,
                )
            )
            continue
        seen.add(clean)
        valid_regions.append(clean)

    if len(valid_regions) < min_regions:
        violations.append(
            ValidationViolation(
                code="INSUFFICIENT_BACKUP_REGIONS",
                field=field,
                message=f"At least {min_regions} distinct backup region(s) required, got {len(valid_regions)}.",
                entity_id=entity_id,
            )
        )
        gaps.append(
            ContinuityGap(
                gap_type="INSUFFICIENT_BACKUP_REGIONS",
                requirement_id=entity_id or prefix,
                reason=f"Service continuity requirement lacks {min_regions} distinct backup region(s).",
                missing_attribute="backup_regions",
            )
        )
    return tuple(valid_regions)


def _validate_requirements(
    raw_requirements: Any,
    config: TraceabilityConfig,
    violations: list[ValidationViolation],
    gaps: list[ContinuityGap],
) -> list[ServiceContinuityRequirement]:
    if not isinstance(raw_requirements, list):
        violations.append(
            ValidationViolation(
                code="INVALID_TYPE",
                field="requirements",
                message="Field 'requirements' must be a list of service continuity requirements.",
            )
        )
        return []

    if not raw_requirements:
        violations.append(
            ValidationViolation(
                code="EMPTY_COLLECTION",
                field="requirements",
                message="At least one service continuity requirement is required.",
            )
        )
        return []

    if len(raw_requirements) > config.max_continuity_requirements:
        violations.append(
            ValidationViolation(
                code="COLLECTION_LIMIT_EXCEEDED",
                field="requirements",
                message=(
                    f"Requirement count {len(raw_requirements)} exceeds limit "
                    f"{config.max_continuity_requirements}."
                ),
            )
        )

    parsed: list[ServiceContinuityRequirement] = []
    seen_req_ids: set[str] = set()
    seen_svc_ids: set[str] = set()

    for idx, entry in enumerate(raw_requirements):
        prefix = f"requirements[{idx}]"
        if not isinstance(entry, dict):
            violations.append(
                ValidationViolation(
                    code="INVALID_TYPE",
                    field=prefix,
                    message="Service continuity requirement entry must be an object.",
                )
            )
            continue

        req_id = _require_string(entry, "requirement_id", f"{prefix}.requirement_id", violations)
        if req_id is not None:
            if not ENTITY_ID_RE.match(req_id):
                violations.append(
                    ValidationViolation(
                        code="INVALID_FORMAT",
                        field=f"{prefix}.requirement_id",
                        message=f"Invalid requirement_id format: {req_id!r}",
                        entity_id=req_id,
                    )
                )
            elif req_id in seen_req_ids:
                violations.append(
                    ValidationViolation(
                        code="DUPLICATE_REQUIREMENT_ID",
                        field=f"{prefix}.requirement_id",
                        message=f"Duplicate requirement_id '{req_id}'.",
                        entity_id=req_id,
                    )
                )
            else:
                seen_req_ids.add(req_id)

        service_id = _require_string(
            entry, "service_id", f"{prefix}.service_id", violations, entity_id=req_id
        )
        if service_id is not None:
            if not ENTITY_ID_RE.match(service_id):
                violations.append(
                    ValidationViolation(
                        code="INVALID_FORMAT",
                        field=f"{prefix}.service_id",
                        message=f"Invalid service_id format: {service_id!r}",
                        entity_id=req_id,
                    )
                )
            elif service_id in seen_svc_ids:
                violations.append(
                    ValidationViolation(
                        code="DUPLICATE_SERVICE_ID",
                        field=f"{prefix}.service_id",
                        message=f"Duplicate service_id '{service_id}' in continuity catalog.",
                        entity_id=req_id,
                    )
                )
            else:
                seen_svc_ids.add(service_id)

        capability_id = _require_string(
            entry, "capability_id", f"{prefix}.capability_id", violations, entity_id=req_id
        )
        if capability_id is not None and not ENTITY_ID_RE.match(capability_id):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.capability_id",
                    message=f"Invalid capability_id format: {capability_id!r}",
                    entity_id=req_id,
                )
            )

        service_name = _require_string(
            entry, "service_name", f"{prefix}.service_name", violations, entity_id=req_id
        )

        owner = _require_string(
            entry,
            "owner",
            f"{prefix}.owner",
            violations,
            entity_id=req_id,
            missing_code="MISSING_CONTINUITY_OWNER",
        )
        if owner is None:
            gaps.append(
                ContinuityGap(
                    gap_type="MISSING_CONTINUITY_OWNER",
                    requirement_id=req_id or prefix,
                    reason="Service continuity requirement lacks an accountable owner role.",
                    missing_attribute="owner",
                )
            )
        elif not OWNER_ROLE_RE.match(owner):
            violations.append(
                ValidationViolation(
                    code="INVALID_FORMAT",
                    field=f"{prefix}.owner",
                    message=f"Continuity owner must be an organizational role, got {owner!r}",
                    entity_id=req_id,
                )
            )

        criticality = _require_string(
            entry, "criticality", f"{prefix}.criticality", violations, entity_id=req_id
        )
        policy: dict[str, Any] | None = None
        if criticality is not None:
            criticality = criticality.lower()
            if criticality not in ALLOWED_CRITICALITY:
                violations.append(
                    ValidationViolation(
                        code="INVALID_CRITICALITY",
                        field=f"{prefix}.criticality",
                        message=f"criticality must be one of {sorted(ALLOWED_CRITICALITY)}.",
                        entity_id=req_id,
                    )
                )
            else:
                policy = TIER_CONTINUITY_POLICY[criticality]

        rto = _require_non_negative_int(
            entry, "rto_minutes", f"{prefix}.rto_minutes", 0, violations, entity_id=req_id
        )
        rpo = _require_non_negative_int(
            entry, "rpo_minutes", f"{prefix}.rpo_minutes", 0, violations, entity_id=req_id
        )
        mtpd = _require_non_negative_int(
            entry, "mtpd_minutes", f"{prefix}.mtpd_minutes", 1, violations, entity_id=req_id
        )
        dr_cadence = _require_non_negative_int(
            entry,
            "dr_test_cadence_days",
            f"{prefix}.dr_test_cadence_days",
            1,
            violations,
            entity_id=req_id,
        )

        if rto is not None and mtpd is not None and rto > mtpd:
            violations.append(
                ValidationViolation(
                    code="RTO_EXCEEDS_MTPD",
                    field=f"{prefix}.rto_minutes",
                    message=f"rto_minutes ({rto}) must not exceed mtpd_minutes ({mtpd}).",
                    entity_id=req_id,
                )
            )

        failover_mode = _require_string(
            entry, "failover_mode", f"{prefix}.failover_mode", violations, entity_id=req_id
        )
        if failover_mode is not None:
            failover_mode = failover_mode.lower()
            if failover_mode not in ALLOWED_FAILOVER_MODES:
                violations.append(
                    ValidationViolation(
                        code="INVALID_FAILOVER_MODE",
                        field=f"{prefix}.failover_mode",
                        message=f"failover_mode must be one of {sorted(ALLOWED_FAILOVER_MODES)}.",
                        entity_id=req_id,
                    )
                )

        if policy is not None:
            if rto is not None and rto > policy["max_rto"]:
                violations.append(
                    ValidationViolation(
                        code="RTO_EXCEEDS_TIER_POLICY",
                        field=f"{prefix}.rto_minutes",
                        message=f"rto_minutes ({rto}) exceeds {criticality} limit ({policy['max_rto']}).",
                        entity_id=req_id,
                    )
                )
            if rpo is not None and rpo > policy["max_rpo"]:
                violations.append(
                    ValidationViolation(
                        code="RPO_EXCEEDS_TIER_POLICY",
                        field=f"{prefix}.rpo_minutes",
                        message=f"rpo_minutes ({rpo}) exceeds {criticality} limit ({policy['max_rpo']}).",
                        entity_id=req_id,
                    )
                )
            if dr_cadence is not None and dr_cadence > policy["max_dr_cadence"]:
                violations.append(
                    ValidationViolation(
                        code="DR_CADENCE_EXCEEDS_TIER_POLICY",
                        field=f"{prefix}.dr_test_cadence_days",
                        message=(
                            f"dr_test_cadence_days ({dr_cadence}) exceeds {criticality} "
                            f"limit ({policy['max_dr_cadence']})."
                        ),
                        entity_id=req_id,
                    )
                )
            if (
                failover_mode is not None
                and failover_mode in ALLOWED_FAILOVER_MODES
                and failover_mode not in policy["allowed_failover"]
            ):
                violations.append(
                    ValidationViolation(
                        code="TIER_FAILOVER_POLICY_VIOLATION",
                        field=f"{prefix}.failover_mode",
                        message=(
                            f"failover_mode '{failover_mode}' is not permitted for {criticality}; "
                            f"allowed: {sorted(policy['allowed_failover'])}."
                        ),
                        entity_id=req_id,
                    )
                )

        raw_runbook = _require_string(
            entry,
            "runbook_ref",
            f"{prefix}.runbook_ref",
            violations,
            entity_id=req_id,
            missing_code="MISSING_RUNBOOK_REF",
        )
        runbook_ref: str | None = None
        if raw_runbook is None:
            gaps.append(
                ContinuityGap(
                    gap_type="MISSING_RUNBOOK_REF",
                    requirement_id=req_id or prefix,
                    reason="Service continuity requirement lacks a recovery runbook reference.",
                    missing_attribute="runbook_ref",
                )
            )
        else:
            runbook_ref = _validate_runbook_ref(
                raw_runbook, f"{prefix}.runbook_ref", config.repo_root, violations, entity_id=req_id
            )

        min_regions = policy["min_regions"] if policy is not None else 1
        backup_regions = _validate_backup_regions(
            entry.get("backup_regions"), prefix, min_regions, violations, gaps, entity_id=req_id
        )

        if (
            req_id is not None
            and service_id is not None
            and capability_id is not None
            and service_name is not None
            and owner is not None
            and criticality is not None
            and rto is not None
            and rpo is not None
            and mtpd is not None
            and failover_mode is not None
            and dr_cadence is not None
            and runbook_ref is not None
            and backup_regions
        ):
            parsed.append(
                ServiceContinuityRequirement(
                    requirement_id=req_id,
                    service_id=service_id,
                    capability_id=capability_id,
                    service_name=service_name,
                    owner=owner,
                    criticality=criticality,
                    rto_minutes=rto,
                    rpo_minutes=rpo,
                    mtpd_minutes=mtpd,
                    failover_mode=failover_mode,
                    dr_test_cadence_days=dr_cadence,
                    runbook_ref=runbook_ref,
                    backup_regions=backup_regions,
                )
            )

    return parsed


def validate_and_parse_continuity_request(
    payload: Any, config: TraceabilityConfig
) -> ContinuityCatalogRequest:
    """Validate raw continuity catalog payload fail-closed and return an immutable request."""
    if not isinstance(payload, dict):
        raise ContinuityValidationError(
            card_id="UNKNOWN",
            violations=(
                ValidationViolation(
                    code="MALFORMED_PAYLOAD",
                    field="$",
                    message="Continuity catalog request payload must be a JSON object.",
                ),
            ),
        )

    violations: list[ValidationViolation] = []
    gaps: list[ContinuityGap] = []

    raw_card = payload.get("card_id")
    card_hint = raw_card.strip() if isinstance(raw_card, str) and raw_card.strip() else "UNKNOWN"

    if config.strict_mode:
        for extra_key in sorted(set(payload.keys()) - ALLOWED_CONTINUITY_TOP_LEVEL_KEYS):
            violations.append(
                ValidationViolation(
                    code="UNEXPECTED_FIELD",
                    field=extra_key,
                    message=f"Unexpected top-level field '{extra_key}' rejected in strict mode.",
                )
            )

    card_id = _require_string(payload, "card_id", "card_id", violations)
    if card_id is not None and not CARD_ID_RE.match(card_id):
        violations.append(
            ValidationViolation(
                code="INVALID_FORMAT",
                field="card_id",
                message=f"card_id must match ^[A-Z][A-Z0-9_-]{{1,31}}$, got {card_id!r}",
            )
        )

    request_id = _require_string(payload, "request_id", "request_id", violations)
    if request_id is not None and not ENTITY_ID_RE.match(request_id):
        violations.append(
            ValidationViolation(
                code="INVALID_FORMAT",
                field="request_id",
                message=f"Invalid request_id format: {request_id!r}",
            )
        )

    actor_role = _require_string(payload, "actor_role", "actor_role", violations)
    if actor_role is not None and not OWNER_ROLE_RE.match(actor_role):
        violations.append(
            ValidationViolation(
                code="INVALID_FORMAT",
                field="actor_role",
                message=f"actor_role must be an organizational role, got {actor_role!r}",
            )
        )

    choreo_ref = payload.get("choreography_ref")
    violations.extend(validate_choreography_ref(choreo_ref, config.repo_root))

    requirements = _validate_requirements(
        payload.get("requirements"), config, violations, gaps
    )

    if violations or gaps:
        raise ContinuityValidationError(
            card_id=card_hint,
            violations=tuple(violations),
            gaps=tuple(gaps),
        )

    return ContinuityCatalogRequest(
        request_id=request_id or "",
        card_id=card_id or "",
        choreography_ref=(choreo_ref or "").strip(),
        actor_role=actor_role or "",
        requirements=tuple(requirements),
    )


@dataclass(frozen=True)
class ContinuityStoreSnapshot:
    """Immutable point-in-time snapshot used to verify zero state corruption."""

    requirements: tuple[tuple[str, ServiceContinuityRequirement], ...]
    audit_log: tuple[ContinuityAuditRecord, ...]
    processed_request_ids: frozenset[str]


class ContinuityStore(Protocol):
    """Storage port for atomic service continuity catalog persistence."""

    def snapshot(self) -> ContinuityStoreSnapshot: ...

    def next_sequence(self) -> int: ...

    def commit_atomic(
        self, request: ContinuityCatalogRequest, audit_record: ContinuityAuditRecord
    ) -> None: ...

    def get_requirement(self, requirement_id: str) -> ServiceContinuityRequirement | None: ...

    def get_by_service(self, service_id: str) -> ServiceContinuityRequirement | None: ...

    def audit_records(self) -> tuple[ContinuityAuditRecord, ...]: ...


class AtomicContinuityStore:
    """In-memory copy-on-write store guaranteeing all-or-nothing atomic commits."""

    def __init__(self) -> None:
        self._requirements: dict[str, ServiceContinuityRequirement] = {}
        self._by_service: dict[str, str] = {}
        self._audit_log: list[ContinuityAuditRecord] = []
        self._processed_requests: set[str] = set()

    def snapshot(self) -> ContinuityStoreSnapshot:
        return ContinuityStoreSnapshot(
            requirements=tuple(sorted(self._requirements.items())),
            audit_log=tuple(self._audit_log),
            processed_request_ids=frozenset(self._processed_requests),
        )

    def next_sequence(self) -> int:
        return len(self._audit_log) + 1

    def _before_swap_hook(self) -> None:
        """Extension hook invoked after staging and before swapping committed state."""

    def commit_atomic(
        self, request: ContinuityCatalogRequest, audit_record: ContinuityAuditRecord
    ) -> None:
        if request.request_id in self._processed_requests:
            raise ContinuityValidationError(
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

        staged_requirements = dict(self._requirements)
        staged_by_service = dict(self._by_service)
        for req in request.requirements:
            staged_requirements[req.requirement_id] = req
            staged_by_service[req.service_id] = req.requirement_id

        staged_audit = list(self._audit_log)
        staged_audit.append(audit_record)

        staged_requests = set(self._processed_requests)
        staged_requests.add(request.request_id)

        self._before_swap_hook()

        self._requirements = staged_requirements
        self._by_service = staged_by_service
        self._audit_log = staged_audit
        self._processed_requests = staged_requests

    def get_requirement(self, requirement_id: str) -> ServiceContinuityRequirement | None:
        return self._requirements.get(requirement_id)

    def get_by_service(self, service_id: str) -> ServiceContinuityRequirement | None:
        req_id = self._by_service.get(service_id)
        return self._requirements.get(req_id) if req_id is not None else None

    def audit_records(self) -> tuple[ContinuityAuditRecord, ...]:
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
        self._requirements = {}
        self._by_service = {}
        for item in raw.get("requirements", []):
            req = ServiceContinuityRequirement(
                requirement_id=item["requirement_id"],
                service_id=item["service_id"],
                capability_id=item["capability_id"],
                service_name=item["service_name"],
                owner=item["owner"],
                criticality=item["criticality"],
                rto_minutes=item["rto_minutes"],
                rpo_minutes=item["rpo_minutes"],
                mtpd_minutes=item["mtpd_minutes"],
                failover_mode=item["failover_mode"],
                dr_test_cadence_days=item["dr_test_cadence_days"],
                runbook_ref=item["runbook_ref"],
                backup_regions=tuple(item["backup_regions"]),
            )
            self._requirements[req.requirement_id] = req
            self._by_service[req.service_id] = req.requirement_id
        self._audit_log = [ContinuityAuditRecord(**item) for item in raw.get("audit_log", [])]
        self._processed_requests = set(raw.get("processed_request_ids", []))

    def commit_atomic(
        self, request: ContinuityCatalogRequest, audit_record: ContinuityAuditRecord
    ) -> None:
        previous = self.snapshot()
        super().commit_atomic(request, audit_record)
        try:
            self._persist_atomic()
        except Exception:  # pragma: no cover
            self._requirements = dict(previous.requirements)
            self._by_service = {
                req.service_id: req.requirement_id for _, req in previous.requirements
            }
            self._audit_log = list(previous.audit_log)
            self._processed_requests = set(previous.processed_request_ids)
            raise

    def _persist_atomic(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "requirements": [req.to_dict() for _, req in sorted(self._requirements.items())],
            "audit_log": [rec.to_dict() for rec in self._audit_log],
            "processed_request_ids": sorted(self._processed_requests),
        }
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self._state_path.parent),
            prefix=f".{self._state_path.name}.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:  # 12f-allow: optional Factor XII CLI state file
                json.dump(payload, handle, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self._state_path)
        except Exception:  # pragma: no cover
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _compute_continuity_digest(request: ContinuityCatalogRequest) -> str:
    canonical = {
        "card_id": request.card_id,
        "request_id": request.request_id,
        "choreography_ref": request.choreography_ref,
        "actor_role": request.actor_role,
        "requirements": [
            req.to_dict() for req in sorted(request.requirements, key=lambda r: r.requirement_id)
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ServiceContinuityCatalogService:
    """Application service for BDAT-BA banking service continuity requirements catalog."""

    def __init__(
        self,
        config: TraceabilityConfig,
        store: ContinuityStore | None = None,
        clock: Callable[[], datetime] | None = None,
        log_stream: TextIO | None = None,
    ) -> None:
        self.config = config
        self.store: ContinuityStore = store if store is not None else AtomicContinuityStore()
        self._clock = clock if clock is not None else _utc_now
        self._log_stream = log_stream if log_stream is not None else sys.stderr

    def _emit_event(self, event: dict[str, Any]) -> None:
        if self.config.log_format == "json":
            self._log_stream.write(json.dumps(event, sort_keys=True) + "\n")
        else:
            parts = " ".join(f"{k}={v}" for k, v in sorted(event.items()))
            self._log_stream.write(parts + "\n")
        self._log_stream.flush()

    def validate_request(self, payload: Any) -> ContinuityCatalogRequest:
        """Validate continuity catalog payload fail-closed without mutating store state."""
        try:
            return validate_and_parse_continuity_request(payload, self.config)
        except ContinuityValidationError as exc:
            self._emit_event(
                {
                    "event": "bdat_ba.continuity.rejected",
                    "card_id": exc.card_id,
                    "violation_count": len(exc.violations),
                    "gap_count": len(exc.gaps),
                }
            )
            raise

    def process_request(self, payload: Any) -> ContinuityOutcome:
        """Validate input, commit service continuity requirements atomically, record audit."""
        request = self.validate_request(payload)
        sequence = self.store.next_sequence()
        timestamp_utc = self._clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        digest = _compute_continuity_digest(request)
        audit_id = f"AUD-CONT-{request.card_id}-{sequence:06d}-{digest[:8]}"
        audit_record = ContinuityAuditRecord(
            audit_id=audit_id,
            sequence=sequence,
            timestamp_utc=timestamp_utc,
            card_id=request.card_id,
            request_id=request.request_id,
            choreography_ref=request.choreography_ref,
            actor_role=request.actor_role,
            status="RECORDED",
            requirement_count=len(request.requirements),
            evidence_sha256=digest,
        )
        self.store.commit_atomic(request, audit_record)
        self._emit_event(
            {
                "event": "bdat_ba.continuity.recorded",
                "audit_id": audit_id,
                "card_id": request.card_id,
                "request_id": request.request_id,
                "requirements": len(request.requirements),
            }
        )
        return ContinuityOutcome(
            status="RECORDED",
            card_id=request.card_id,
            request_id=request.request_id,
            choreography_ref=request.choreography_ref,
            requirements_recorded=len(request.requirements),
            audit_record=audit_record,
        )

    def report_gaps(self, payload: Any) -> dict[str, Any]:
        """Non-mutating diagnostic report listing all violations and continuity gaps."""
        try:
            parsed = self.validate_request(payload)
        except ContinuityValidationError as exc:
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
