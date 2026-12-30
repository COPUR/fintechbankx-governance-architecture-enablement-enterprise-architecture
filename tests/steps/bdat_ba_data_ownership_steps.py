"""Executable Gherkin step definitions for PLT-768 BDAT-BA business entity data ownership idempotency."""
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
from bdat_ba.data_ownership_models import (
    DataOwnershipOutcome,
    DataOwnershipValidationError,
)
from bdat_ba.data_ownership_service import BusinessDataOwnershipService
from bdat_ba.data_ownership_store import (
    AtomicDataOwnershipStore,
    DataOwnershipStoreSnapshot,
)


def build_valid_data_ownership_payload(
    card_id: str,
    idempotency_key: str = "IDEM-PLT-768-001",
    choreography_ref: str = "docs/README.md",
) -> dict[str, Any]:
    """Build a canonical FinTechBankX business entity and data ownership alignment request."""
    return {
        "request_id": f"REQ-{card_id}-{idempotency_key[-3:]}",
        "idempotency_key": idempotency_key,
        "card_id": card_id,
        "choreography_ref": choreography_ref,
        "actor_role": "Enterprise Data Architecture Squad",
        "entities": [
            {
                "entity_id": "ENT-PAYMENT-01",
                "name": "Payment",
                "bounded_context": "payments",
                "owning_service_id": "svc-payment-initiation",
                "data_owner": "Payment Orchestration Squad",
                "schema_name": "payment_transactions",
                "access_mode": "api_and_events",
                "classification": "restricted",
            },
            {
                "entity_id": "ENT-CONSENT-01",
                "name": "Consent",
                "bounded_context": "openfinance",
                "owning_service_id": "svc-consent-authorization",
                "data_owner": "Consent and Authorization Squad",
                "schema_name": "open_finance_consent",
                "access_mode": "api_and_events",
                "classification": "confidential",
            },
        ],
    }


@dataclass
class DataOwnershipWorld:
    """Mutable per-scenario context bound to real BDAT-BA data ownership service objects."""

    repo_root: pathlib.Path = field(default_factory=lambda: ROOT)
    choreography_ref: str = "docs/README.md"
    store: AtomicDataOwnershipStore = field(default_factory=AtomicDataOwnershipStore)
    log_buffer: io.StringIO = field(default_factory=io.StringIO)
    service: BusinessDataOwnershipService | None = None
    payload: dict[str, Any] | None = None
    snapshot_before: DataOwnershipStoreSnapshot | None = None
    first_outcome: DataOwnershipOutcome | None = None
    replay_outcome: DataOwnershipOutcome | None = None
    raised_error: DataOwnershipValidationError | None = None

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


def step_given_choreography(world: DataOwnershipWorld, choreography_ref: str) -> None:
    world.choreography_ref = choreography_ref
    svc = world.ensure_service()
    ref_path = (world.repo_root / choreography_ref).resolve()
    if not ref_path.is_file():
        raise AssertionError(f"Choreography reference does not exist: {choreography_ref}")
    baseline = {
        "request_id": "REQ-BASELINE-DATA-000",
        "idempotency_key": "IDEM-BASELINE-DATA-000",
        "card_id": "PLT-760",
        "choreography_ref": choreography_ref,
        "actor_role": "Enterprise Data Architecture Squad",
        "entities": [
            {
                "entity_id": "ENT-LOAN-BASELINE-01",
                "name": "LoanAccount",
                "bounded_context": "lending",
                "owning_service_id": "svc-loan-servicing",
                "data_owner": "Lending Core Squad",
                "schema_name": "loan_accounts",
                "access_mode": "api_and_events",
                "classification": "confidential",
            }
        ],
    }
    svc.process_request(baseline)
    world.snapshot_before = world.store.snapshot()


def step_when_valid_request_processed(
    world: DataOwnershipWorld, card_id: str, idempotency_key: str
) -> None:
    svc = world.ensure_service()
    world.payload = build_valid_data_ownership_payload(
        card_id, idempotency_key=idempotency_key, choreography_ref=world.choreography_ref
    )
    world.first_outcome = svc.process_request(copy.deepcopy(world.payload))
    world.snapshot_before = world.store.snapshot()


def step_when_same_request_replayed(
    world: DataOwnershipWorld, card_id: str, idempotency_key: str
) -> None:
    svc = world.ensure_service()
    replay_payload = build_valid_data_ownership_payload(
        card_id, idempotency_key=idempotency_key, choreography_ref=world.choreography_ref
    )
    world.replay_outcome = svc.process_request(replay_payload)


def step_then_replay_returns_original_without_duplication(world: DataOwnershipWorld) -> None:
    if world.first_outcome is None or world.replay_outcome is None:
        raise AssertionError("Expected both initial and replay DataOwnershipOutcome instances")
    if world.first_outcome.status != "RECORDED" or world.first_outcome.idempotent_replay:
        raise AssertionError(f"Initial outcome must be RECORDED non-replay, got {world.first_outcome}")
    if world.replay_outcome.status != "REPLAYED" or not world.replay_outcome.idempotent_replay:
        raise AssertionError(f"Replay outcome must be REPLAYED, got {world.replay_outcome}")
    if world.replay_outcome.audit_record != world.first_outcome.audit_record:
        raise AssertionError("Replay did not return the exact original AuditRecord")
    if world.replay_outcome.payload_sha256 != world.first_outcome.payload_sha256:
        raise AssertionError("Replay payload digest mismatch")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Idempotent replay mutated store state (duplicate mutation detected)")
    log_lines = [line for line in world.log_buffer.getvalue().splitlines() if line.strip()]
    parsed = json.loads(log_lines[-1])
    if parsed.get("event") != "bdat_ba.data_ownership.replayed":
        raise AssertionError(f"Expected replay audit event on log stream, got {parsed}")


def step_given_committed_request(
    world: DataOwnershipWorld, card_id: str, idempotency_key: str
) -> None:
    step_when_valid_request_processed(world, card_id, idempotency_key)


def step_when_modified_request_reuses_key(
    world: DataOwnershipWorld, card_id: str, idempotency_key: str
) -> None:
    svc = world.ensure_service()
    modified = build_valid_data_ownership_payload(
        card_id, idempotency_key=idempotency_key, choreography_ref=world.choreography_ref
    )
    modified["entities"][0]["data_owner"] = "Alternative Governance Squad"
    world.snapshot_before = world.store.snapshot()
    try:
        svc.process_request(modified)
    except DataOwnershipValidationError as exc:
        world.raised_error = exc


def step_given_missing_idempotency_key(world: DataOwnershipWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_data_ownership_payload(card_id, choreography_ref=world.choreography_ref)
    bad["idempotency_key"] = "   "
    world.payload = bad


def step_given_shared_schema_request(world: DataOwnershipWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_data_ownership_payload(card_id, choreography_ref=world.choreography_ref)
    bad["entities"][1]["schema_name"] = bad["entities"][0]["schema_name"]
    world.payload = bad


def step_given_direct_db_access_request(world: DataOwnershipWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_data_ownership_payload(card_id, choreography_ref=world.choreography_ref)
    bad["entities"][0]["access_mode"] = "direct_db"
    world.payload = bad


def step_given_personal_identifier_request(world: DataOwnershipWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_data_ownership_payload(card_id, choreography_ref=world.choreography_ref)
    bad["entities"][0]["data_owner"] = "architect.person@example.com"
    world.payload = bad


def step_when_domain_validates_request(world: DataOwnershipWorld) -> None:
    svc = world.ensure_service()
    world.snapshot_before = world.store.snapshot()
    try:
        svc.process_request(copy.deepcopy(world.payload))
    except DataOwnershipValidationError as exc:
        world.raised_error = exc


def step_then_fails_closed_with_violation(
    world: DataOwnershipWorld, expected_code: str
) -> None:
    if world.raised_error is None:
        raise AssertionError(
            f"Expected DataOwnershipValidationError ({expected_code}), none raised"
        )
    codes = {v.code for v in world.raised_error.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected violation code {expected_code!r}, got {sorted(codes)}")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected request (state corruption)")


STEP_REGISTRY: tuple[tuple[re.Pattern[str], Any], ...] = (
    (
        re.compile(r'^the BDAT-BA data ownership domain follows choreography reference "([^"]+)"$'),
        step_given_choreography,
    ),
    (
        re.compile(
            r'^a valid data ownership alignment request for "([^"]+)" with idempotency key "([^"]+)" is processed$'
        ),
        step_when_valid_request_processed,
    ),
    (
        re.compile(
            r'^the same data ownership alignment request for "([^"]+)" with idempotency key "([^"]+)" is replayed$'
        ),
        step_when_same_request_replayed,
    ),
    (
        re.compile(r'^the replay returns the original auditable outcome with zero duplicate mutations$'),
        step_then_replay_returns_original_without_duplication,
    ),
    (
        re.compile(
            r'^a valid data ownership alignment request for "([^"]+)" with idempotency key "([^"]+)" has been committed$'
        ),
        step_given_committed_request,
    ),
    (
        re.compile(
            r'^a modified data ownership alignment request for "([^"]+)" reuses idempotency key "([^"]+)"$'
        ),
        step_when_modified_request_reuses_key,
    ),
    (
        re.compile(r'^a data ownership alignment request for "([^"]+)" missing an idempotency key$'),
        step_given_missing_idempotency_key,
    ),
    (
        re.compile(
            r'^a data ownership alignment request for "([^"]+)" where two services claim the same schema$'
        ),
        step_given_shared_schema_request,
    ),
    (
        re.compile(
            r'^a data ownership alignment request for "([^"]+)" declaring direct database access$'
        ),
        step_given_direct_db_access_request,
    ),
    (
        re.compile(
            r'^a data ownership alignment request for "([^"]+)" containing a personal identifier in data owner metadata$'
        ),
        step_given_personal_identifier_request,
    ),
    (
        re.compile(r'^the BDAT-BA data ownership domain validates the request$'),
        step_when_domain_validates_request,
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


def execute_step(world: DataOwnershipWorld, step_text: str) -> None:
    """Match and invoke a single step definition against the DataOwnershipWorld."""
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
        world = DataOwnershipWorld()
        for step_text in steps_list:
            execute_step(world, step_text)
        results.append({"scenario": name, "steps": len(steps_list), "status": "passed"})
    return results
