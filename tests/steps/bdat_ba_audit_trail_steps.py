"""Executable Gherkin step definitions for PLT-772 BDAT-BA audit trail and idempotency."""
from __future__ import annotations

import copy
import io
import json
import pathlib
import re
import sys
import tempfile
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bdat_ba.config import TraceabilityConfig
from bdat_ba.models import AuditRecord, TraceabilityOutcome, TraceabilityValidationError
from bdat_ba.service import CapabilityTraceabilityService
from bdat_ba.store import AtomicTraceabilityStore, FileBackedTraceabilityStore, StoreSnapshot
from tests.steps.bdat_ba_capability_traceability_steps import parse_feature_scenarios

SERVICE_CATALOG_FIXTURES: dict[str, dict[str, str]] = {
    "svc-payment-initiation": {
        "service_id": "svc-payment-initiation",
        "name": "Payment Initiation and Settlement Service",
        "repo_slug": "fintechbankx-payments-initiation-settlement-service",
        "owner": "Payment Orchestration Squad",
        "bounded_context": "payments",
        "data_owner": "Payment Context Service",
    },
    "svc-payment-ledger": {
        "service_id": "svc-payment-ledger",
        "name": "Payment Ledger Accounting Service",
        "repo_slug": "fintechbankx-payments-ledger-accounting-service",
        "owner": "Payment Orchestration Squad",
        "bounded_context": "payments",
        "data_owner": "Ledger Context Service",
    },
    "svc-consent-authorization": {
        "service_id": "svc-consent-authorization",
        "name": "Consent and Authorization Service",
        "repo_slug": "fintechbankx-openfinance-consent-authorization-service",
        "owner": "Consent and Authorization Squad",
        "bounded_context": "openfinance",
        "data_owner": "Open Finance Context Service",
    },
    "svc-fraud-scoring": {
        "service_id": "svc-fraud-scoring",
        "name": "Real-Time Fraud Scoring Service",
        "repo_slug": "fintechbankx-riskcompliance-fraud-scoring-service",
        "owner": "Risk and Compliance Squad",
        "bounded_context": "risk",
        "data_owner": "Risk Context Service",
    },
}

CAPABILITY_METADATA_FIXTURES: dict[str, dict[str, str]] = {
    "CAP-PAYMENTS-01": {
        "name": "Payment Initiation and Settlement",
        "bdat_layer": "business",
        "owner": "Lending and Money Movement Tribe",
        "criticality": "tier-0",
    },
    "CAP-OPENFINANCE-01": {
        "name": "Open Finance Data Sharing",
        "bdat_layer": "application",
        "owner": "Open Finance Tribe",
        "criticality": "tier-0",
    },
    "CAP-RISK-01": {
        "name": "Transaction Fraud Detection",
        "bdat_layer": "governance",
        "owner": "Risk and Compliance Tribe",
        "criticality": "tier-1",
    },
    "CAP-LENDING-01": {
        "name": "Credit Facility Origination",
        "bdat_layer": "business",
        "owner": "Lending and Money Movement Tribe",
        "criticality": "tier-0",
    },
}


def build_traceability_payload(
    *,
    request_id: str,
    card_id: str,
    actor_role: str,
    capability_id: str,
    service_ids: list[str],
    choreography_ref: str = "docs/README.md",
) -> dict[str, Any]:
    """Build a concrete domain payload for a capability-to-service traceability transition."""
    cap_meta = CAPABILITY_METADATA_FIXTURES[capability_id]
    services = [dict(SERVICE_CATALOG_FIXTURES[sid]) for sid in service_ids]
    return {
        "request_id": request_id,
        "card_id": card_id,
        "choreography_ref": choreography_ref,
        "actor_role": actor_role,
        "services": services,
        "capabilities": [
            {
                "capability_id": capability_id,
                "name": cap_meta["name"],
                "bdat_layer": cap_meta["bdat_layer"],
                "owner": cap_meta["owner"],
                "supporting_service_ids": list(service_ids),
                "criticality": cap_meta["criticality"],
            }
        ],
    }


@dataclass
class AuditScenarioWorld:
    """Per-scenario state driving real BDAT-BA service, store, and audit trail operations."""

    repo_root: pathlib.Path = field(default_factory=lambda: ROOT)
    choreography_ref: str = "docs/README.md"
    store: AtomicTraceabilityStore = field(default_factory=AtomicTraceabilityStore)
    log_buffer: io.StringIO = field(default_factory=io.StringIO)
    service: CapabilityTraceabilityService | None = None
    _tick: int = 0
    recorded_payloads: dict[str, dict[str, Any]] = field(default_factory=dict)
    recorded_outcomes: dict[str, TraceabilityOutcome] = field(default_factory=dict)
    last_outcome: TraceabilityOutcome | None = None
    snapshot_before: StoreSnapshot | None = None
    raised_error: TraceabilityValidationError | None = None
    query_results: tuple[AuditRecord, ...] = ()
    verification_result: Any = None
    temp_dir: tempfile.TemporaryDirectory[str] | None = None
    state_file: pathlib.Path | None = None

    def next_time(self) -> datetime:
        base = datetime(2026, 12, 30, 14, 0, 0, tzinfo=timezone.utc)
        current = base + timedelta(seconds=self._tick)
        self._tick += 1
        return current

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
                clock=self.next_time,
                log_stream=self.log_buffer,
            )
        return self.service

    def cleanup(self) -> None:
        if self.temp_dir is not None:
            self.temp_dir.cleanup()
            self.temp_dir = None


def step_given_empty_registry(world: AuditScenarioWorld, choreography_ref: str) -> None:
    world.choreography_ref = choreography_ref
    world.ensure_service()
    if len(world.store.audit_records()) != 0:
        raise AssertionError("Expected an empty audit trail at scenario start")


def step_record_single_service(
    world: AuditScenarioWorld,
    actor_role: str,
    request_id: str,
    card_id: str,
    capability_id: str,
    service_id: str,
) -> None:
    svc = world.ensure_service()
    payload = build_traceability_payload(
        request_id=request_id,
        card_id=card_id,
        actor_role=actor_role,
        capability_id=capability_id,
        service_ids=[service_id],
        choreography_ref=world.choreography_ref,
    )
    world.snapshot_before = world.store.snapshot()
    outcome = svc.process_request(payload)
    world.recorded_payloads[request_id] = copy.deepcopy(payload)
    world.recorded_outcomes[request_id] = outcome
    world.last_outcome = outcome


def step_record_two_services(
    world: AuditScenarioWorld,
    actor_role: str,
    request_id: str,
    card_id: str,
    capability_id: str,
    service_id_1: str,
    service_id_2: str,
) -> None:
    svc = world.ensure_service()
    payload = build_traceability_payload(
        request_id=request_id,
        card_id=card_id,
        actor_role=actor_role,
        capability_id=capability_id,
        service_ids=[service_id_1, service_id_2],
        choreography_ref=world.choreography_ref,
    )
    world.snapshot_before = world.store.snapshot()
    outcome = svc.process_request(payload)
    world.recorded_payloads[request_id] = copy.deepcopy(payload)
    world.recorded_outcomes[request_id] = outcome
    world.last_outcome = outcome


def step_given_idempotent_recorded(
    world: AuditScenarioWorld,
    actor_role: str,
    request_id: str,
    card_id: str,
    capability_id: str,
    service_id: str,
) -> None:
    svc = world.ensure_service()
    payload = build_traceability_payload(
        request_id=request_id,
        card_id=card_id,
        actor_role=actor_role,
        capability_id=capability_id,
        service_ids=[service_id],
        choreography_ref=world.choreography_ref,
    )
    outcome = svc.process_idempotent_request(payload)
    world.recorded_payloads[request_id] = copy.deepcopy(payload)
    world.recorded_outcomes[request_id] = outcome
    world.last_outcome = outcome
    world.snapshot_before = world.store.snapshot()


def step_when_replay_identical(
    world: AuditScenarioWorld, actor_role: str, request_id: str
) -> None:
    svc = world.ensure_service()
    payload = copy.deepcopy(world.recorded_payloads[request_id])
    if payload["actor_role"] != actor_role:
        raise AssertionError("Actor role mismatch in replay test setup")
    world.snapshot_before = world.store.snapshot()
    world.last_outcome = svc.process_idempotent_request(payload)


def step_when_replay_conflicting(
    world: AuditScenarioWorld, actor_role: str, request_id: str, different_service_id: str
) -> None:
    svc = world.ensure_service()
    original = world.recorded_payloads[request_id]
    cap_id = original["capabilities"][0]["capability_id"]
    conflicting = build_traceability_payload(
        request_id=request_id,
        card_id=original["card_id"],
        actor_role=actor_role,
        capability_id=cap_id,
        service_ids=[different_service_id],
        choreography_ref=world.choreography_ref,
    )
    world.snapshot_before = world.store.snapshot()
    try:
        svc.process_idempotent_request(conflicting)
    except TraceabilityValidationError as exc:
        world.raised_error = exc


def step_when_submit_gap_request(
    world: AuditScenarioWorld,
    actor_role: str,
    request_id: str,
    card_id: str,
    capability_id: str,
) -> None:
    svc = world.ensure_service()
    payload = build_traceability_payload(
        request_id=request_id,
        card_id=card_id,
        actor_role=actor_role,
        capability_id=capability_id,
        service_ids=["svc-payment-initiation"],
        choreography_ref=world.choreography_ref,
    )
    payload["capabilities"][0]["supporting_service_ids"] = []
    payload["capabilities"][0]["owner"] = ""
    world.snapshot_before = world.store.snapshot()
    try:
        svc.process_request(payload)
    except TraceabilityValidationError as exc:
        world.raised_error = exc


def step_when_query_by_capability(world: AuditScenarioWorld, capability_id: str) -> None:
    svc = world.ensure_service()
    world.query_results = svc.query_audit_trail(capability_id=capability_id)


def step_when_tamper_persisted_entry(world: AuditScenarioWorld, entry_number_str: str) -> None:
    entry_index = int(entry_number_str) - 1
    world.temp_dir = tempfile.TemporaryDirectory()
    world.state_file = pathlib.Path(world.temp_dir.name) / "audit-state.json"

    # Persist the valid chain to disk using FileBackedTraceabilityStore
    persisted_store = FileBackedTraceabilityStore(world.state_file)
    persisted_svc = CapabilityTraceabilityService(
        config=world.ensure_service().config,
        store=persisted_store,
        clock=world.next_time,
        log_stream=io.StringIO(),
    )
    for req_id, payload in world.recorded_payloads.items():
        persisted_svc.process_request(copy.deepcopy(payload))

    # Tamper directly with the persisted JSON audit log on disk
    raw = json.loads(world.state_file.read_text(encoding="utf-8"))
    raw["audit_log"][entry_index]["actor_role"] = "Tampered External Role"
    world.state_file.write_text(json.dumps(raw, indent=2), encoding="utf-8")

    # Reload without throwing on load so verification reports the structured tampering error
    reloaded = FileBackedTraceabilityStore(world.state_file, verify_on_load=False)
    reloaded_svc = CapabilityTraceabilityService(
        config=world.ensure_service().config,
        store=reloaded,
        clock=world.next_time,
        log_stream=world.log_buffer,
    )
    world.verification_result = reloaded_svc.verify_audit_trail()


def step_then_genesis_entry_verified(
    world: AuditScenarioWorld, expected_count: str, expected_transition: str
) -> None:
    from bdat_ba.audit import GENESIS_HASH

    svc = world.ensure_service()
    records = world.store.audit_records()
    if len(records) != int(expected_count):
        raise AssertionError(f"Expected {expected_count} audit entries, got {len(records)}")
    verification = svc.verify_audit_trail()
    if not verification.valid:
        raise AssertionError(f"Audit chain verification failed: {verification}")
    entry = records[0]
    if entry.transition_type != expected_transition:
        raise AssertionError(
            f"Expected transition_type {expected_transition!r}, got {entry.transition_type!r}"
        )
    if entry.previous_hash != GENESIS_HASH:
        raise AssertionError(
            f"Expected previous_hash to equal GENESIS_HASH, got {entry.previous_hash!r}"
        )
    if len(entry.entry_hash) != 64:
        raise AssertionError(f"Expected 64-char SHA-256 entry_hash, got {entry.entry_hash!r}")


def step_then_entry_records_details(
    world: AuditScenarioWorld, capability_id: str, service_id: str, actor_role: str
) -> None:
    entry = world.store.audit_records()[-1]
    if capability_id not in entry.capability_ids:
        raise AssertionError(f"Capability {capability_id!r} missing from {entry.capability_ids}")
    if service_id not in entry.service_ids:
        raise AssertionError(f"Service {service_id!r} missing from {entry.service_ids}")
    if entry.actor_role != actor_role:
        raise AssertionError(f"Expected actor_role {actor_role!r}, got {entry.actor_role!r}")
    if entry.before_state_sha256 == entry.after_state_sha256:
        raise AssertionError("Expected before_state_sha256 to differ from after_state_sha256")


def step_then_two_entries_with_transitions(
    world: AuditScenarioWorld, expected_count: str, first_type: str, second_type: str
) -> None:
    svc = world.ensure_service()
    records = world.store.audit_records()
    if len(records) != int(expected_count):
        raise AssertionError(f"Expected {expected_count} audit entries, got {len(records)}")
    verification = svc.verify_audit_trail()
    if not verification.valid:
        raise AssertionError(f"Audit chain verification failed: {verification}")
    actual_types = [r.transition_type for r in records]
    if actual_types != [first_type, second_type]:
        raise AssertionError(f"Expected transitions {[first_type, second_type]}, got {actual_types}")


def step_then_entry_links_previous(
    world: AuditScenarioWorld, entry_num: str, prior_num: str, capability_id: str
) -> None:
    records = world.store.audit_records()
    current = records[int(entry_num) - 1]
    prior = records[int(prior_num) - 1]
    if current.previous_hash != prior.entry_hash:
        raise AssertionError(
            f"Entry {entry_num} previous_hash {current.previous_hash!r} != entry {prior_num} hash {prior.entry_hash!r}"
        )
    if capability_id not in current.capability_ids:
        raise AssertionError(f"Changed capability {capability_id!r} not in {current.capability_ids}")
    if current.before_state_sha256 != prior.after_state_sha256:
        raise AssertionError("Expected entry 2 before_state_sha256 to match entry 1 after_state_sha256")


def step_then_replay_succeeds(world: AuditScenarioWorld, expected_status: str) -> None:
    if world.last_outcome is None:
        raise AssertionError("Expected an outcome from idempotent replay")
    if world.last_outcome.status != expected_status:
        raise AssertionError(
            f"Expected status {expected_status!r}, got {world.last_outcome.status!r}"
        )
    if not world.last_outcome.idempotent_replay:
        raise AssertionError("Expected idempotent_replay=True on repeated identical request")
    original = world.recorded_outcomes[world.last_outcome.request_id]
    if world.last_outcome.audit_record.audit_id != original.audit_record.audit_id:
        raise AssertionError("Idempotent replay returned a different audit_id")
    if world.last_outcome.audit_record.evidence_sha256 != original.audit_record.evidence_sha256:
        raise AssertionError("Idempotent replay returned a different evidence_sha256")


def step_then_unchanged_after_replay(world: AuditScenarioWorld, expected_count: str) -> None:
    svc = world.ensure_service()
    records = world.store.audit_records()
    if len(records) != int(expected_count):
        raise AssertionError(f"Expected {expected_count} audit entries, got {len(records)}")
    if not svc.verify_audit_trail().valid:
        raise AssertionError("Audit trail chain verification failed after replay")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Catalog state or audit trail mutated on idempotent replay")


def step_then_rejected_with_violation(world: AuditScenarioWorld, expected_code: str) -> None:
    if world.raised_error is None:
        raise AssertionError(f"Expected TraceabilityValidationError ({expected_code}), none raised")
    codes = {v.code for v in world.raised_error.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected violation code {expected_code!r}, got {sorted(codes)}")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected request (state corruption)")


def step_then_rejected_with_two_gaps(
    world: AuditScenarioWorld, gap_1: str, gap_2: str
) -> None:
    if world.raised_error is None:
        raise AssertionError("Expected TraceabilityValidationError for traceability gaps")
    gap_types = {g.gap_type for g in world.raised_error.gaps}
    for expected in (gap_1, gap_2):
        if expected not in gap_types:
            raise AssertionError(f"Expected gap {expected!r}, got {sorted(gap_types)}")
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected gap request (state corruption)")


def step_then_audit_count_and_verified(world: AuditScenarioWorld, expected_count: str) -> None:
    svc = world.ensure_service()
    records = world.store.audit_records()
    if len(records) != int(expected_count):
        raise AssertionError(f"Expected {expected_count} audit entries, got {len(records)}")
    verification = svc.verify_audit_trail()
    if not verification.valid:
        raise AssertionError(f"Audit trail verification failed: {verification}")


def step_then_query_returns_match(
    world: AuditScenarioWorld, expected_count: str, capability_id: str, actor_role: str
) -> None:
    if len(world.query_results) != int(expected_count):
        raise AssertionError(
            f"Expected {expected_count} queried entries, got {len(world.query_results)}"
        )
    entry = world.query_results[0]
    if capability_id not in entry.capability_ids:
        raise AssertionError(f"Queried entry missing capability {capability_id!r}")
    if entry.actor_role != actor_role:
        raise AssertionError(f"Expected actor_role {actor_role!r}, got {entry.actor_role!r}")


def step_then_tamper_detected(world: AuditScenarioWorld, expected_code: str) -> None:
    result = world.verification_result
    if result is None:
        raise AssertionError("Expected AuditVerificationResult from verification step")
    if result.valid:
        raise AssertionError("Expected tampered audit chain to fail verification")
    codes = {v.code for v in result.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected violation {expected_code!r}, got {sorted(codes)}")


AUDIT_STEP_REGISTRY: tuple[tuple[re.Pattern[str], Any], ...] = (
    (
        re.compile(
            r'^the BDAT-BA traceability registry follows choreography reference "([^"]+)" with an empty audit trail$'
        ),
        step_given_empty_registry,
    ),
    (
        re.compile(
            r'^"([^"]+)" (?:has recorded|records) request "([^"]+)" for card "([^"]+)" mapping capability "([^"]+)" to service "([^"]+)"$'
        ),
        step_record_single_service,
    ),
    (
        re.compile(
            r'^"([^"]+)" (?:has recorded|records) request "([^"]+)" for card "([^"]+)" mapping capability "([^"]+)" to services "([^"]+)" and "([^"]+)"$'
        ),
        step_record_two_services,
    ),
    (
        re.compile(
            r'^"([^"]+)" has recorded idempotent request "([^"]+)" for card "([^"]+)" mapping capability "([^"]+)" to service "([^"]+)"$'
        ),
        step_given_idempotent_recorded,
    ),
    (
        re.compile(r'^"([^"]+)" replays the identical idempotent request "([^"]+)"$'),
        step_when_replay_identical,
    ),
    (
        re.compile(
            r'^"([^"]+)" replays request "([^"]+)" with a different supporting service "([^"]+)"$'
        ),
        step_when_replay_conflicting,
    ),
    (
        re.compile(
            r'^"([^"]+)" submits request "([^"]+)" for card "([^"]+)" where capability "([^"]+)" has no supporting service and no owner$'
        ),
        step_when_submit_gap_request,
    ),
    (
        re.compile(r'^the audit trail is queried for capability "([^"]+)"$'),
        step_when_query_by_capability,
    ),
    (
        re.compile(r'^persisted audit entry (\d+) is tampered with by altering its actor role$'),
        step_when_tamper_persisted_entry,
    ),
    (
        re.compile(
            r'^the audit trail contains (\d+) verified entry with transition type "([^"]+)" linked from the genesis hash$'
        ),
        step_then_genesis_entry_verified,
    ),
    (
        re.compile(
            r'^the audit entry records capability "([^"]+)", service "([^"]+)", and actor role "([^"]+)"$'
        ),
        step_then_entry_records_details,
    ),
    (
        re.compile(
            r'^the audit trail contains (\d+) verified entries with transition types "([^"]+)" and "([^"]+)"$'
        ),
        step_then_two_entries_with_transitions,
    ),
    (
        re.compile(
            r'^audit entry (\d+) links its previous hash to audit entry (\d+) entry hash and records changed capability "([^"]+)"$'
        ),
        step_then_entry_links_previous,
    ),
    (
        re.compile(
            r'^the replay succeeds with status "([^"]+)" and returns the original audit ID and evidence digest$'
        ),
        step_then_replay_succeeds,
    ),
    (
        re.compile(
            r'^the audit trail still contains (\d+) verified entry and the catalog state is unchanged$'
        ),
        step_then_unchanged_after_replay,
    ),
    (
        re.compile(
            r'^the domain rejects the request with violation code "([^"]+)" and zero state corruption$'
        ),
        step_then_rejected_with_violation,
    ),
    (
        re.compile(
            r'^the domain rejects the request with traceability gaps "([^"]+)" and "([^"]+)" and zero state corruption$'
        ),
        step_then_rejected_with_two_gaps,
    ),
    (
        re.compile(
            r'^the audit trail still contains (\d+) verified entry and passes chain verification$'
        ),
        step_then_audit_count_and_verified,
    ),
    (
        re.compile(
            r'^the query returns (\d+) audit entry for capability "([^"]+)" with actor role "([^"]+)"$'
        ),
        step_then_query_returns_match,
    ),
    (
        re.compile(r'^audit trail chain verification fails with violation code "([^"]+)"$'),
        step_then_tamper_detected,
    ),
)


def execute_audit_step(world: AuditScenarioWorld, step_text: str) -> None:
    """Match and invoke a single PLT-772 audit trail Gherkin step."""
    for pattern, handler in AUDIT_STEP_REGISTRY:
        match = pattern.match(step_text)
        if match:
            handler(world, *match.groups())
            return
    raise LookupError(f"Undefined PLT-772 Gherkin step: {step_text!r}")


def run_audit_feature_file(feature_path: pathlib.Path) -> list[dict[str, Any]]:
    """Execute every scenario in the PLT-772 audit trail Gherkin feature file."""
    scenarios = parse_feature_scenarios(feature_path)
    if not scenarios:
        raise AssertionError(f"No scenarios parsed from {feature_path}")
    results: list[dict[str, Any]] = []
    for name, steps_list in scenarios:
        world = AuditScenarioWorld()
        try:
            for step_text in steps_list:
                execute_audit_step(world, step_text)
        finally:
            world.cleanup()
        results.append({"scenario": name, "steps": len(steps_list), "status": "passed"})
    return results
