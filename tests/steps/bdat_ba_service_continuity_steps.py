"""Executable Gherkin step definitions for PLT-787 BDAT-BA service continuity requirements catalog."""
from __future__ import annotations

import copy
import io
import json
import pathlib
import re
import sys
from dataclasses import dataclass, field
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bdat_ba.config import TraceabilityConfig
from bdat_ba.continuity import (
    AtomicContinuityStore,
    ContinuityOutcome,
    ContinuityStoreSnapshot,
    ContinuityValidationError,
    ServiceContinuityCatalogService,
)


def build_valid_continuity_payload(
    card_id: str, choreography_ref: str = "docs/README.md"
) -> dict[str, Any]:
    """Build a canonical FinTechBankX service continuity requirements catalog request."""
    return {
        "request_id": f"REQ-CONT-{card_id}-001",
        "card_id": card_id,
        "choreography_ref": choreography_ref,
        "actor_role": "Architecture Enablement Squad",
        "requirements": [
            {
                "requirement_id": "CONT-PAYMENTS-01",
                "service_id": "svc-payment-initiation",
                "capability_id": "CAP-PAYMENTS-01",
                "service_name": "Payment Initiation and Settlement Service",
                "owner": "Payment Orchestration Squad",
                "criticality": "tier-0",
                "rto_minutes": 10,
                "rpo_minutes": 1,
                "mtpd_minutes": 30,
                "failover_mode": "active-active",
                "dr_test_cadence_days": 90,
                "runbook_ref": "docs/README.md",
                "backup_regions": ["uae-central-1", "uae-north-1"],
            },
            {
                "requirement_id": "CONT-OPENFINANCE-01",
                "service_id": "svc-consent-authorization",
                "capability_id": "CAP-OPENFINANCE-01",
                "service_name": "Consent and Authorization Service",
                "owner": "Consent and Authorization Squad",
                "criticality": "tier-1",
                "rto_minutes": 30,
                "rpo_minutes": 5,
                "mtpd_minutes": 120,
                "failover_mode": "active-passive",
                "dr_test_cadence_days": 180,
                "runbook_ref": "docs/README.md",
                "backup_regions": ["uae-central-1", "uae-north-1"],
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
    raised_error: ContinuityValidationError | None = None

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


def step_given_choreography(world: ContinuityScenarioWorld, choreography_ref: str) -> None:
    world.choreography_ref = choreography_ref
    svc = world.ensure_service()
    ref_path = (world.repo_root / choreography_ref).resolve()
    if not ref_path.is_file():
        raise AssertionError(f"Choreography reference does not exist: {choreography_ref}")
    baseline = build_valid_continuity_payload("PLT-780", choreography_ref)
    baseline["request_id"] = "REQ-CONT-BASELINE-000"
    baseline["requirements"][0]["requirement_id"] = "CONT-BASELINE-01"
    baseline["requirements"][0]["service_id"] = "svc-baseline-payments"
    baseline["requirements"][1]["requirement_id"] = "CONT-BASELINE-02"
    baseline["requirements"][1]["service_id"] = "svc-baseline-consent"
    svc.process_request(baseline)
    world.snapshot_before = world.store.snapshot()


def step_when_valid_request_processed(world: ContinuityScenarioWorld, card_id: str) -> None:
    svc = world.ensure_service()
    world.payload = build_valid_continuity_payload(card_id, world.choreography_ref)
    world.snapshot_before = world.store.snapshot()
    world.outcome = svc.process_request(world.payload)


def step_then_atomic_and_auditable(world: ContinuityScenarioWorld) -> None:
    if world.outcome is None:
        raise AssertionError("Expected a ContinuityOutcome but none was produced")
    if world.outcome.status != "RECORDED":
        raise AssertionError(f"Expected status RECORDED, got {world.outcome.status!r}")
    if world.outcome.requirements_recorded != 2:
        raise AssertionError(f"Unexpected requirement count: {world.outcome}")
    audit = world.outcome.audit_record
    if not audit.audit_id.startswith("AUD-CONT-") or len(audit.evidence_sha256) != 64:
        raise AssertionError(f"Invalid continuity audit record metadata: {audit}")
    if world.store.get_requirement("CONT-PAYMENTS-01") is None:
        raise AssertionError("CONT-PAYMENTS-01 was not committed atomically to store")
    if world.store.get_requirement("CONT-OPENFINANCE-01") is None:
        raise AssertionError("CONT-OPENFINANCE-01 was not committed atomically to store")
    if audit not in world.store.audit_records():
        raise AssertionError("Continuity audit record missing from immutable audit trail")
    log_lines = [line for line in world.log_buffer.getvalue().splitlines() if line.strip()]
    if not log_lines:
        raise AssertionError("Expected structured JSON audit log line on log stream")
    parsed_log = json.loads(log_lines[-1])
    if parsed_log.get("audit_id") != audit.audit_id:
        raise AssertionError(f"Log stream audit_id mismatch: {parsed_log}")


def step_given_malformed_request(world: ContinuityScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_continuity_payload(card_id, world.choreography_ref)
    bad["requirements"][0]["owner"] = ""
    bad["requirements"][0]["runbook_ref"] = ""
    world.payload = bad


def step_given_rto_exceeds_mtpd_request(world: ContinuityScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_continuity_payload(card_id, world.choreography_ref)
    bad["requirements"][0]["rto_minutes"] = 45
    bad["requirements"][0]["mtpd_minutes"] = 30
    world.payload = bad


def step_given_bad_tier0_failover_request(world: ContinuityScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_continuity_payload(card_id, world.choreography_ref)
    bad["requirements"][0]["failover_mode"] = "cold-standby"
    world.payload = bad


def step_given_insufficient_backup_regions_request(
    world: ContinuityScenarioWorld, card_id: str
) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_continuity_payload(card_id, world.choreography_ref)
    bad["requirements"][0]["backup_regions"] = ["uae-central-1"]
    world.payload = bad


def step_given_bad_choreography_request(
    world: ContinuityScenarioWorld, card_id: str, choreography_ref: str
) -> None:
    step_given_choreography(world, "docs/README.md")
    bad = build_valid_continuity_payload(card_id, choreography_ref)
    world.payload = bad


def step_given_personal_identifier_request(world: ContinuityScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, "docs/README.md")
    bad = build_valid_continuity_payload(card_id, "docs/README.md")
    bad["requirements"][0]["owner"] = "person.name@example.com"
    world.payload = bad


def step_when_domain_validates_request(world: ContinuityScenarioWorld) -> None:
    svc = world.ensure_service()
    world.snapshot_before = world.store.snapshot()
    try:
        svc.process_request(copy.deepcopy(world.payload))
    except ContinuityValidationError as exc:
        world.raised_error = exc


def step_then_fails_closed_with_explicit_gaps(world: ContinuityScenarioWorld) -> None:
    if world.raised_error is None:
        raise AssertionError("Expected ContinuityValidationError, but request succeeded")
    if not world.raised_error.violations:
        raise AssertionError("Expected explicit validation violations in error")
    if not world.raised_error.gaps:
        raise AssertionError("Expected explicit continuity gaps in error")
    gap_types = {g.gap_type for g in world.raised_error.gaps}
    if "MISSING_CONTINUITY_OWNER" not in gap_types or "MISSING_RUNBOOK_REF" not in gap_types:
        raise AssertionError(f"Expected missing owner and runbook gaps, got {gap_types}")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected request (state corruption)")


def step_then_fails_closed_with_gap(world: ContinuityScenarioWorld, expected_code: str) -> None:
    if world.raised_error is None:
        raise AssertionError(f"Expected ContinuityValidationError ({expected_code}), none raised")
    codes = {v.code for v in world.raised_error.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected violation code {expected_code!r}, got {sorted(codes)}")
    gap_types = {g.gap_type for g in world.raised_error.gaps}
    if expected_code not in gap_types:
        raise AssertionError(f"Expected continuity gap {expected_code!r}, got {sorted(gap_types)}")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected request (state corruption)")


def step_then_fails_closed_with_violation(
    world: ContinuityScenarioWorld, expected_code: str
) -> None:
    if world.raised_error is None:
        raise AssertionError(f"Expected ContinuityValidationError ({expected_code}), none raised")
    codes = {v.code for v in world.raised_error.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected violation code {expected_code!r}, got {sorted(codes)}")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected request (state corruption)")


STEP_REGISTRY: tuple[tuple[re.Pattern[str], Any], ...] = (
    (
        re.compile(r'^the BDAT-BA continuity catalog domain follows choreography reference "([^"]+)"$'),
        step_given_choreography,
    ),
    (
        re.compile(r'^a valid service continuity catalog request for "([^"]+)" is processed$'),
        step_when_valid_request_processed,
    ),
    (
        re.compile(r'^the continuity operation completes atomically and records an auditable outcome$'),
        step_then_atomic_and_auditable,
    ),
    (
        re.compile(r'^a malformed or out-of-policy continuity catalog request for "([^"]+)"$'),
        step_given_malformed_request,
    ),
    (
        re.compile(r'^a continuity catalog request for "([^"]+)" where RTO exceeds MTPD$'),
        step_given_rto_exceeds_mtpd_request,
    ),
    (
        re.compile(r'^a continuity catalog request for "([^"]+)" with an unsupported tier-0 failover mode$'),
        step_given_bad_tier0_failover_request,
    ),
    (
        re.compile(r'^a continuity catalog request for "([^"]+)" with insufficient backup regions for tier-0$'),
        step_given_insufficient_backup_regions_request,
    ),
    (
        re.compile(r'^a continuity catalog request for "([^"]+)" with choreography reference "([^"]+)"$'),
        step_given_bad_choreography_request,
    ),
    (
        re.compile(r'^a continuity catalog request for "([^"]+)" containing a personal identifier in owner metadata$'),
        step_given_personal_identifier_request,
    ),
    (
        re.compile(r'^the BDAT-BA continuity catalog domain validates the request$'),
        step_when_domain_validates_request,
    ),
    (
        re.compile(r'^continuity validation fails closed with explicit gaps and zero state corruption$'),
        step_then_fails_closed_with_explicit_gaps,
    ),
    (
        re.compile(r'^continuity validation fails closed with gap code "([^"]+)" and zero state corruption$'),
        step_then_fails_closed_with_gap,
    ),
    (
        re.compile(r'^continuity validation fails closed with violation code "([^"]+)" and zero state corruption$'),
        step_then_fails_closed_with_violation,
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
