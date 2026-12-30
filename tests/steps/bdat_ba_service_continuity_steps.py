"""Executable Gherkin step definitions for PLT-770 BDAT-BA service continuity catalog idempotency."""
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
from bdat_ba.continuity_models import (
    ContinuityOutcome,
    ContinuityValidationError,
    IdempotencyConflictError,
)
from bdat_ba.continuity_service import ServiceContinuityCatalogService
from bdat_ba.continuity_store import AtomicContinuityStore, ContinuityStoreSnapshot


def build_valid_continuity_payload(
    card_id: str,
    idempotency_key: str = "IDEM-PLT-770-001",
    choreography_ref: str = "docs/README.md",
) -> dict[str, Any]:
    """Build a canonical FinTechBankX banking service continuity requirements request."""
    return {
        "request_id": f"REQ-{card_id}-001",
        "idempotency_key": idempotency_key,
        "card_id": card_id,
        "choreography_ref": choreography_ref,
        "actor_role": "Architecture Enablement Squad",
        "requirements": [
            {
                "requirement_id": "CONT-PAYMENTS-01",
                "service_id": "svc-payment-initiation",
                "service_name": "Payment Initiation and Settlement Service",
                "capability_id": "CAP-PAYMENTS-01",
                "continuity_tier": "tier-0",
                "rto_minutes": 10,
                "rpo_minutes": 1,
                "failover_mode": "active-active",
                "owner": "Payment Orchestration Squad",
                "recovery_runbook_ref": "docs/README.md",
            },
            {
                "requirement_id": "CONT-OPENFINANCE-01",
                "service_id": "svc-consent-authorization",
                "service_name": "Consent and Authorization Service",
                "capability_id": "CAP-OPENFINANCE-01",
                "continuity_tier": "tier-1",
                "rto_minutes": 30,
                "rpo_minutes": 5,
                "failover_mode": "active-passive",
                "owner": "Consent and Authorization Squad",
                "recovery_runbook_ref": "docs/README.md",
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
    first_outcome: ContinuityOutcome | None = None
    replay_outcome: ContinuityOutcome | None = None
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
    baseline = build_valid_continuity_payload(
        card_id="PLT-770",
        idempotency_key="IDEM-BASELINE-000",
        choreography_ref=choreography_ref,
    )
    baseline["request_id"] = "REQ-CONT-BASELINE-000"
    baseline["requirements"][0]["requirement_id"] = "CONT-BASELINE-01"
    baseline["requirements"][0]["service_id"] = "svc-baseline-ledger"
    baseline["requirements"][1]["requirement_id"] = "CONT-BASELINE-02"
    baseline["requirements"][1]["service_id"] = "svc-baseline-audit"
    svc.process_request(baseline)
    world.snapshot_before = world.store.snapshot()


def step_given_recorded_request(
    world: ContinuityScenarioWorld, card_id: str, idempotency_key: str
) -> None:
    svc = world.ensure_service()
    initial = build_valid_continuity_payload(
        card_id=card_id,
        idempotency_key=idempotency_key,
        choreography_ref=world.choreography_ref,
    )
    world.first_outcome = svc.process_request(initial)
    world.snapshot_before = world.store.snapshot()


def step_when_submitted_twice_identical(
    world: ContinuityScenarioWorld, card_id: str, idempotency_key: str
) -> None:
    svc = world.ensure_service()
    payload = build_valid_continuity_payload(
        card_id=card_id,
        idempotency_key=idempotency_key,
        choreography_ref=world.choreography_ref,
    )
    world.first_outcome = svc.process_request(copy.deepcopy(payload))
    world.snapshot_before = world.store.snapshot()
    world.replay_outcome = svc.process_request(copy.deepcopy(payload))


def step_then_atomic_and_idempotent_replay(world: ContinuityScenarioWorld) -> None:
    if world.first_outcome is None or world.replay_outcome is None:
        raise AssertionError("Expected both initial and replayed ContinuityOutcome instances")
    if world.first_outcome.status != "RECORDED" or world.first_outcome.idempotent_replay:
        raise AssertionError(f"Unexpected initial outcome: {world.first_outcome}")
    if world.replay_outcome.status != "REPLAYED" or not world.replay_outcome.idempotent_replay:
        raise AssertionError(f"Unexpected replay outcome: {world.replay_outcome}")
    if world.replay_outcome.audit_record != world.first_outcome.audit_record:
        raise AssertionError("Replay did not return the exact original immutable audit record")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Idempotent replay mutated store state or duplicated audit records")
    log_lines = [
        json.loads(line)
        for line in world.log_buffer.getvalue().splitlines()
        if line.strip()
    ]
    events = [entry.get("event") for entry in log_lines]
    if "bdat_ba.continuity.recorded" not in events or "bdat_ba.continuity.replayed" not in events:
        raise AssertionError(f"Expected recorded and replayed audit log events, got {events}")


def step_when_mutated_reuses_key(
    world: ContinuityScenarioWorld, card_id: str, idempotency_key: str
) -> None:
    svc = world.ensure_service()
    mutated = build_valid_continuity_payload(
        card_id=card_id,
        idempotency_key=idempotency_key,
        choreography_ref=world.choreography_ref,
    )
    mutated["requirements"][0]["rto_minutes"] = 5
    world.snapshot_before = world.store.snapshot()
    try:
        svc.process_request(mutated)
    except ContinuityValidationError as exc:
        world.raised_error = exc


def step_then_fails_closed_with_conflict(
    world: ContinuityScenarioWorld, expected_code: str
) -> None:
    if not isinstance(world.raised_error, IdempotencyConflictError):
        raise AssertionError(
            f"Expected IdempotencyConflictError ({expected_code}), got {world.raised_error!r}"
        )
    codes = {v.code for v in world.raised_error.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected violation code {expected_code!r}, got {sorted(codes)}")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after idempotency conflict (state corruption)")


def step_given_missing_idempotency_key(world: ContinuityScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_continuity_payload(card_id=card_id, choreography_ref=world.choreography_ref)
    bad["idempotency_key"] = "   "
    world.payload = bad


def step_given_rto_exceeds_tier_limit(world: ContinuityScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_continuity_payload(card_id=card_id, choreography_ref=world.choreography_ref)
    bad["requirements"][0]["continuity_tier"] = "tier-0"
    bad["requirements"][0]["rto_minutes"] = 120
    world.payload = bad


def step_given_missing_continuity_owner(world: ContinuityScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_continuity_payload(card_id=card_id, choreography_ref=world.choreography_ref)
    bad["requirements"][1]["owner"] = ""
    world.payload = bad


def step_given_personal_identifier_request(world: ContinuityScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_continuity_payload(card_id=card_id, choreography_ref=world.choreography_ref)
    bad["requirements"][0]["owner"] = "person.name@example.com"
    world.payload = bad


def step_when_domain_validates_request(world: ContinuityScenarioWorld) -> None:
    svc = world.ensure_service()
    world.snapshot_before = world.store.snapshot()
    try:
        svc.process_request(copy.deepcopy(world.payload))
    except ContinuityValidationError as exc:
        world.raised_error = exc


def step_then_fails_closed_with_gap(
    world: ContinuityScenarioWorld, expected_code: str
) -> None:
    if world.raised_error is None:
        raise AssertionError(f"Expected ContinuityValidationError ({expected_code}), none raised")
    codes = {v.code for v in world.raised_error.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected violation code {expected_code!r}, got {sorted(codes)}")
    if not world.raised_error.gaps:
        raise AssertionError("Expected at least one recorded ContinuityGap")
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
        re.compile(
            r'^the BDAT-BA continuity catalog domain follows choreography reference "([^"]+)"$'
        ),
        step_given_choreography,
    ),
    (
        re.compile(
            r'^a valid continuity catalog request for "([^"]+)" with idempotency key "([^"]+)" has been recorded$'
        ),
        step_given_recorded_request,
    ),
    (
        re.compile(
            r'^a valid continuity catalog request for "([^"]+)" with idempotency key "([^"]+)" is submitted twice with identical payload$'
        ),
        step_when_submitted_twice_identical,
    ),
    (
        re.compile(
            r'^the first submission commits atomically and the replay returns the same audit record with zero duplicate state$'
        ),
        step_then_atomic_and_idempotent_replay,
    ),
    (
        re.compile(
            r'^a mutated continuity catalog request for "([^"]+)" reuses idempotency key "([^"]+)"$'
        ),
        step_when_mutated_reuses_key,
    ),
    (
        re.compile(
            r'^it fails closed with conflict code "([^"]+)" and zero state corruption$'
        ),
        step_then_fails_closed_with_conflict,
    ),
    (
        re.compile(
            r'^a continuity catalog request for "([^"]+)" missing an idempotency key$'
        ),
        step_given_missing_idempotency_key,
    ),
    (
        re.compile(
            r'^a continuity catalog request for "([^"]+)" whose tier-0 requirement exceeds the RTO ceiling$'
        ),
        step_given_rto_exceeds_tier_limit,
    ),
    (
        re.compile(
            r'^a continuity catalog request for "([^"]+)" missing an accountable continuity owner$'
        ),
        step_given_missing_continuity_owner,
    ),
    (
        re.compile(
            r'^a continuity catalog request for "([^"]+)" containing a personal identifier in owner metadata$'
        ),
        step_given_personal_identifier_request,
    ),
    (
        re.compile(r'^the BDAT-BA continuity domain validates the request$'),
        step_when_domain_validates_request,
    ),
    (
        re.compile(
            r'^it fails closed with continuity gap code "([^"]+)" and zero state corruption$'
        ),
        step_then_fails_closed_with_gap,
    ),
    (
        re.compile(
            r'^it fails closed with violation code "([^"]+)" and zero state corruption$'
        ),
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
