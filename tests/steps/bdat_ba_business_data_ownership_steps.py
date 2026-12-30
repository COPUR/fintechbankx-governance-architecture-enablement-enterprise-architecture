"""Executable Gherkin step definitions for PLT-786 BDAT-BA business entity & data ownership alignment."""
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
from bdat_ba.ownership_models import DataOwnershipOutcome, DataOwnershipValidationError
from bdat_ba.ownership_service import BusinessDataOwnershipService
from bdat_ba.ownership_store import AtomicDataOwnershipStore, OwnershipStoreSnapshot


def build_valid_ownership_payload(
    card_id: str, choreography_ref: str = "docs/README.md"
) -> dict[str, Any]:
    """Build a canonical FinTechBankX business entity and data ownership alignment request."""
    return {
        "request_id": f"REQ-OWN-{card_id}-001",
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
            {
                "service_id": "svc-loan-origination",
                "name": "Loan Origination and Servicing Service",
                "repo_slug": "fintechbankx-lending-loan-origination-service",
                "owner": "Lending Core Squad",
                "bounded_context": "lending",
                "data_owner": "Loan Context Service",
            },
        ],
        "business_entities": [
            {
                "entity_id": "ENT-PAYMENT-01",
                "entity_name": "Payment Transaction",
                "aggregate_root": "Payment",
                "bounded_context": "payments",
                "owning_service_id": "svc-payment-initiation",
                "data_owner": "Payment Context Service",
                "data_store": "payment_transactions",
                "access_policy": "api-and-events",
                "data_classification": "pci-dss",
            },
            {
                "entity_id": "ENT-CONSENT-01",
                "entity_name": "Open Finance Consent",
                "aggregate_root": "Consent",
                "bounded_context": "openfinance",
                "owning_service_id": "svc-consent-authorization",
                "data_owner": "Open Finance Context Service",
                "data_store": "open_finance_consent",
                "access_policy": "api-and-events",
                "data_classification": "restricted",
            },
            {
                "entity_id": "ENT-LOAN-01",
                "entity_name": "Loan Account",
                "aggregate_root": "LoanAccount",
                "bounded_context": "lending",
                "owning_service_id": "svc-loan-origination",
                "data_owner": "Loan Context Service",
                "data_store": "loan_accounts",
                "access_policy": "api-and-events",
                "data_classification": "confidential",
            },
        ],
    }


@dataclass
class OwnershipScenarioWorld:
    """Per-scenario execution context bound to real BDAT-BA ownership service objects."""

    repo_root: pathlib.Path = field(default_factory=lambda: ROOT)
    choreography_ref: str = "docs/README.md"
    store: AtomicDataOwnershipStore = field(default_factory=AtomicDataOwnershipStore)
    log_buffer: io.StringIO = field(default_factory=io.StringIO)
    service: BusinessDataOwnershipService | None = None
    payload: dict[str, Any] | None = None
    snapshot_before: OwnershipStoreSnapshot | None = None
    outcome: DataOwnershipOutcome | None = None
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


def step_given_choreography(world: OwnershipScenarioWorld, choreography_ref: str) -> None:
    world.choreography_ref = choreography_ref
    svc = world.ensure_service()
    ref_path = (world.repo_root / choreography_ref).resolve()
    if not ref_path.is_file():
        raise AssertionError(f"Choreography reference does not exist: {choreography_ref}")
    baseline = {
        "request_id": "REQ-OWN-BASELINE-000",
        "card_id": "PLT-780",
        "choreography_ref": choreography_ref,
        "actor_role": "Architecture Enablement Squad",
        "services": [
            {
                "service_id": "svc-compliance-audit",
                "name": "Compliance Audit Service",
                "repo_slug": "fintechbankx-compliance-audit-service",
                "owner": "Compliance Engineering Squad",
                "bounded_context": "compliance",
                "data_owner": "Compliance Context Service",
            }
        ],
        "business_entities": [
            {
                "entity_id": "ENT-BASELINE-01",
                "entity_name": "Compliance Audit Record",
                "aggregate_root": "AuditRecord",
                "bounded_context": "compliance",
                "owning_service_id": "svc-compliance-audit",
                "data_owner": "Compliance Context Service",
                "data_store": "compliance_audit",
                "access_policy": "api-and-events",
                "data_classification": "restricted",
            }
        ],
    }
    svc.process_request(baseline)
    world.snapshot_before = world.store.snapshot()


def step_when_valid_request_processed(world: OwnershipScenarioWorld, card_id: str) -> None:
    svc = world.ensure_service()
    world.payload = build_valid_ownership_payload(card_id, world.choreography_ref)
    world.snapshot_before = world.store.snapshot()
    world.outcome = svc.process_request(world.payload)


def step_then_atomic_and_auditable(world: OwnershipScenarioWorld) -> None:
    if world.outcome is None:
        raise AssertionError("Expected a DataOwnershipOutcome but none was produced")
    if world.outcome.status != "RECORDED":
        raise AssertionError(f"Expected status RECORDED, got {world.outcome.status!r}")
    if world.outcome.entities_recorded != 3 or world.outcome.services_recorded != 3:
        raise AssertionError(f"Unexpected counts in outcome: {world.outcome}")
    audit = world.outcome.audit_record
    if not audit.audit_id.startswith("AUD-OWN-") or len(audit.evidence_sha256) != 64:
        raise AssertionError(f"Invalid audit record metadata: {audit}")
    if world.store.get_entity("ENT-PAYMENT-01") is None:
        raise AssertionError("ENT-PAYMENT-01 was not committed atomically to store")
    if world.store.get_entity("ENT-CONSENT-01") is None:
        raise AssertionError("ENT-CONSENT-01 was not committed atomically to store")
    if audit not in world.store.audit_records():
        raise AssertionError("Audit record missing from immutable audit trail")
    log_lines = [line for line in world.log_buffer.getvalue().splitlines() if line.strip()]
    if not log_lines:
        raise AssertionError("Expected structured JSON audit log line on log stream")
    parsed_log = json.loads(log_lines[-1])
    if parsed_log.get("audit_id") != audit.audit_id:
        raise AssertionError(f"Log stream audit_id mismatch: {parsed_log}")


def step_given_malformed_request(world: OwnershipScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_ownership_payload(card_id, world.choreography_ref)
    # Missing data owner on ENT-LOAN-01 AND conflicting ownership on ENT-PAYMENT-01
    bad["business_entities"][2]["data_owner"] = ""
    conflicting = copy.deepcopy(bad["business_entities"][0])
    conflicting["owning_service_id"] = "svc-loan-origination"
    conflicting["bounded_context"] = "lending"
    conflicting["data_owner"] = "Loan Context Service"
    bad["business_entities"].append(conflicting)
    world.payload = bad


def step_given_missing_data_owner(
    world: OwnershipScenarioWorld, card_id: str, entity_id: str
) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_ownership_payload(card_id, world.choreography_ref)
    for ent in bad["business_entities"]:
        if ent["entity_id"] == entity_id:
            ent["data_owner"] = "   "
    world.payload = bad


def step_given_conflicting_entity_owner(
    world: OwnershipScenarioWorld, card_id: str, entity_id: str
) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_ownership_payload(card_id, world.choreography_ref)
    bad["business_entities"].append(
        {
            "entity_id": entity_id,
            "entity_name": "Duplicate Payment Claim",
            "aggregate_root": "Payment",
            "bounded_context": "lending",
            "owning_service_id": "svc-loan-origination",
            "data_owner": "Loan Context Service",
            "data_store": "loan_payment_mirror",
            "access_policy": "api-and-events",
            "data_classification": "confidential",
        }
    )
    world.payload = bad


def step_given_shared_data_store(
    world: OwnershipScenarioWorld, card_id: str, entity_id: str, data_store: str
) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_ownership_payload(card_id, world.choreography_ref)
    bad["business_entities"].append(
        {
            "entity_id": entity_id,
            "entity_name": "Payment Dispute Evidence",
            "aggregate_root": "DisputeCase",
            "bounded_context": "lending",
            "owning_service_id": "svc-loan-origination",
            "data_owner": "Loan Context Service",
            "data_store": data_store,
            "access_policy": "api-and-events",
            "data_classification": "restricted",
        }
    )
    world.payload = bad


def step_given_forbidden_access_policy(
    world: OwnershipScenarioWorld, card_id: str, entity_id: str, access_policy: str
) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_ownership_payload(card_id, world.choreography_ref)
    for ent in bad["business_entities"]:
        if ent["entity_id"] == entity_id:
            ent["access_policy"] = access_policy
    world.payload = bad


def step_given_unknown_owning_service(
    world: OwnershipScenarioWorld, card_id: str, entity_id: str
) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_ownership_payload(card_id, world.choreography_ref)
    bad["business_entities"].append(
        {
            "entity_id": entity_id,
            "entity_name": "Risk Assessment",
            "aggregate_root": "RiskAssessment",
            "bounded_context": "risk",
            "owning_service_id": "svc-unregistered-risk",
            "data_owner": "Risk Context Service",
            "data_store": "risk_decisions",
            "access_policy": "api-only",
            "data_classification": "confidential",
        }
    )
    world.payload = bad


def step_given_reassign_committed_entity(
    world: OwnershipScenarioWorld, card_id: str, entity_id: str
) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_ownership_payload(card_id, world.choreography_ref)
    bad["business_entities"].append(
        {
            "entity_id": entity_id,
            "entity_name": "Reassigned Compliance Audit Record",
            "aggregate_root": "AuditRecord",
            "bounded_context": "payments",
            "owning_service_id": "svc-payment-initiation",
            "data_owner": "Payment Context Service",
            "data_store": "payment_audit_override",
            "access_policy": "api-and-events",
            "data_classification": "restricted",
        }
    )
    world.payload = bad


def step_given_personal_identifier_request(world: OwnershipScenarioWorld, card_id: str) -> None:
    step_given_choreography(world, world.choreography_ref)
    bad = build_valid_ownership_payload(card_id, world.choreography_ref)
    bad["business_entities"][0]["data_owner"] = "steward.person@example.com"
    world.payload = bad


def step_when_domain_validates_request(world: OwnershipScenarioWorld) -> None:
    svc = world.ensure_service()
    world.snapshot_before = world.store.snapshot()
    try:
        svc.process_request(copy.deepcopy(world.payload))
    except DataOwnershipValidationError as exc:
        world.raised_error = exc


def step_then_fails_closed_no_corruption(world: OwnershipScenarioWorld) -> None:
    if world.raised_error is None:
        raise AssertionError("Expected DataOwnershipValidationError, but request succeeded")
    if not world.raised_error.violations:
        raise AssertionError("Expected explicit validation violations in error")
    if not world.raised_error.conflicts:
        raise AssertionError("Expected explicit data ownership conflicts in error")
    conflict_types = {c.conflict_type for c in world.raised_error.conflicts}
    if "MISSING_DATA_OWNER" not in conflict_types or "CONFLICTING_ENTITY_OWNERSHIP" not in conflict_types:
        raise AssertionError(
            f"Expected MISSING_DATA_OWNER and CONFLICTING_ENTITY_OWNERSHIP, got {conflict_types}"
        )
    for expected_entity in ("ENT-LOAN-01", "ENT-PAYMENT-01"):
        if expected_entity not in world.raised_error.affected_entities:
            raise AssertionError(
                f"Expected affected entity {expected_entity!r}, got {world.raised_error.affected_entities}"
            )
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected request (state corruption)")


def step_then_fails_closed_with_conflict(
    world: OwnershipScenarioWorld, expected_conflict: str, expected_entity: str
) -> None:
    if world.raised_error is None:
        raise AssertionError(
            f"Expected DataOwnershipValidationError ({expected_conflict}), none raised"
        )
    matching = [
        c
        for c in world.raised_error.conflicts
        if c.conflict_type == expected_conflict and c.entity_id == expected_entity
    ]
    if not matching:
        raise AssertionError(
            f"Expected conflict {expected_conflict!r} for entity {expected_entity!r}, "
            f"got {world.raised_error.conflicts}"
        )
    if expected_entity not in world.raised_error.affected_entities:
        raise AssertionError(
            f"Affected entity {expected_entity!r} not listed in {world.raised_error.affected_entities}"
        )
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Store state mutated after rejected request (state corruption)")


def step_then_fails_closed_with_violation(
    world: OwnershipScenarioWorld, expected_code: str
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
        re.compile(
            r'^a data ownership request for "([^"]+)" where entity "([^"]+)" is missing a data owner$'
        ),
        step_given_missing_data_owner,
    ),
    (
        re.compile(
            r'^a data ownership request for "([^"]+)" where entity "([^"]+)" is claimed by two services$'
        ),
        step_given_conflicting_entity_owner,
    ),
    (
        re.compile(
            r'^a data ownership request for "([^"]+)" where entity "([^"]+)" shares data store "([^"]+)" with another service$'
        ),
        step_given_shared_data_store,
    ),
    (
        re.compile(
            r'^a data ownership request for "([^"]+)" where entity "([^"]+)" declares access policy "([^"]+)"$'
        ),
        step_given_forbidden_access_policy,
    ),
    (
        re.compile(
            r'^a data ownership request for "([^"]+)" where entity "([^"]+)" references an unknown owning service$'
        ),
        step_given_unknown_owning_service,
    ),
    (
        re.compile(
            r'^a data ownership request for "([^"]+)" attempting to reassign committed entity "([^"]+)" to another service$'
        ),
        step_given_reassign_committed_entity,
    ),
    (
        re.compile(
            r'^a data ownership request for "([^"]+)" containing a personal identifier in data owner metadata$'
        ),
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
        re.compile(
            r'^it fails closed with conflict "([^"]+)" for entity "([^"]+)" and zero state corruption$'
        ),
        step_then_fails_closed_with_conflict,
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
