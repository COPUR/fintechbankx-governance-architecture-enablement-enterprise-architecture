"""Executable Gherkin step definitions for PLT-777 BDAT-BA service continuity catalog audit trail."""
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

from bdat_ba.continuity_models import (
    AuditVerificationResult,
    ContinuityCatalogError,
    ContinuityOutcome,
)
from bdat_ba.continuity_service import ServiceContinuityCatalogService
from bdat_ba.continuity_store import AtomicContinuityStore, ContinuityStoreSnapshot
from bdat_ba.config import TraceabilityConfig


def build_valid_continuity_payload(
    card_id: str,
    *,
    request_id: str | None = None,
    action: str = "REGISTER",
    choreography_ref: str = "docs/README.md",
) -> dict[str, Any]:
    """Build a canonical FinTechBankX service continuity requirements catalog request."""
    req_id = request_id or f"REQ-{card_id}-{action}-001"
    return {
        "request_id": req_id,
        "card_id": card_id,
        "choreography_ref": choreography_ref,
        "actor_role": "Architecture Enablement Squad",
        "action": action,
        "requirements": [
            {
                "requirement_id": "CONT-PAYMENTS-01",
                "service_id": "svc-payment-initiation",
                "capability_id": "CAP-PAYMENTS-01",
                "service_name": "Payment Initiation and Settlement Service",
                "continuity_tier": "tier-0",
                "rto_minutes": 15,
                "rpo_minutes": 0,
                "recovery_strategy": "active-active",
                "failover_region": "me-central-1",
                "owner": "Payment Orchestration Squad",
                "last_dr_test_utc": "2026-12-15T09:00:00Z",
            },
            {
                "requirement_id": "CONT-OPENFINANCE-01",
                "service_id": "svc-consent-authorization",
                "capability_id": "CAP-OPENFINANCE-01",
                "service_name": "Consent and Authorization Service",
                "continuity_tier": "tier-1",
                "rto_minutes": 30,
                "rpo_minutes": 5,
                "recovery_strategy": "active-passive",
                "failover_region": "me-central-1",
                "owner": "Consent and Authorization Squad",
                "last_dr_test_utc": "2026-12-10T11:30:00Z",
            },
        ],
    }


@dataclass
class ContinuityScenarioWorld:
    """Mutable per-scenario execution context bound to real BDAT-BA continuity service objects."""

    repo_root: pathlib.Path = field(default_factory=lambda: ROOT)
    choreography_ref: str = "docs/README.md"
    store: AtomicContinuityStore = field(default_factory=AtomicContinuityStore)
    log_buffer: io.StringIO = field(default_factory=io.StringIO)
    service: ServiceContinuityCatalogService | None = None
    payload: dict[str, Any] | None = None
    snapshot_before: ContinuityStoreSnapshot | None = None
    outcome: ContinuityOutcome | None = None
    raised_error: ContinuityCatalogError | None = None
    verification: AuditVerificationResult | None = None

    def ensure_service(self) -> ServiceContinuityCatalogService:
        if self.service is None:
            config = TraceabilityConfig.from_env(
                {
                    "BDAT_BA_REPO_ROOT": str(self.repo_root),
                    "BDAT_BA_CHOREOGRAPHY_REF": self.choreography_ref,
                    "BDAT_BA_STRICT_MODE": "true",
                }
            )
            self.service = ServiceContinuityCatalogService(
                config=config,
                store=self.store,
                log_stream=self.log_buffer,
            )
        return self.service


def step_given_continuity_choreography(
    world: ContinuityScenarioWorld, choreography_ref: str
) -> None:
    world.choreography_ref = choreography_ref
    world.ensure_service()
    ref_path = (world.repo_root / choreography_ref).resolve()
    if not ref_path.is_file():
        raise AssertionError(f"Choreography reference does not exist: {choreography_ref}")
    world.snapshot_before = world.store.snapshot()


def step_when_valid_register_processed(
    world: ContinuityScenarioWorld, card_id: str
) -> None:
    svc = world.ensure_service()
    world.payload = build_valid_continuity_payload(
        card_id,
        request_id=f"REQ-{card_id}-REG-001",
        action="REGISTER",
        choreography_ref=world.choreography_ref,
    )
    world.snapshot_before = world.store.snapshot()
    world.outcome = svc.process_request(world.payload)


def step_when_valid_update_processed(
    world: ContinuityScenarioWorld, card_id: str
) -> None:
    svc = world.ensure_service()
    payload = build_valid_continuity_payload(
        card_id,
        request_id=f"REQ-{card_id}-UPD-002",
        action="UPDATE",
        choreography_ref=world.choreography_ref,
    )
    payload["requirements"][0]["rto_minutes"] = 10
    world.payload = payload
    world.snapshot_before = world.store.snapshot()
    world.outcome = svc.process_request(payload)


def step_when_valid_retire_processed(
    world: ContinuityScenarioWorld, card_id: str
) -> None:
    svc = world.ensure_service()
    payload = build_valid_continuity_payload(
        card_id,
        request_id=f"REQ-{card_id}-RET-003",
        action="RETIRE",
        choreography_ref=world.choreography_ref,
    )
    payload["requirements"] = [payload["requirements"][1]]
    world.payload = payload
    world.snapshot_before = world.store.snapshot()
    world.outcome = svc.process_request(payload)


def step_then_atomic_and_verified_audit_entry(world: ContinuityScenarioWorld) -> None:
    if world.outcome is None:
        raise AssertionError("Expected a ContinuityOutcome but none was produced")
    if world.outcome.status != "RECORDED":
        raise AssertionError(f"Expected status RECORDED, got {world.outcome.status!r}")
    if world.outcome.requirements_recorded != 2:
        raise AssertionError(f"Expected 2 requirements recorded, got {world.outcome.requirements_recorded}")
    entry = world.outcome.audit_entry
    if not entry.audit_id.startswith("AUD-CONT-") or len(entry.entry_hash) != 64:
        raise AssertionError(f"Invalid audit entry metadata: {entry}")
    if world.store.get_requirement("CONT-PAYMENTS-01") is None:
        raise AssertionError("CONT-PAYMENTS-01 was not committed atomically to store")
    verification = world.ensure_service().verify_audit_trail()
    if not verification.valid or verification.entry_count != 1:
        raise AssertionError(f"Audit trail verification failed: {verification}")
    log_lines = [line for line in world.log_buffer.getvalue().splitlines() if line.strip()]
    if not log_lines:
        raise AssertionError("Expected structured JSON audit log line on log stream")
    parsed_log = json.loads(log_lines[-1])
    if parsed_log.get("audit_id") != entry.audit_id:
        raise AssertionError(f"Log stream audit_id mismatch: {parsed_log}")


def step_then_audit_chain_count_and_verified(
    world: ContinuityScenarioWorld, expected_count_str: str
) -> None:
    expected_count = int(expected_count_str)
    svc = world.ensure_service()
    records = world.store.audit_entries()
    if len(records) != expected_count:
        raise AssertionError(f"Expected {expected_count} audit entries, got {len(records)}")
    for idx in range(1, len(records)):
        if records[idx].previous_hash != records[idx - 1].entry_hash:
            raise AssertionError(f"Broken hash chain at sequence {records[idx].sequence}")
    verification = svc.verify_audit_trail()
    if not verification.valid or verification.entry_count != expected_count:
        raise AssertionError(f"Audit verification failed: {verification}")
    retired = world.store.get_requirement("CONT-OPENFINANCE-01")
    if retired is None or retired.status != "RETIRED":
        raise AssertionError(f"Expected CONT-OPENFINANCE-01 to be RETIRED, got {retired}")


def step_given_malformed_continuity_request(
    world: ContinuityScenarioWorld, card_id: str
) -> None:
    step_given_continuity_choreography(world, world.choreography_ref)
    seed = build_valid_continuity_payload("PLT-770", request_id="REQ-SEED-000")
    world.ensure_service().process_request(seed)
    bad = build_valid_continuity_payload(card_id, request_id=f"REQ-{card_id}-BAD-001")
    bad["requirements"][0]["owner"] = ""
    bad["requirements"][0]["recovery_strategy"] = "unsupported-strategy"
    world.payload = bad


def step_given_rpo_exceeds_rto_request(
    world: ContinuityScenarioWorld, card_id: str
) -> None:
    step_given_continuity_choreography(world, world.choreography_ref)
    bad = build_valid_continuity_payload(card_id, request_id=f"REQ-{card_id}-RPO-001")
    bad["requirements"][0]["rto_minutes"] = 10
    bad["requirements"][0]["rpo_minutes"] = 25
    world.payload = bad


def step_given_unknown_update_request(
    world: ContinuityScenarioWorld, card_id: str
) -> None:
    step_given_continuity_choreography(world, world.choreography_ref)
    bad = build_valid_continuity_payload(
        card_id,
        request_id=f"REQ-{card_id}-UNK-001",
        action="UPDATE",
    )
    bad["requirements"][0]["requirement_id"] = "CONT-NONEXISTENT-99"
    world.payload = bad


def step_given_pii_and_traversal_request(
    world: ContinuityScenarioWorld, card_id: str
) -> None:
    step_given_continuity_choreography(world, "docs/README.md")
    bad = build_valid_continuity_payload(
        card_id,
        request_id=f"REQ-{card_id}-PII-001",
        choreography_ref="../outside.md",
    )
    bad["requirements"][0]["owner"] = "person.name@example.com"
    world.payload = bad


def step_when_continuity_domain_processes(world: ContinuityScenarioWorld) -> None:
    svc = world.ensure_service()
    world.snapshot_before = world.store.snapshot()
    try:
        svc.process_request(copy.deepcopy(world.payload))
    except ContinuityCatalogError as exc:
        world.raised_error = exc


def step_when_audit_record_tampered(world: ContinuityScenarioWorld) -> None:
    entries = list(world.store.audit_entries())
    if not entries:
        raise AssertionError("No audit entries available to tamper with")
    tampered = replace(entries[0], actor_role="Tampered Unauthorized Role")
    world.store._audit_log[0] = tampered  # intentional tamper simulation for integrity test
    world.verification = world.ensure_service().verify_audit_trail()


def step_then_continuity_fails_closed_no_corruption(world: ContinuityScenarioWorld) -> None:
    if world.raised_error is None:
        raise AssertionError("Expected ContinuityCatalogError, but request succeeded")
    if not world.raised_error.violations:
        raise AssertionError("Expected explicit validation violations in error")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Continuity store mutated after rejected request (state corruption)")


def step_then_continuity_fails_closed_with_violation(
    world: ContinuityScenarioWorld, expected_code: str
) -> None:
    if world.raised_error is None:
        raise AssertionError(f"Expected ContinuityCatalogError ({expected_code}), none raised")
    codes = {v.code for v in world.raised_error.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected violation code {expected_code!r}, got {sorted(codes)}")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Continuity store mutated after rejected request (state corruption)")


def step_then_audit_verification_fails_with_code(
    world: ContinuityScenarioWorld, expected_code: str
) -> None:
    if world.verification is None:
        raise AssertionError("Expected AuditVerificationResult, none recorded")
    if world.verification.valid:
        raise AssertionError("Expected audit verification to fail on tampered entry")
    codes = {v.code for v in world.verification.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected verification violation {expected_code!r}, got {sorted(codes)}")


STEP_REGISTRY: tuple[tuple[re.Pattern[str], Any], ...] = (
    (
        re.compile(r'^the BDAT-BA continuity catalog follows choreography reference "([^"]+)"$'),
        step_given_continuity_choreography,
    ),
    (
        re.compile(r'^a valid continuity catalog registration request for "([^"]+)" is processed$'),
        step_when_valid_register_processed,
    ),
    (
        re.compile(r'^a valid continuity catalog update request for "([^"]+)" is processed$'),
        step_when_valid_update_processed,
    ),
    (
        re.compile(r'^a valid continuity catalog retirement request for "([^"]+)" is processed$'),
        step_when_valid_retire_processed,
    ),
    (
        re.compile(r'^the continuity operation completes atomically and appends a verified audit trail entry$'),
        step_then_atomic_and_verified_audit_entry,
    ),
    (
        re.compile(r'^the continuity audit trail contains (\d+) linked entries and passes integrity verification$'),
        step_then_audit_chain_count_and_verified,
    ),
    (
        re.compile(r'^a malformed or out-of-policy continuity request for "([^"]+)"$'),
        step_given_malformed_continuity_request,
    ),
    (
        re.compile(r'^a continuity request for "([^"]+)" where RPO exceeds RTO$'),
        step_given_rpo_exceeds_rto_request,
    ),
    (
        re.compile(r'^a continuity update request for "([^"]+)" targeting an unknown requirement ID$'),
        step_given_unknown_update_request,
    ),
    (
        re.compile(r'^a continuity request for "([^"]+)" containing a personal identifier and path traversal$'),
        step_given_pii_and_traversal_request,
    ),
    (
        re.compile(r'^the BDAT-BA continuity domain processes the request$'),
        step_when_continuity_domain_processes,
    ),
    (
        re.compile(r'^an audit trail record is tampered with in storage$'),
        step_when_audit_record_tampered,
    ),
    (
        re.compile(r'^the continuity request fails closed with an explicit error and zero state corruption$'),
        step_then_continuity_fails_closed_no_corruption,
    ),
    (
        re.compile(r'^the continuity request fails closed with violation code "([^"]+)" and zero state corruption$'),
        step_then_continuity_fails_closed_with_violation,
    ),
    (
        re.compile(r'^audit trail integrity verification fails with violation code "([^"]+)"$'),
        step_then_audit_verification_fails_with_code,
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


def execute_step(world: ContinuityScenarioWorld, step_text: str) -> None:
    """Match and invoke a single step definition against the ContinuityScenarioWorld."""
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
        world = ContinuityScenarioWorld()
        for step_text in steps_list:
            execute_step(world, step_text)
        results.append({"scenario": name, "steps": len(steps_list), "status": "passed"})
    return results
