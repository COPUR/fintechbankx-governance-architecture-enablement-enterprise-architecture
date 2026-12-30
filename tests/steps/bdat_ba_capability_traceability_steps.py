"""Executable Gherkin step definitions for PLT-779 BDAT-BA capability-to-service traceability."""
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
from bdat_ba.models import TraceabilityOutcome, TraceabilityValidationError
from bdat_ba.service import CapabilityTraceabilityService
from bdat_ba.store import AtomicTraceabilityStore, StoreSnapshot


def build_valid_payload(card_id: str, choreography_ref: str = "docs/README.md") -> dict[str, Any]:
    """Build a canonical FinTechBankX capability-to-service traceability request."""
    return {
        "request_id": f"REQ-{card_id}-001",
        "card_id": card_id,
        "choreography_ref": choreography_ref,
        "actor_role": "Architecture Enablement Squad",
        "services": [
            {
                "service_id": "svc-payment-initiation",
                "name": "Payment Initiation and Settlement Service",
                "repo_slug": "fintechbankx-payments-initiation-settlement-service",
                "owner": "Payment Orchestration Squad",
                "bounded_context": "payments",
                "data_owner": "Payment Context Service",
            },
            {
                "service_id": "svc-consent-authorization",
                "name": "Consent and Authorization Service",
                "repo_slug": "fintechbankx-openfinance-consent-authorization-service",
                "owner": "Consent and Authorization Squad",
                "bounded_context": "openfinance",
                "data_owner": "Open Finance Context Service",
            },
        ],
        "capabilities": [
            {
                "capability_id": "CAP-PAYMENTS-01",
                "name": "Payment Initiation and Settlement",
                "bdat_layer": "business",
                "owner": "Lending and Money Movement Tribe",
                "supporting_service_ids": ["svc-payment-initiation"],
                "criticality": "tier-0",
            },
            {
                "capability_id": "CAP-OPENFINANCE-01",
                "name": "Open Finance Data Sharing",
                "bdat_layer": "application",
                "owner": "Open Finance Tribe",
                "supporting_service_ids": ["svc-consent-authorization"],
                "criticality": "tier-0",
            },
        ],
    }


@dataclass
class ScenarioWorld:
    """Mutable per-scenario execution context bound to real BDAT-BA service objects."""

    repo_root: pathlib.Path = field(default_factory=lambda: ROOT)
    choreography_ref: str = "docs/README.md"
    store: AtomicTraceabilityStore = field(default_factory=AtomicTraceabilityStore)
    log_buffer: io.StringIO = field(default_factory=io.StringIO)
    service: CapabilityTraceabilityService | None = None
    payload: dict[str, Any] | None = None
    snapshot_before: StoreSnapshot | None = None
    outcome: TraceabilityOutcome | None = None
    raised_error: TraceabilityValidationError | None = None

    def ensure_service(self) -> CapabilityTraceabilityService:
        if self.service is None:
            config = TraceabilityConfig.from_env(
                {
                    "BDAT_BA_REPO_ROOT": str(self.repo_root),
                    "BDAT_BA_CHOREOGRAPHY_REF": self.choreography_ref,
                    "BDAT_BA_STRICT_MODE": "true",
                }
            )
            self.service = CapabilityTraceabilityService(
                config=config,
                store=self.store,
                log_stream=self.log_buffer,
            )
        return self.service


def step_given_choreography(world: ScenarioWorld, choreography_ref: str) -> None:
    world.choreography_ref = choreography_ref
    svc = world.ensure_service()
    ref_path = (world.repo_root / choreography_ref).resolve()
    if not ref_path.is_file():
        raise AssertionError(f"Choreography reference does not exist: {choreography_ref}")
    # Seed a baseline record so subsequent negative checks can also prove zero corruption
    baseline = build_valid_payload("PLT-770", choreography_ref)
    baseline["request_id"] = "REQ-BASELINE-000"
    baseline["capabilities"][0]["capability_id"] = "CAP-BASELINE-01"
    baseline["capabilities"][1]["capability_id"] = "CAP-BASELINE-02"
    svc.process_request(baseline)
    world.snapshot_before = world.store.snapshot()


def step_when_valid_request_processed(world: ScenarioWorld, card_id: str) -> None:
    svc = world.ensure_service()
    world.payload = build_valid_payload(card_id, world.choreography_ref)
    world.snapshot_before = world.store.snapshot()
    world.outcome = svc.process_request(world.payload)


def step_then_atomic_and_auditable(world: ScenarioWorld) -> None:
    if world.outcome is None:
        raise AssertionError("Expected a TraceabilityOutcome but none was produced")
    if world.outcome.status != "RECORDED":
        raise AssertionError(f"Expected status RECORDED, got {world.outcome.status!r}")
    if world.outcome.capabilities_recorded != 2 or world.outcome.services_recorded != 2:
        raise AssertionError(f"Unexpected counts in outcome: {world.outcome}")
    audit = world.outcome.audit_record
    if not audit.audit_id.startswith("AUD-") or len(audit.evidence_sha256) != 64:
        raise AssertionError(f"Invalid audit record metadata: {audit}")
    if world.store.get_capability("CAP-PAYMENTS-01") is None:
        raise AssertionError("CAP-PAYMENTS-01 was not committed atomically to store")
    if world.store.get_service("svc-payment-initiation") is None:
        raise AssertionError("svc-payment-initiation was not committed atomically to store")
    records = world.store.audit_records()
    if audit not in records:
        raise AssertionError("Audit record missing from immutable audit trail")
    log_lines = [line for line in world.log_buffer.getvalue().splitlines() if line.strip()]
    if not log_lines:
        raise AssertionError("Expected structured JSON audit log line on log stream")
    parsed_log = json.loads(log_lines[-1])
    if parsed_log.get("audit_id") != audit.audit_id:
        raise AssertionError(f"Log stream audit_id mismatch: {parsed_log}")


def step_given_malformed_request(world: ScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_payload(card_id, world.choreography_ref)
    bad["capabilities"][0]["supporting_service_ids"] = []
    bad["capabilities"][0]["owner"] = ""
    world.payload = bad


def step_given_missing_owner_request(world: ScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_payload(card_id, world.choreography_ref)
    bad["capabilities"][1]["owner"] = "   "
    world.payload = bad


def step_given_unknown_service_request(world: ScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_payload(card_id, world.choreography_ref)
    bad["capabilities"][0]["supporting_service_ids"] = ["svc-nonexistent-catalog-entry"]
    world.payload = bad


def step_given_bad_choreography_request(
    world: ScenarioWorld, card_id: str, choreography_ref: str
) -> None:
    step_given_choreography(world, "docs/README.md")
    bad = build_valid_payload(card_id, choreography_ref)
    world.payload = bad


def step_given_personal_identifier_request(world: ScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, "docs/README.md")
    bad = build_valid_payload(card_id, "docs/README.md")
    bad["capabilities"][0]["owner"] = "person.name@example.com"
    world.payload = bad


def step_when_domain_validates_request(world: ScenarioWorld) -> None:
    svc = world.ensure_service()
    world.snapshot_before = world.store.snapshot()
    try:
        svc.process_request(copy.deepcopy(world.payload))
    except TraceabilityValidationError as exc:
        world.raised_error = exc


def step_then_fails_closed_no_corruption(world: ScenarioWorld) -> None:
    if world.raised_error is None:
        raise AssertionError("Expected TraceabilityValidationError, but request succeeded")
    if not world.raised_error.violations:
        raise AssertionError("Expected explicit validation violations in error")
    if not world.raised_error.gaps:
        raise AssertionError("Expected explicit traceability gaps in error")
    gap_types = {g.gap_type for g in world.raised_error.gaps}
    if "MISSING_SUPPORTING_SERVICE" not in gap_types or "MISSING_OWNER" not in gap_types:
        raise AssertionError(f"Expected missing service and owner gaps, got {gap_types}")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected request (state corruption)")


def step_then_fails_closed_with_gap(world: ScenarioWorld, expected_code: str) -> None:
    if world.raised_error is None:
        raise AssertionError(f"Expected TraceabilityValidationError ({expected_code}), none raised")
    codes = {v.code for v in world.raised_error.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected violation code {expected_code!r}, got {sorted(codes)}")
    if not world.raised_error.gaps:
        raise AssertionError("Expected at least one recorded TraceabilityGap")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected request (state corruption)")


def step_then_fails_closed_with_violation(world: ScenarioWorld, expected_code: str) -> None:
    if world.raised_error is None:
        raise AssertionError(f"Expected TraceabilityValidationError ({expected_code}), none raised")
    codes = {v.code for v in world.raised_error.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected violation code {expected_code!r}, got {sorted(codes)}")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected request (state corruption)")


STEP_REGISTRY: tuple[tuple[re.Pattern[str], Any], ...] = (
    (
        re.compile(r'^the BDAT-BA service domain follows choreography reference "([^"]+)"$'),
        step_given_choreography,
    ),
    (
        re.compile(r'^a valid domain request for "([^"]+)" is processed$'),
        step_when_valid_request_processed,
    ),
    (
        re.compile(r'^the operation completes atomically and records an auditable outcome$'),
        step_then_atomic_and_auditable,
    ),
    (
        re.compile(r'^a malformed or out-of-policy request for "([^"]+)"$'),
        step_given_malformed_request,
    ),
    (
        re.compile(r'^a capability traceability request for "([^"]+)" missing an accountable capability owner$'),
        step_given_missing_owner_request,
    ),
    (
        re.compile(r'^a capability traceability request for "([^"]+)" referencing an unknown service ID$'),
        step_given_unknown_service_request,
    ),
    (
        re.compile(r'^a capability traceability request for "([^"]+)" with choreography reference "([^"]+)"$'),
        step_given_bad_choreography_request,
    ),
    (
        re.compile(r'^a capability traceability request for "([^"]+)" containing a personal identifier in owner metadata$'),
        step_given_personal_identifier_request,
    ),
    (
        re.compile(r'^the BDAT-BA domain validates the request$'),
        step_when_domain_validates_request,
    ),
    (
        re.compile(r'^it fails closed with an explicit error and zero state corruption$'),
        step_then_fails_closed_no_corruption,
    ),
    (
        re.compile(r'^it fails closed with gap code "([^"]+)" and zero state corruption$'),
        step_then_fails_closed_with_gap,
    ),
    (
        re.compile(r'^it fails closed with violation code "([^"]+)" and zero state corruption$'),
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


def execute_step(world: ScenarioWorld, step_text: str) -> None:
    """Match and invoke a single step definition against the ScenarioWorld."""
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
        world = ScenarioWorld()
        for step_text in steps_list:
            execute_step(world, step_text)
        results.append({"scenario": name, "steps": len(steps_list), "status": "passed"})
    return results
