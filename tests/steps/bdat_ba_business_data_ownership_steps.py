"""Executable Gherkin step definitions for PLT-773 BDAT-BA business entity and data ownership audit trail."""
from __future__ import annotations

import copy
import io
import json
import pathlib
import re
import sys
from dataclasses import dataclass, field, replace
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bdat_ba.config import TraceabilityConfig
from bdat_ba.ownership_models import (
    AuditTrailVerificationReport,
    DataOwnershipAuditEntry,
    DataOwnershipOutcome,
    DataOwnershipValidationError,
)
from bdat_ba.ownership_service import BusinessDataOwnershipService
from bdat_ba.ownership_store import AtomicDataOwnershipStore, OwnershipStoreSnapshot


def build_valid_ownership_payload(
    card_id: str,
    choreography_ref: str = "docs/README.md",
    request_id: str | None = None,
) -> dict[str, Any]:
    """Build a canonical FinTechBankX business entity and data ownership alignment request."""
    return {
        "request_id": request_id or f"OWN-REQ-{card_id}-001",
        "card_id": card_id,
        "choreography_ref": choreography_ref,
        "actor_role": "Data Governance Architect",
        "entities": [
            {
                "entity_id": "ENT-PAYMENT-01",
                "name": "Payment",
                "bounded_context": "payments",
                "owning_service_id": "svc-payment-initiation",
                "owner_role": "Payment Orchestration Squad",
                "data_store_schema": "payment_transactions",
                "access_policy": "api-and-events",
                "data_classification": "confidential",
            },
            {
                "entity_id": "ENT-CONSENT-01",
                "name": "Consent",
                "bounded_context": "openfinance",
                "owning_service_id": "svc-consent-authorization",
                "owner_role": "Consent and Authorization Squad",
                "data_store_schema": "open_finance_consent",
                "access_policy": "api-and-events",
                "data_classification": "restricted",
            },
        ],
    }


@dataclass
class OwnershipScenarioWorld:
    """Mutable per-scenario execution context bound to real BDAT-BA ownership service objects."""

    repo_root: pathlib.Path = field(default_factory=lambda: ROOT)
    choreography_ref: str = "docs/README.md"
    store: AtomicDataOwnershipStore = field(default_factory=AtomicDataOwnershipStore)
    log_buffer: io.StringIO = field(default_factory=io.StringIO)
    service: BusinessDataOwnershipService | None = None
    payload: dict[str, Any] | None = None
    snapshot_before: OwnershipStoreSnapshot | None = None
    outcome: DataOwnershipOutcome | None = None
    raised_error: DataOwnershipValidationError | None = None
    verification_report: AuditTrailVerificationReport | None = None
    tampered_entries: tuple[DataOwnershipAuditEntry, ...] | None = None

    def ensure_service(self) -> BusinessDataOwnershipService:
        if self.service is None:
            config = TraceabilityConfig.from_env(
                {
                    "BDAT_BA_REPO_ROOT": str(self.repo_root),
                    "BDAT_BA_CHOREOGRAPHY_REF": self.choreography_ref,
                    "BDAT_BA_STRICT_MODE": "true",
                }
            )
            self.service = BusinessDataOwnershipService(
                config=config,
                store=self.store,
                log_stream=self.log_buffer,
            )
        return self.service


def step_given_ownership_choreography(world: OwnershipScenarioWorld, choreography_ref: str) -> None:
    world.choreography_ref = choreography_ref
    svc = world.ensure_service()
    ref_path = (world.repo_root / choreography_ref).resolve()
    if not ref_path.is_file():
        raise AssertionError(f"Choreography reference does not exist: {choreography_ref}")
    baseline = build_valid_ownership_payload(
        "PLT-770", choreography_ref, request_id="OWN-REQ-BASELINE-000"
    )
    baseline["entities"] = [
        {
            "entity_id": "ENT-BASELINE-01",
            "name": "BaselineLedger",
            "bounded_context": "compliance",
            "owning_service_id": "svc-compliance-audit",
            "owner_role": "Compliance Architecture Squad",
            "data_store_schema": "compliance_audit",
            "access_policy": "api-and-events",
            "data_classification": "restricted",
        }
    ]
    svc.process_alignment(baseline)
    world.snapshot_before = world.store.snapshot()


def step_when_valid_ownership_processed(world: OwnershipScenarioWorld, card_id: str) -> None:
    svc = world.ensure_service()
    world.payload = build_valid_ownership_payload(card_id, world.choreography_ref)
    world.snapshot_before = world.store.snapshot()
    world.outcome = svc.process_alignment(world.payload)


def step_then_atomic_and_hash_chained(world: OwnershipScenarioWorld) -> None:
    if world.outcome is None:
        raise AssertionError("Expected a DataOwnershipOutcome but none was produced")
    if world.outcome.status != "ALIGNED":
        raise AssertionError(f"Expected status ALIGNED, got {world.outcome.status!r}")
    if world.outcome.entities_aligned != 2:
        raise AssertionError(f"Expected 2 aligned entities, got {world.outcome.entities_aligned}")
    entry = world.outcome.audit_entry
    if not entry.audit_id.startswith("OWN-AUD-") or len(entry.entry_sha256) != 64:
        raise AssertionError(f"Invalid audit entry metadata: {entry}")
    if world.store.get_entity("ENT-PAYMENT-01") is None:
        raise AssertionError("ENT-PAYMENT-01 was not committed atomically to store")
    report = world.ensure_service().verify_audit_trail()
    if not report.valid or report.entries_verified != 2:
        raise AssertionError(f"Expected valid 2-entry hash chain, got {report}")
    log_lines = [line for line in world.log_buffer.getvalue().splitlines() if line.strip()]
    if not log_lines:
        raise AssertionError("Expected structured JSON audit log line on log stream")
    parsed_log = json.loads(log_lines[-1])
    if parsed_log.get("audit_id") != entry.audit_id:
        raise AssertionError(f"Log stream audit_id mismatch: {parsed_log}")


def step_given_aligned_entity(
    world: OwnershipScenarioWorld, entity_id: str, owning_service_id: str
) -> None:
    svc = world.ensure_service()
    initial = build_valid_ownership_payload("PLT-773", world.choreography_ref, request_id="OWN-REQ-INIT-001")
    initial["entities"] = [
        {
            "entity_id": entity_id,
            "name": "Payment",
            "bounded_context": "payments",
            "owning_service_id": owning_service_id,
            "owner_role": "Payment Orchestration Squad",
            "data_store_schema": "payment_transactions",
            "access_policy": "api-and-events",
            "data_classification": "confidential",
        }
    ]
    svc.process_alignment(initial)
    world.snapshot_before = world.store.snapshot()


def step_when_ownership_transferred(
    world: OwnershipScenarioWorld, card_id: str, entity_id: str, new_service_id: str
) -> None:
    svc = world.ensure_service()
    transfer = build_valid_ownership_payload(card_id, world.choreography_ref, request_id="OWN-REQ-XFER-002")
    transfer["entities"] = [
        {
            "entity_id": entity_id,
            "name": "Payment",
            "bounded_context": "payments",
            "owning_service_id": new_service_id,
            "owner_role": "Payment Settlement Squad",
            "data_store_schema": "payment_settlement",
            "access_policy": "api-and-events",
            "data_classification": "confidential",
        }
    ]
    world.payload = transfer
    world.outcome = svc.process_alignment(transfer)


def step_then_transition_recorded_and_chain_valid(world: OwnershipScenarioWorld) -> None:
    if world.outcome is None:
        raise AssertionError("Expected DataOwnershipOutcome for transfer")
    entry = world.outcome.audit_entry
    if entry.action != "OWNERSHIP_TRANSFERRED":
        raise AssertionError(f"Expected OWNERSHIP_TRANSFERRED action, got {entry.action!r}")
    if len(entry.ownership_changes) != 1:
        raise AssertionError(f"Expected 1 ownership change record, got {entry.ownership_changes}")
    change = entry.ownership_changes[0]
    if change.change_type != "TRANSFERRED":
        raise AssertionError(f"Expected TRANSFERRED change_type, got {change.change_type!r}")
    if change.previous_owner_service_id != "svc-payment-initiation":
        raise AssertionError(f"Unexpected previous_owner_service_id: {change.previous_owner_service_id!r}")
    if change.new_owner_service_id != "svc-payment-settlement":
        raise AssertionError(f"Unexpected new_owner_service_id: {change.new_owner_service_id!r}")
    report = world.ensure_service().verify_audit_trail()
    if not report.valid or report.entries_verified != 2:
        raise AssertionError(f"Expected valid 2-entry audit chain after transfer, got {report}")


def step_given_malformed_ownership_request(world: OwnershipScenarioWorld, card_id: str) -> None:
    step_given_ownership_choreography(world, world.choreography_ref)
    bad = build_valid_ownership_payload(card_id, world.choreography_ref)
    bad["entities"][0]["owner_role"] = ""
    bad["entities"][0]["access_policy"] = "direct-db"
    world.payload = bad


def step_given_shared_schema_request(world: OwnershipScenarioWorld, card_id: str) -> None:
    step_given_ownership_choreography(world, world.choreography_ref)
    bad = build_valid_ownership_payload(card_id, world.choreography_ref)
    bad["entities"][1]["data_store_schema"] = bad["entities"][0]["data_store_schema"]
    world.payload = bad


def step_given_personal_id_ownership_request(world: OwnershipScenarioWorld, card_id: str) -> None:
    step_given_ownership_choreography(world, world.choreography_ref)
    bad = build_valid_ownership_payload(card_id, world.choreography_ref)
    bad["entities"][0]["owner_role"] = "owner.person@example.com"
    world.payload = bad


def step_given_tampered_audit_trail(world: OwnershipScenarioWorld, card_id: str) -> None:
    step_given_ownership_choreography(world, world.choreography_ref)
    svc = world.ensure_service()
    svc.process_alignment(build_valid_ownership_payload(card_id, world.choreography_ref))
    entries = list(world.store.audit_trail())
    tampered = replace(entries[-1], actor_role="Tampered Unauthorized Role")
    entries[-1] = tampered
    world.tampered_entries = tuple(entries)


def step_when_ownership_validated(world: OwnershipScenarioWorld) -> None:
    svc = world.ensure_service()
    world.snapshot_before = world.store.snapshot()
    try:
        svc.process_alignment(copy.deepcopy(world.payload))
    except DataOwnershipValidationError as exc:
        world.raised_error = exc


def step_when_audit_trail_verified(world: OwnershipScenarioWorld) -> None:
    svc = world.ensure_service()
    world.verification_report = svc.verify_audit_trail(world.tampered_entries)


def step_then_ownership_fails_closed_no_corruption(world: OwnershipScenarioWorld) -> None:
    if world.raised_error is None:
        raise AssertionError("Expected DataOwnershipValidationError, but request succeeded")
    if not world.raised_error.violations:
        raise AssertionError("Expected explicit validation violations in error")
    if not world.raised_error.gaps:
        raise AssertionError("Expected explicit data ownership gaps in error")
    gap_types = {g.gap_type for g in world.raised_error.gaps}
    if "MISSING_DATA_OWNER" not in gap_types or "DIRECT_DB_ACCESS_FORBIDDEN" not in gap_types:
        raise AssertionError(f"Expected missing owner and direct-db gaps, got {gap_types}")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected request (state corruption)")


def step_then_ownership_fails_closed_with_violation(
    world: OwnershipScenarioWorld, expected_code: str
) -> None:
    if world.raised_error is None:
        raise AssertionError(f"Expected DataOwnershipValidationError ({expected_code}), none raised")
    codes = {v.code for v in world.raised_error.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected violation code {expected_code!r}, got {sorted(codes)}")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected request (state corruption)")


def step_then_verification_fails_with_code(
    world: OwnershipScenarioWorld, expected_code: str
) -> None:
    if world.verification_report is None:
        raise AssertionError("Expected an AuditTrailVerificationReport")
    if world.verification_report.valid:
        raise AssertionError("Expected audit trail verification to fail closed, but it passed")
    codes = {v.code for v in world.verification_report.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected violation code {expected_code!r}, got {sorted(codes)}")


STEP_REGISTRY: tuple[tuple[re.Pattern[str], Any], ...] = (
    (
        re.compile(r'^the BDAT-BA data ownership domain follows choreography reference "([^"]+)"$'),
        step_given_ownership_choreography,
    ),
    (
        re.compile(r'^a valid business data ownership alignment request for "([^"]+)" is processed$'),
        step_when_valid_ownership_processed,
    ),
    (
        re.compile(r'^the alignment commits atomically and records a verifiable hash-chained audit trail entry$'),
        step_then_atomic_and_hash_chained,
    ),
    (
        re.compile(
            r'^the BDAT-BA data ownership domain has an aligned business entity "([^"]+)" owned by "([^"]+)"$'
        ),
        step_given_aligned_entity,
    ),
    (
        re.compile(
            r'^an ownership transfer request for "([^"]+)" moves "([^"]+)" to "([^"]+)"$'
        ),
        step_when_ownership_transferred,
    ),
    (
        re.compile(
            r'^the audit trail records the ownership transition and passes cryptographic chain verification$'
        ),
        step_then_transition_recorded_and_chain_valid,
    ),
    (
        re.compile(r'^a malformed or out-of-policy data ownership request for "([^"]+)"$'),
        step_given_malformed_ownership_request,
    ),
    (
        re.compile(
            r'^a data ownership request for "([^"]+)" where two services share the same data store schema$'
        ),
        step_given_shared_schema_request,
    ),
    (
        re.compile(r'^a committed data ownership audit trail for "([^"]+)" with a tampered entry hash$'),
        step_given_tampered_audit_trail,
    ),
    (
        re.compile(
            r'^a data ownership request for "([^"]+)" containing a personal identifier in owner metadata$'
        ),
        step_given_personal_id_ownership_request,
    ),
    (
        re.compile(r'^the BDAT-BA data ownership domain validates the request$'),
        step_when_ownership_validated,
    ),
    (
        re.compile(r'^the BDAT-BA data ownership domain verifies the audit trail integrity$'),
        step_when_audit_trail_verified,
    ),
    (
        re.compile(r'^it fails closed with an explicit ownership error and zero state corruption$'),
        step_then_ownership_fails_closed_no_corruption,
    ),
    (
        re.compile(r'^it fails closed with violation code "([^"]+)" and zero state corruption$'),
        step_then_ownership_fails_closed_with_violation,
    ),
    (
        re.compile(r'^audit trail verification fails closed with violation code "([^"]+)"$'),
        step_then_verification_fails_with_code,
    ),
)

STEP_PREFIX = re.compile(r"^\s*(?:Given|When|Then|And|But)\s+(.+?)\s*$")


def parse_feature_scenarios(feature_path: pathlib.Path) -> list[tuple[str, list[str]]]:
    """Parse scenarios and their step texts from a Gherkin .feature file."""
    scenarios: list[tuple[str, list[str]]] = []
    current_name: str | None = None
    current_steps: list[str] = []
    for raw_line in feature_path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("@"):
            continue
        if stripped.startswith("Scenario:"):
            if current_name is not None:
                scenarios.append((current_name, current_steps))
            current_name = stripped.split("Scenario:", 1)[1].strip()
            current_steps = []
            continue
        if current_name is not None:
            match = STEP_PREFIX.match(raw_line)
            if match:
                current_steps.append(match.group(1))
    if current_name is not None:
        scenarios.append((current_name, current_steps))
    return scenarios


def execute_step(world: OwnershipScenarioWorld, step_text: str) -> None:
    """Match and invoke a single step definition against the OwnershipScenarioWorld."""
    for pattern, handler in STEP_REGISTRY:
        match = pattern.match(step_text)
        if match:
            handler(world, *match.groups())
            return
    raise LookupError(f"Undefined Gherkin step: {step_text!r}")


def run_feature_file(feature_path: pathlib.Path) -> list[dict[str, Any]]:
    """Execute every scenario in a Gherkin .feature file and return structured results."""
    scenarios = parse_feature_scenarios(feature_path)
    if not scenarios:
        raise AssertionError(f"No scenarios parsed from {feature_path}")
    results: list[dict[str, Any]] = []
    for name, steps_list in scenarios:
        world = OwnershipScenarioWorld()
        for step_text in steps_list:
            execute_step(world, step_text)
        results.append({"scenario": name, "steps": len(steps_list), "status": "passed"})
    return results
