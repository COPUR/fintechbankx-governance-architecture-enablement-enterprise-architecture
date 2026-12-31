"""Executable Gherkin step definitions for PLT-805 BDAT-BA business entity and data ownership concurrency."""
from __future__ import annotations

import copy
import io
import json
import pathlib
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bdat_ba.config import TraceabilityConfig
from bdat_ba.models import TraceabilityValidationError
from bdat_ba.ownership_models import OwnershipConflictError, OwnershipOutcome
from bdat_ba.ownership_service import BusinessDataOwnershipService
from bdat_ba.ownership_store import ConcurrentOwnershipStore, OwnershipStoreSnapshot

CANONICAL_BANKING_ENTITIES: tuple[dict[str, Any], ...] = (
    {
        "entity_id": "ENT-LOAN-ACCOUNT",
        "entity_name": "LoanAccount",
        "bounded_context": "lending",
        "owner_service_id": "svc-ln-loan-lifecycle",
        "owner_role": "Loan Lifecycle Squad",
        "data_store": "db_ln_loan_lifecycle",
        "schema_name": "sc_ln_loan_lifecycle",
        "access_policy": "api_and_events",
        "data_classification": "regulated_financial",
        "expected_version": 0,
    },
    {
        "entity_id": "ENT-PAYMENT-ORDER",
        "entity_name": "Payment",
        "bounded_context": "payments",
        "owner_service_id": "svc-pay-initiation-settlement",
        "owner_role": "Payment Orchestration Squad",
        "data_store": "db_pay_initiation",
        "schema_name": "sc_pay_initiation",
        "access_policy": "api_and_events",
        "data_classification": "regulated_financial",
        "expected_version": 0,
    },
    {
        "entity_id": "ENT-OPENFINANCE-CONSENT",
        "entity_name": "Consent",
        "bounded_context": "openfinance",
        "owner_service_id": "svc-of-consent-authorization",
        "owner_role": "Consent and Authorization Squad",
        "data_store": "db_of_consent",
        "schema_name": "sc_of_consent",
        "access_policy": "api_and_events",
        "data_classification": "confidential",
        "expected_version": 0,
    },
    {
        "entity_id": "ENT-CUSTOMER-PROFILE",
        "entity_name": "CustomerProfile",
        "bounded_context": "customer",
        "owner_service_id": "svc-cus-profile-kyc",
        "owner_role": "Customer and KYC Squad",
        "data_store": "db_cus_profile_kyc",
        "schema_name": "sc_cus_profile_kyc",
        "access_policy": "api_and_events",
        "data_classification": "restricted_pii",
        "expected_version": 0,
    },
    {
        "entity_id": "ENT-RISK-DECISION",
        "entity_name": "RiskAssessment",
        "bounded_context": "risk",
        "owner_service_id": "svc-rsk-decisioning",
        "owner_role": "Risk and Compliance Decisioning Squad",
        "data_store": "db_rsk_decisioning",
        "schema_name": "sc_rsk_decisioning",
        "access_policy": "events",
        "data_classification": "confidential",
        "expected_version": 0,
    },
    {
        "entity_id": "ENT-COMPLIANCE-AUDIT",
        "entity_name": "AuditRecord",
        "bounded_context": "compliance",
        "owner_service_id": "svc-cmp-evidence",
        "owner_role": "Risk and Compliance Decisioning Squad",
        "data_store": "db_cmp_evidence",
        "schema_name": "sc_cmp_evidence",
        "access_policy": "api",
        "data_classification": "regulated_financial",
        "expected_version": 0,
    },
)


def build_valid_ownership_payload(
    card_id: str,
    *,
    request_id: str | None = None,
    choreography_ref: str = "docs/README.md",
    entities: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a canonical FinTechBankX business entity and data ownership alignment request."""
    selected = copy.deepcopy(entities) if entities is not None else [copy.deepcopy(CANONICAL_BANKING_ENTITIES[0])]
    return {
        "request_id": request_id or f"REQ-{card_id}-OWN-001",
        "card_id": card_id,
        "choreography_ref": choreography_ref,
        "actor_role": "Data Architecture Guild",
        "entities": selected,
    }


@dataclass
class OwnershipScenarioWorld:
    """Mutable per-scenario execution context bound to real BDAT-BA ownership concurrency objects."""

    repo_root: pathlib.Path = field(default_factory=lambda: ROOT)
    choreography_ref: str = "docs/README.md"
    lock_timeout_seconds: float = 5.0
    store: ConcurrentOwnershipStore = field(default_factory=ConcurrentOwnershipStore)
    log_buffer: io.StringIO = field(default_factory=io.StringIO)
    service: BusinessDataOwnershipService | None = None
    payload: dict[str, Any] | None = None
    snapshot_before: OwnershipStoreSnapshot | None = None
    outcomes: list[OwnershipOutcome] = field(default_factory=list)
    errors: list[TraceabilityValidationError] = field(default_factory=list)
    lock_holder_thread: threading.Thread | None = None
    lock_release_event: threading.Event | None = None

    def ensure_service(self) -> BusinessDataOwnershipService:
        if self.service is None:
            config = TraceabilityConfig.from_env(
                {
                    "BDAT_BA_REPO_ROOT": str(self.repo_root),
                    "BDAT_BA_CHOREOGRAPHY_REF": self.choreography_ref,
                    "BDAT_BA_STRICT_MODE": "true",
                    "BDAT_BA_LOCK_TIMEOUT_SECONDS": str(self.lock_timeout_seconds),
                }
            )
            self.service = BusinessDataOwnershipService(
                config=config,
                store=self.store,
                log_stream=self.log_buffer,
            )
        return self.service

    def release_background_lock(self) -> None:
        if self.lock_release_event is not None:
            self.lock_release_event.set()
        if self.lock_holder_thread is not None:
            self.lock_holder_thread.join(timeout=5.0)
            self.lock_holder_thread = None
            self.lock_release_event = None


def _run_concurrent_batch(
    service: BusinessDataOwnershipService,
    payloads: list[dict[str, Any]],
) -> tuple[list[OwnershipOutcome], list[TraceabilityValidationError]]:
    barrier = threading.Barrier(len(payloads))
    outcomes: list[OwnershipOutcome] = []
    errors: list[TraceabilityValidationError] = []
    result_lock = threading.Lock()

    def _worker(req_payload: dict[str, Any]) -> None:
        barrier.wait(timeout=5.0)
        try:
            outcome = service.align_ownership(copy.deepcopy(req_payload))
            with result_lock:
                outcomes.append(outcome)
        except TraceabilityValidationError as exc:
            with result_lock:
                errors.append(exc)

    with ThreadPoolExecutor(max_workers=len(payloads)) as pool:
        futures = [pool.submit(_worker, item) for item in payloads]
        for fut in futures:
            fut.result(timeout=10.0)
    return outcomes, errors


def step_given_ownership_choreography(world: OwnershipScenarioWorld, choreography_ref: str) -> None:
    world.choreography_ref = choreography_ref
    world.ensure_service()
    ref_path = (world.repo_root / choreography_ref).resolve()
    if not ref_path.is_file():
        raise AssertionError(f"Choreography reference does not exist: {choreography_ref}")
    world.snapshot_before = world.store.snapshot()


def step_given_entity_registered_v1(
    world: OwnershipScenarioWorld, entity_id: str, owner_service_id: str
) -> None:
    svc = world.ensure_service()
    entity = copy.deepcopy(CANONICAL_BANKING_ENTITIES[0])
    entity["entity_id"] = entity_id
    entity["owner_service_id"] = owner_service_id
    entity["expected_version"] = 0
    seed = build_valid_ownership_payload(
        "PLT-805",
        request_id=f"REQ-SEED-{entity_id}",
        choreography_ref=world.choreography_ref,
        entities=[entity],
    )
    outcome = svc.align_ownership(seed)
    if outcome.entity_versions.get(entity_id) != 1:
        raise AssertionError(f"Expected seeded entity {entity_id} at version 1, got {outcome.entity_versions}")
    world.snapshot_before = world.store.snapshot()


def step_given_lock_held(world: OwnershipScenarioWorld, timeout_raw: str) -> None:
    world.lock_timeout_seconds = float(timeout_raw)
    world.service = None
    world.ensure_service()
    world.snapshot_before = world.store.snapshot()

    acquired = threading.Event()
    release = threading.Event()
    world.lock_release_event = release

    def _hold() -> None:
        with world.store.acquire_write_lock(timeout=2.0):
            acquired.set()
            release.wait(timeout=5.0)

    holder = threading.Thread(target=_hold, daemon=True)
    world.lock_holder_thread = holder
    holder.start()
    if not acquired.wait(timeout=2.0):
        raise AssertionError("Background lock holder failed to acquire write lock")


def step_when_concurrent_distinct_processed(
    world: OwnershipScenarioWorld, count_raw: str, card_id: str
) -> None:
    count = int(count_raw)
    svc = world.ensure_service()
    payloads = [
        build_valid_ownership_payload(
            card_id,
            request_id=f"REQ-{card_id}-DISTINCT-{idx + 1:03d}",
            choreography_ref=world.choreography_ref,
            entities=[copy.deepcopy(CANONICAL_BANKING_ENTITIES[idx])],
        )
        for idx in range(count)
    ]
    world.outcomes, world.errors = _run_concurrent_batch(svc, payloads)


def step_then_all_commit_contiguously(world: OwnershipScenarioWorld, count_raw: str) -> None:
    expected = int(count_raw)
    if world.errors:
        raise AssertionError(f"Expected zero errors, got: {world.errors}")
    if len(world.outcomes) != expected:
        raise AssertionError(f"Expected {expected} outcomes, got {len(world.outcomes)}")
    records = world.store.audit_records()
    sequences = [rec.sequence for rec in records]
    if sequences != list(range(1, expected + 1)):
        raise AssertionError(f"Expected contiguous sequences 1..{expected}, got {sequences}")
    for idx in range(expected):
        entity_id = CANONICAL_BANKING_ENTITIES[idx]["entity_id"]
        stored = world.store.get_entity(entity_id)
        if stored is None or stored.version != 1:
            raise AssertionError(f"Entity {entity_id} missing or wrong version after concurrent commit: {stored}")
    log_lines = [line for line in world.log_buffer.getvalue().splitlines() if line.strip()]
    if len(log_lines) < expected:
        raise AssertionError(f"Expected at least {expected} JSON log lines, got {len(log_lines)}")
    for line in log_lines:
        parsed = json.loads(line)
        if "event" not in parsed:
            raise AssertionError(f"Malformed structured log line: {parsed}")


def step_when_concurrent_same_entity_updates(
    world: OwnershipScenarioWorld,
    count_raw: str,
    card_id: str,
    entity_id: str,
    expected_version_raw: str,
) -> None:
    count = int(count_raw)
    expected_version = int(expected_version_raw)
    svc = world.ensure_service()
    payloads: list[dict[str, Any]] = []
    for idx in range(count):
        entity = copy.deepcopy(CANONICAL_BANKING_ENTITIES[0])
        entity["entity_id"] = entity_id
        entity["owner_role"] = f"Loan Lifecycle Squad Revision {idx + 1}"
        entity["expected_version"] = expected_version
        payloads.append(
            build_valid_ownership_payload(
                card_id,
                request_id=f"REQ-{card_id}-CAS-{idx + 1:03d}",
                choreography_ref=world.choreography_ref,
                entities=[entity],
            )
        )
    world.outcomes, world.errors = _run_concurrent_batch(svc, payloads)


def step_then_optimistic_lock_result(
    world: OwnershipScenarioWorld,
    success_count_raw: str,
    next_version_raw: str,
    fail_count_raw: str,
    expected_code: str,
) -> None:
    success_count = int(success_count_raw)
    next_version = int(next_version_raw)
    fail_count = int(fail_count_raw)
    if len(world.outcomes) != success_count or len(world.errors) != fail_count:
        raise AssertionError(
            f"Expected {success_count} success and {fail_count} failures, "
            f"got {len(world.outcomes)} success and {len(world.errors)} failures"
        )
    winner = world.outcomes[0]
    entity_id = next(iter(winner.entity_versions))
    stored = world.store.get_entity(entity_id)
    if stored is None or stored.version != next_version:
        raise AssertionError(f"Expected {entity_id} at version {next_version}, got {stored}")
    err = world.errors[0]
    if not isinstance(err, OwnershipConflictError):
        raise AssertionError(f"Expected OwnershipConflictError, got {type(err).__name__}")
    codes = {v.code for v in err.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected conflict code {expected_code!r}, got {sorted(codes)}")
    # Audit log must have exactly seed (1) + winning update (1) = 2 records
    records = world.store.audit_records()
    if [r.sequence for r in records] != [1, 2]:
        raise AssertionError(f"Corrupted audit sequence after conflict: {records}")


def step_when_concurrent_dual_owner_schema(
    world: OwnershipScenarioWorld, count_raw: str, card_id: str, schema_name: str
) -> None:
    count = int(count_raw)
    if count != 2:
        raise AssertionError(f"Expected 2 competing services, got {count}")
    svc = world.ensure_service()
    competing = [
        {
            "entity_id": "ENT-PAYMENT-CORE",
            "entity_name": "Payment",
            "bounded_context": "payments",
            "owner_service_id": "svc-pay-initiation-settlement",
            "owner_role": "Payment Orchestration Squad",
            "data_store": "db_pay_initiation",
            "schema_name": schema_name,
            "access_policy": "api_and_events",
            "data_classification": "regulated_financial",
            "expected_version": 0,
        },
        {
            "entity_id": "ENT-CONSENT-SHADOW",
            "entity_name": "PaymentIntentShadow",
            "bounded_context": "openfinance",
            "owner_service_id": "svc-of-consent-authorization",
            "owner_role": "Consent and Authorization Squad",
            "data_store": "db_pay_initiation",
            "schema_name": schema_name,
            "access_policy": "api_and_events",
            "data_classification": "regulated_financial",
            "expected_version": 0,
        },
    ]
    payloads = [
        build_valid_ownership_payload(
            card_id,
            request_id=f"REQ-{card_id}-SCHEMA-{idx + 1:03d}",
            choreography_ref=world.choreography_ref,
            entities=[entity],
        )
        for idx, entity in enumerate(competing)
    ]
    world.outcomes, world.errors = _run_concurrent_batch(svc, payloads)


def step_then_single_schema_owner_result(
    world: OwnershipScenarioWorld,
    success_count_raw: str,
    fail_count_raw: str,
    expected_code: str,
) -> None:
    success_count = int(success_count_raw)
    fail_count = int(fail_count_raw)
    if len(world.outcomes) != success_count or len(world.errors) != fail_count:
        raise AssertionError(
            f"Expected {success_count} success and {fail_count} failure, "
            f"got {len(world.outcomes)} success and {len(world.errors)} failures"
        )
    err = world.errors[0]
    codes = {v.code for v in err.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected conflict code {expected_code!r}, got {sorted(codes)}")
    snap = world.store.snapshot()
    if len(snap.entities) != 1 or len(snap.audit_log) != 1:
        raise AssertionError(f"Expected exactly 1 entity and 1 audit record, got {snap}")


def step_when_concurrent_duplicate_request_id(
    world: OwnershipScenarioWorld, count_raw: str, request_id: str
) -> None:
    count = int(count_raw)
    svc = world.ensure_service()
    base = build_valid_ownership_payload(
        "PLT-805",
        request_id=request_id,
        choreography_ref=world.choreography_ref,
        entities=[copy.deepcopy(CANONICAL_BANKING_ENTITIES[2])],
    )
    payloads = [copy.deepcopy(base) for _ in range(count)]
    world.outcomes, world.errors = _run_concurrent_batch(svc, payloads)


def step_then_idempotent_dedup_result(
    world: OwnershipScenarioWorld,
    success_count_raw: str,
    fail_count_raw: str,
    expected_code: str,
) -> None:
    success_count = int(success_count_raw)
    fail_count = int(fail_count_raw)
    if len(world.outcomes) != success_count or len(world.errors) != fail_count:
        raise AssertionError(
            f"Expected {success_count} commit and {fail_count} duplicates, "
            f"got {len(world.outcomes)} commits and {len(world.errors)} errors"
        )
    for err in world.errors:
        codes = {v.code for v in err.violations}
        if expected_code not in codes:
            raise AssertionError(f"Expected {expected_code!r}, got {sorted(codes)}")
    if len(world.store.audit_records()) != 1:
        raise AssertionError(f"Expected exactly 1 audit record, got {len(world.store.audit_records())}")


def step_when_request_during_lock_contention(
    world: OwnershipScenarioWorld, card_id: str
) -> None:
    svc = world.ensure_service()
    payload = build_valid_ownership_payload(
        card_id,
        request_id=f"REQ-{card_id}-LOCKED",
        choreography_ref=world.choreography_ref,
        entities=[copy.deepcopy(CANONICAL_BANKING_ENTITIES[3])],
    )
    try:
        outcome = svc.align_ownership(payload)
        world.outcomes.append(outcome)
    except TraceabilityValidationError as exc:
        world.errors.append(exc)
    finally:
        world.release_background_lock()


def step_given_direct_db_request(
    world: OwnershipScenarioWorld, card_id: str, access_policy: str
) -> None:
    step_given_ownership_choreography(world, "docs/README.md")
    entity = copy.deepcopy(CANONICAL_BANKING_ENTITIES[0])
    entity["access_policy"] = access_policy
    world.payload = build_valid_ownership_payload(card_id, entities=[entity])


def step_given_personal_id_ownership_request(
    world: OwnershipScenarioWorld, card_id: str
) -> None:
    step_given_ownership_choreography(world, "docs/README.md")
    entity = copy.deepcopy(CANONICAL_BANKING_ENTITIES[0])
    entity["owner_role"] = "architect.person@example.com"
    world.payload = build_valid_ownership_payload(card_id, entities=[entity])


def step_given_bad_choreography_ownership_request(
    world: OwnershipScenarioWorld, card_id: str, choreography_ref: str
) -> None:
    step_given_ownership_choreography(world, "docs/README.md")
    world.payload = build_valid_ownership_payload(
        card_id,
        choreography_ref=choreography_ref,
        entities=[copy.deepcopy(CANONICAL_BANKING_ENTITIES[0])],
    )


def step_when_ownership_domain_validates(world: OwnershipScenarioWorld) -> None:
    svc = world.ensure_service()
    world.snapshot_before = world.store.snapshot()
    try:
        outcome = svc.align_ownership(copy.deepcopy(world.payload))
        world.outcomes.append(outcome)
    except TraceabilityValidationError as exc:
        world.errors.append(exc)


def step_then_fails_closed_with_code(
    world: OwnershipScenarioWorld, expected_code: str
) -> None:
    if not world.errors:
        raise AssertionError(f"Expected failure with code {expected_code!r}, but operation succeeded")
    codes = {v.code for v in world.errors[0].violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected code {expected_code!r}, got {sorted(codes)}")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected request (state corruption)")


STEP_REGISTRY: tuple[tuple[re.Pattern[str], Any], ...] = (
    (
        re.compile(r'^the BDAT-BA data ownership domain follows choreography reference "([^"]+)"$'),
        step_given_ownership_choreography,
    ),
    (
        re.compile(r'^banking business entity "([^"]+)" is registered at version 1 under service "([^"]+)"$'),
        step_given_entity_registered_v1,
    ),
    (
        re.compile(r'^the ownership store write lock is held by another transaction with lock timeout ([0-9.]+) seconds$'),
        step_given_lock_held,
    ),
    (
        re.compile(r'^(\d+) concurrent valid ownership alignment requests for "([^"]+)" targeting distinct banking entities are processed$'),
        step_when_concurrent_distinct_processed,
    ),
    (
        re.compile(r'^all (\d+) operations complete atomically with contiguous audit sequences and zero lost updates$'),
        step_then_all_commit_contiguously,
    ),
    (
        re.compile(r'^(\d+) concurrent updates for "([^"]+)" target entity "([^"]+)" expecting version (\d+)$'),
        step_when_concurrent_same_entity_updates,
    ),
    (
        re.compile(r'^exactly (\d+) update commits at version (\d+) and (\d+) update fails closed with conflict code "([^"]+)" and zero state corruption$'),
        step_then_optimistic_lock_result,
    ),
    (
        re.compile(r'^(\d+) concurrent requests for "([^"]+)" claim schema "([^"]+)" for different owning services$'),
        step_when_concurrent_dual_owner_schema,
    ),
    (
        re.compile(r'^exactly (\d+) claim commits atomically and (\d+) claim fails closed with conflict code "([^"]+)" and zero state corruption$'),
        step_then_single_schema_owner_result,
    ),
    (
        re.compile(r'^(\d+) concurrent identical requests with request ID "([^"]+)" are submitted$'),
        step_when_concurrent_duplicate_request_id,
    ),
    (
        re.compile(r'^exactly (\d+) request commits atomically and (\d+) requests fail closed with conflict code "([^"]+)" and zero duplicate audit entries$'),
        step_then_idempotent_dedup_result,
    ),
    (
        re.compile(r'^a valid ownership alignment request for "([^"]+)" is submitted during lock contention$'),
        step_when_request_during_lock_contention,
    ),
    (
        re.compile(r'^an ownership alignment request for "([^"]+)" specifying access policy "([^"]+)"$'),
        step_given_direct_db_request,
    ),
    (
        re.compile(r'^an ownership alignment request for "([^"]+)" containing a personal identifier in owner role metadata$'),
        step_given_personal_id_ownership_request,
    ),
    (
        re.compile(r'^an ownership alignment request for "([^"]+)" with choreography reference "([^"]+)"$'),
        step_given_bad_choreography_ownership_request,
    ),
    (
        re.compile(r'^the BDAT-BA data ownership domain validates the request$'),
        step_when_ownership_domain_validates,
    ),
    (
        re.compile(r'^it fails closed with (?:conflict|violation) code "([^"]+)" and zero state corruption$'),
        step_then_fails_closed_with_code,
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
    """Match and invoke a single step definition against OwnershipScenarioWorld."""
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
        try:
            for step_text in steps_list:
                execute_step(world, step_text)
        finally:
            world.release_background_lock()
        results.append({"scenario": name, "steps": len(steps_list), "status": "passed"})
    return results
