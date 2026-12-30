"""Executable Gherkin step definitions for PLT-788 BDAT-BA concurrency scenarios."""
from __future__ import annotations

import concurrent.futures
import io
import json
import pathlib
import re
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from bdat_ba.config import TraceabilityConfig
from bdat_ba.models import (
    TraceabilityConcurrencyError,
    TraceabilityOutcome,
    TraceabilityValidationError,
)
from bdat_ba.service import CapabilityTraceabilityService
from bdat_ba.store import AtomicTraceabilityStore, FileBackedTraceabilityStore, StoreSnapshot
from tests.steps.bdat_ba_capability_traceability_steps import parse_feature_scenarios


def build_capability_payload(
    *,
    request_id: str,
    capability_id: str,
    service_id: str,
    capability_name: str = "Banking Capability",
    owner: str = "Payment Orchestration Squad",
    bdat_layer: str = "business",
    choreography_ref: str = "docs/README.md",
    expected_version: int | None = None,
) -> dict[str, Any]:
    """Build a concrete FinTechBankX single-capability traceability payload."""
    payload: dict[str, Any] = {
        "request_id": request_id,
        "card_id": "PLT-788",
        "choreography_ref": choreography_ref,
        "actor_role": "Architecture Enablement Squad",
        "services": [
            {
                "service_id": service_id,
                "name": f"Catalog Service {service_id}",
                "repo_slug": f"fintechbankx-{service_id}",
                "owner": owner,
                "bounded_context": "payments",
                "data_owner": "Enterprise Architecture Squad",
            }
        ],
        "capabilities": [
            {
                "capability_id": capability_id,
                "name": capability_name,
                "bdat_layer": bdat_layer,
                "owner": owner,
                "supporting_service_ids": [service_id],
                "criticality": "tier-0",
            }
        ],
    }
    if expected_version is not None:
        payload["expected_version"] = expected_version
    return payload


@dataclass
class ConcurrencyScenarioWorld:
    """Mutable per-scenario execution context for BDAT-BA concurrency acceptance tests."""

    repo_root: pathlib.Path = field(default_factory=lambda: ROOT)
    choreography_ref: str = "docs/README.md"
    lock_timeout_seconds: float = 5.0
    store: AtomicTraceabilityStore = field(default_factory=AtomicTraceabilityStore)
    log_buffer: io.StringIO = field(default_factory=io.StringIO)
    service: CapabilityTraceabilityService | None = None
    outcomes: list[TraceabilityOutcome] = field(default_factory=list)
    errors: list[Exception] = field(default_factory=list)
    observed_snapshots: list[StoreSnapshot] = field(default_factory=list)
    snapshot_before: StoreSnapshot | None = None
    temp_dir: tempfile.TemporaryDirectory[str] | None = None
    state_file: pathlib.Path | None = None
    holder_release: threading.Event | None = None
    holder_thread: threading.Thread | None = None
    committed_owner: str | None = None

    def ensure_service(self) -> CapabilityTraceabilityService:
        if self.service is None:
            config = TraceabilityConfig.from_env(
                {
                    "BDAT_BA_REPO_ROOT": str(self.repo_root),
                    "BDAT_BA_CHOREOGRAPHY_REF": self.choreography_ref,
                    "BDAT_BA_STRICT_MODE": "true",
                    "BDAT_BA_LOCK_TIMEOUT_SECONDS": str(self.lock_timeout_seconds),
                }
            )
            self.service = CapabilityTraceabilityService(
                config=config,
                store=self.store,
                log_stream=self.log_buffer,
            )
        return self.service

    def cleanup(self) -> None:
        if self.holder_release is not None:
            self.holder_release.set()
        if self.holder_thread is not None and self.holder_thread.is_alive():
            self.holder_thread.join(timeout=2.0)
        if self.temp_dir is not None:
            self.temp_dir.cleanup()
            self.temp_dir = None


def step_given_catalog_initialized(
    world: ConcurrencyScenarioWorld, choreography_ref: str, version_str: str
) -> None:
    world.choreography_ref = choreography_ref
    svc = world.ensure_service()
    expected_ver = int(version_str)
    actual_ver = svc.store.version()
    if actual_ver != expected_ver:
        raise AssertionError(f"Expected initial catalog version {expected_ver}, got {actual_ver}")


def step_when_concurrent_distinct_writers(
    world: ConcurrencyScenarioWorld,
    count_str: str,
    cap_start: str,
    cap_end: str,
    svc_start: str,
    svc_end: str,
) -> None:
    count = int(count_str)
    cap_prefix = cap_start.rsplit("-", 1)[0]
    svc_prefix = svc_start.rsplit("-", 1)[0]
    assert cap_end == f"{cap_prefix}-{count:02d}"
    assert svc_end == f"{svc_prefix}-{count}"

    svc = world.ensure_service()
    barrier = threading.Barrier(count)
    outcomes: list[TraceabilityOutcome] = []
    errors: list[Exception] = []
    result_lock = threading.Lock()

    def _worker(idx: int) -> None:
        payload = build_capability_payload(
            request_id=f"REQ-CONC-{idx:03d}",
            capability_id=f"{cap_prefix}-{idx:02d}",
            service_id=f"{svc_prefix}-{idx}",
            capability_name=f"Payments Capability {idx}",
            owner=f"Payment Squad {idx}",
            choreography_ref=world.choreography_ref,
        )
        barrier.wait(timeout=5.0)
        try:
            outcome = svc.process_request(payload)
            with result_lock:
                outcomes.append(outcome)
        except Exception as exc:  # pragma: no cover - captured for assertion
            with result_lock:
                errors.append(exc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
        futures = [pool.submit(_worker, i) for i in range(1, count + 1)]
        for fut in futures:
            fut.result(timeout=10.0)

    world.outcomes = outcomes
    world.errors = errors


def step_then_all_commit_monotonic(
    world: ConcurrencyScenarioWorld, count_str: str, seq_start: str, seq_end: str
) -> None:
    count = int(count_str)
    if world.errors:
        raise AssertionError(f"Expected 0 errors, got {world.errors!r}")
    if len(world.outcomes) != count:
        raise AssertionError(f"Expected {count} outcomes, got {len(world.outcomes)}")
    sequences = sorted(o.audit_record.sequence for o in world.outcomes)
    expected_sequences = list(range(int(seq_start), int(seq_end) + 1))
    if sequences != expected_sequences:
        raise AssertionError(f"Expected monotonic sequences {expected_sequences}, got {sequences}")


def step_then_catalog_version_and_logs(
    world: ConcurrencyScenarioWorld,
    version_str: str,
    cap_count_str: str,
    svc_count_str: str,
    log_count_str: str,
) -> None:
    expected_ver = int(version_str)
    if world.store.version() != expected_ver:
        raise AssertionError(f"Expected catalog version {expected_ver}, got {world.store.version()}")
    snap = world.store.snapshot()
    if len(snap.capabilities) != int(cap_count_str):
        raise AssertionError(f"Expected {cap_count_str} capabilities, got {len(snap.capabilities)}")
    if len(snap.services) != int(svc_count_str):
        raise AssertionError(f"Expected {svc_count_str} services, got {len(snap.services)}")
    log_lines = [line for line in world.log_buffer.getvalue().splitlines() if line.strip()]
    if len(log_lines) != int(log_count_str):
        raise AssertionError(f"Expected {log_count_str} JSON log lines, got {len(log_lines)}")
    for line in log_lines:
        parsed = json.loads(line)
        if parsed.get("event") != "bdat_ba.traceability.recorded":
            raise AssertionError(f"Unexpected log event: {parsed}")


def step_when_concurrent_duplicate_requests(
    world: ConcurrencyScenarioWorld,
    count_str: str,
    request_id: str,
    capability_id: str,
    service_id: str,
) -> None:
    count = int(count_str)
    svc = world.ensure_service()
    barrier = threading.Barrier(count)
    outcomes: list[TraceabilityOutcome] = []
    errors: list[Exception] = []
    result_lock = threading.Lock()

    def _worker() -> None:
        payload = build_capability_payload(
            request_id=request_id,
            capability_id=capability_id,
            service_id=service_id,
            capability_name="Payment Initiation and Settlement",
            owner="Payment Orchestration Squad",
            choreography_ref=world.choreography_ref,
        )
        barrier.wait(timeout=5.0)
        try:
            outcome = svc.process_request(payload)
            with result_lock:
                outcomes.append(outcome)
        except Exception as exc:
            with result_lock:
                errors.append(exc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
        futures = [pool.submit(_worker) for _ in range(count)]
        for fut in futures:
            fut.result(timeout=10.0)

    world.outcomes = outcomes
    world.errors = errors


def step_then_exactly_one_records_at_version(
    world: ConcurrencyScenarioWorld, success_count_str: str, version_str: str
) -> None:
    expected_ok = int(success_count_str)
    expected_ver = int(version_str)
    if len(world.outcomes) != expected_ok:
        raise AssertionError(f"Expected {expected_ok} successful outcomes, got {len(world.outcomes)}")
    if world.store.version() != expected_ver:
        raise AssertionError(f"Expected catalog version {expected_ver}, got {world.store.version()}")
    if len(world.store.audit_records()) != expected_ver:
        raise AssertionError(
            f"Expected {expected_ver} audit records, got {len(world.store.audit_records())}"
        )


def step_then_remaining_fail_with_code(
    world: ConcurrencyScenarioWorld, fail_count_str: str, expected_code: str
) -> None:
    expected_fail = int(fail_count_str)
    if len(world.errors) != expected_fail:
        raise AssertionError(f"Expected {expected_fail} errors, got {len(world.errors)}: {world.errors!r}")
    for err in world.errors:
        if not isinstance(err, TraceabilityConcurrencyError):
            raise AssertionError(f"Expected TraceabilityConcurrencyError, got {type(err).__name__}: {err}")
        codes = {v.code for v in err.violations}
        if expected_code not in codes:
            raise AssertionError(f"Expected violation code {expected_code!r}, got {sorted(codes)}")


def step_given_capability_recorded_at_version(
    world: ConcurrencyScenarioWorld, capability_id: str, owner: str, version_str: str
) -> None:
    svc = world.ensure_service()
    payload = build_capability_payload(
        request_id=f"REQ-INIT-{capability_id}",
        capability_id=capability_id,
        service_id="svc-consent-authorization",
        capability_name="Open Finance Data Sharing",
        owner=owner,
        bdat_layer="application",
        choreography_ref=world.choreography_ref,
        expected_version=0,
    )
    svc.process_request(payload)
    if world.store.version() != int(version_str):
        raise AssertionError(f"Expected version {version_str}, got {world.store.version()}")


def step_when_concurrent_updates_expecting_version(
    world: ConcurrencyScenarioWorld,
    count_str: str,
    capability_id: str,
    expected_version_str: str,
) -> None:
    count = int(count_str)
    expected_version = int(expected_version_str)
    svc = world.ensure_service()
    barrier = threading.Barrier(count)
    outcomes: list[TraceabilityOutcome] = []
    errors: list[Exception] = []
    result_lock = threading.Lock()
    owners = ["Open Finance Core Squad", "Open Finance Platform Squad"]

    def _worker(idx: int) -> None:
        owner = owners[idx % len(owners)]
        payload = build_capability_payload(
            request_id=f"REQ-OCC-{idx + 1:03d}",
            capability_id=capability_id,
            service_id="svc-consent-authorization",
            capability_name="Open Finance Data Sharing",
            owner=owner,
            bdat_layer="application",
            choreography_ref=world.choreography_ref,
            expected_version=expected_version,
        )
        barrier.wait(timeout=5.0)
        try:
            outcome = svc.process_request(payload)
            with result_lock:
                outcomes.append(outcome)
                world.committed_owner = owner
        except Exception as exc:
            with result_lock:
                errors.append(exc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
        futures = [pool.submit(_worker, i) for i in range(count)]
        for fut in futures:
            fut.result(timeout=10.0)

    world.outcomes = outcomes
    world.errors = errors


def step_then_stale_update_fails_without_altering_owner(
    world: ConcurrencyScenarioWorld, expected_code: str
) -> None:
    if len(world.errors) != 1:
        raise AssertionError(f"Expected exactly 1 stale update error, got {world.errors!r}")
    err = world.errors[0]
    if not isinstance(err, TraceabilityConcurrencyError):
        raise AssertionError(f"Expected TraceabilityConcurrencyError, got {type(err).__name__}")
    codes = {v.code for v in err.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected {expected_code!r}, got {sorted(codes)}")
    cap = world.store.get_capability("CAP-OPENFINANCE-01")
    if cap is None or cap.owner != world.committed_owner:
        raise AssertionError(
            f"Committed owner altered or missing: expected {world.committed_owner!r}, got {cap!r}"
        )


def step_given_lock_held_with_timeout(
    world: ConcurrencyScenarioWorld, timeout_str: str
) -> None:
    world.lock_timeout_seconds = float(timeout_str)
    svc = world.ensure_service()
    world.snapshot_before = svc.store.snapshot()

    acquired = threading.Event()
    release = threading.Event()

    def _hold_lock() -> None:
        with world.store.acquire_exclusive(timeout_seconds=2.0):
            acquired.set()
            release.wait(timeout=5.0)

    thread = threading.Thread(target=_hold_lock, daemon=True)
    thread.start()
    if not acquired.wait(timeout=2.0):
        raise AssertionError("Background writer failed to acquire store lock")
    world.holder_release = release
    world.holder_thread = thread


def step_when_blocked_registration_attempts(
    world: ConcurrencyScenarioWorld, capability_id: str, service_id: str
) -> None:
    svc = world.ensure_service()
    payload = build_capability_payload(
        request_id="REQ-LOCK-TIMEOUT-001",
        capability_id=capability_id,
        service_id=service_id,
        capability_name="Loan Origination Capability",
        owner="Lending Tribe",
        choreography_ref=world.choreography_ref,
    )
    try:
        outcome = svc.process_request(payload)
        world.outcomes.append(outcome)
    except Exception as exc:
        world.errors.append(exc)
    finally:
        if world.holder_release is not None:
            world.holder_release.set()
        if world.holder_thread is not None:
            world.holder_thread.join(timeout=2.0)


def step_then_blocked_fails_with_code(
    world: ConcurrencyScenarioWorld, expected_code: str
) -> None:
    if world.outcomes:
        raise AssertionError(f"Expected blocked registration to fail, but got {world.outcomes!r}")
    if len(world.errors) != 1:
        raise AssertionError(f"Expected 1 error, got {world.errors!r}")
    err = world.errors[0]
    if not isinstance(err, TraceabilityConcurrencyError):
        raise AssertionError(f"Expected TraceabilityConcurrencyError, got {type(err).__name__}: {err}")
    codes = {v.code for v in err.violations}
    if expected_code not in codes:
        raise AssertionError(f"Expected {expected_code!r}, got {sorted(codes)}")


def step_then_catalog_unchanged_snapshot(world: ConcurrencyScenarioWorld) -> None:
    if world.store.snapshot() != world.snapshot_before:
        raise AssertionError("Catalog snapshot changed despite failed lock acquisition")


def step_when_writers_and_readers_concurrent(
    world: ConcurrencyScenarioWorld,
    writer_count_str: str,
    cap_start: str,
    cap_end: str,
    reader_count_str: str,
) -> None:
    writer_count = int(writer_count_str)
    reader_count = int(reader_count_str)
    cap_prefix = cap_start.rsplit("-", 1)[0]
    assert cap_end == f"{cap_prefix}-{writer_count:02d}"

    svc = world.ensure_service()
    barrier = threading.Barrier(writer_count + reader_count)
    done_writing = threading.Event()
    snapshots: list[StoreSnapshot] = []
    errors: list[Exception] = []
    lock = threading.Lock()

    def _writer(idx: int) -> None:
        payload = build_capability_payload(
            request_id=f"REQ-RW-{idx:03d}",
            capability_id=f"{cap_prefix}-{idx:02d}",
            service_id=f"svc-risk-engine-{idx}",
            capability_name=f"Risk Control {idx}",
            owner="Risk and Compliance Squad",
            choreography_ref=world.choreography_ref,
        )
        barrier.wait(timeout=5.0)
        try:
            svc.process_request(payload)
        except Exception as exc:  # pragma: no cover
            with lock:
                errors.append(exc)

    def _reader() -> None:
        barrier.wait(timeout=5.0)
        for _ in range(15):
            snap = world.store.snapshot()
            with lock:
                snapshots.append(snap)
            if done_writing.is_set():
                break

    with concurrent.futures.ThreadPoolExecutor(max_workers=writer_count + reader_count) as pool:
        writer_futs = [pool.submit(_writer, i) for i in range(1, writer_count + 1)]
        reader_futs = [pool.submit(_reader) for _ in range(reader_count)]
        for fut in writer_futs:
            fut.result(timeout=10.0)
        done_writing.set()
        for fut in reader_futs:
            fut.result(timeout=10.0)

    world.observed_snapshots = snapshots
    world.errors = errors


def step_then_all_snapshots_linearizable(world: ConcurrencyScenarioWorld) -> None:
    if world.errors:
        raise AssertionError(f"Unexpected writer errors: {world.errors!r}")
    if not world.observed_snapshots:
        raise AssertionError("No snapshots observed by concurrent readers")
    for snap in world.observed_snapshots:
        if snap.version != len(snap.audit_log):
            raise AssertionError(
                f"Torn snapshot: version={snap.version} != audit_log={len(snap.audit_log)}"
            )
        if len(snap.capabilities) != len(snap.audit_log):
            raise AssertionError(
                f"Torn snapshot: capabilities={len(snap.capabilities)} != audit_log={len(snap.audit_log)}"
            )
        svc_ids = {sid for sid, _ in snap.services}
        for _, cap in snap.capabilities:
            for ref in cap.supporting_service_ids:
                if ref not in svc_ids:
                    raise AssertionError(f"Torn snapshot: capability {cap.capability_id} references missing {ref}")


def step_given_shared_file_backed_store(
    world: ConcurrencyScenarioWorld, choreography_ref: str
) -> None:
    world.choreography_ref = choreography_ref
    world.temp_dir = tempfile.TemporaryDirectory()
    world.state_file = pathlib.Path(world.temp_dir.name) / "shared-traceability.json"


def step_when_concurrent_file_instances_commit(
    world: ConcurrencyScenarioWorld,
    count_str: str,
    cap_start: str,
    cap_end: str,
) -> None:
    count = int(count_str)
    cap_prefix = cap_start.rsplit("-", 1)[0]
    assert cap_end == f"{cap_prefix}-{count:02d}"
    assert world.state_file is not None

    barrier = threading.Barrier(count)
    outcomes: list[TraceabilityOutcome] = []
    errors: list[Exception] = []
    lock = threading.Lock()

    def _worker(idx: int) -> None:
        store = FileBackedTraceabilityStore(world.state_file)
        config = TraceabilityConfig.from_env(
            {
                "BDAT_BA_REPO_ROOT": str(world.repo_root),
                "BDAT_BA_CHOREOGRAPHY_REF": world.choreography_ref,
                "BDAT_BA_STRICT_MODE": "true",
                "BDAT_BA_LOCK_TIMEOUT_SECONDS": "5.0",
            }
        )
        svc = CapabilityTraceabilityService(config=config, store=store, log_stream=io.StringIO())
        payload = build_capability_payload(
            request_id=f"REQ-FILE-CONC-{idx:03d}",
            capability_id=f"{cap_prefix}-{idx:02d}",
            service_id=f"svc-treasury-core-{idx}",
            capability_name=f"Treasury Capability {idx}",
            owner="Treasury Engineering Squad",
            choreography_ref=world.choreography_ref,
        )
        barrier.wait(timeout=5.0)
        try:
            outcome = svc.process_request(payload)
            with lock:
                outcomes.append(outcome)
        except Exception as exc:  # pragma: no cover
            with lock:
                errors.append(exc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
        futures = [pool.submit(_worker, i) for i in range(1, count + 1)]
        for fut in futures:
            fut.result(timeout=10.0)

    world.outcomes = outcomes
    world.errors = errors


def step_then_reloaded_file_recovers_all(
    world: ConcurrencyScenarioWorld,
    cap_count_str: str,
    svc_count_str: str,
    seq_start: str,
    seq_end: str,
) -> None:
    if world.errors:
        raise AssertionError(f"Expected 0 errors on file-backed commits, got {world.errors!r}")
    assert world.state_file is not None
    reloaded = FileBackedTraceabilityStore(world.state_file)
    snap = reloaded.snapshot()
    if len(snap.capabilities) != int(cap_count_str):
        raise AssertionError(f"Expected {cap_count_str} capabilities on disk, got {len(snap.capabilities)}")
    if len(snap.services) != int(svc_count_str):
        raise AssertionError(f"Expected {svc_count_str} services on disk, got {len(snap.services)}")
    sequences = [rec.sequence for rec in reloaded.audit_records()]
    expected_sequences = list(range(int(seq_start), int(seq_end) + 1))
    if sequences != expected_sequences:
        raise AssertionError(f"Expected monotonic sequences {expected_sequences}, got {sequences}")


CONCURRENCY_STEP_REGISTRY: tuple[tuple[re.Pattern[str], Any], ...] = (
    (
        re.compile(
            r'^the BDAT-BA traceability catalog is initialized against choreography reference "([^"]+)" at catalog version (\d+)$'
        ),
        step_given_catalog_initialized,
    ),
    (
        re.compile(
            r'^(\d+) concurrent squad writers register distinct banking capabilities "([^"]+)" through "([^"]+)" mapped to services "([^"]+)" through "([^"]+)"$'
        ),
        step_when_concurrent_distinct_writers,
    ),
    (
        re.compile(
            r'^all (\d+) registrations commit atomically with unique monotonic audit sequences (\d+) through (\d+)$'
        ),
        step_then_all_commit_monotonic,
    ),
    (
        re.compile(
            r'^the catalog advances to version (\d+) with all (\d+) capabilities and (\d+) services queryable and (\d+) valid JSON audit log entries$'
        ),
        step_then_catalog_version_and_logs,
    ),
    (
        re.compile(
            r'^(\d+) concurrent workers submit the identical request ID "([^"]+)" for capability "([^"]+)" mapped to "([^"]+)"$'
        ),
        step_when_concurrent_duplicate_requests,
    ),
    (
        re.compile(
            r'^exactly (\d+) (?:submission|update) (?:records an auditable outcome|commits) at catalog version (\d+)$'
        ),
        step_then_exactly_one_records_at_version,
    ),
    (
        re.compile(
            r'^the remaining (\d+) submissions fail closed with concurrency code "([^"]+)" and zero state corruption$'
        ),
        step_then_remaining_fail_with_code,
    ),
    (
        re.compile(
            r'^capability "([^"]+)" owned by "([^"]+)" is recorded at catalog version (\d+)$'
        ),
        step_given_capability_recorded_at_version,
    ),
    (
        re.compile(
            r'^(\d+) concurrent architects submit updates for "([^"]+)" both expecting catalog version (\d+)$'
        ),
        step_when_concurrent_updates_expecting_version,
    ),
    (
        re.compile(
            r'^the stale update fails closed with concurrency code "([^"]+)" without altering the committed capability owner$'
        ),
        step_then_stale_update_fails_without_altering_owner,
    ),
    (
        re.compile(
            r'^the BDAT-BA traceability catalog has a configured lock timeout of ([0-9.]+) seconds and is held by an active writer$'
        ),
        step_given_lock_held_with_timeout,
    ),
    (
        re.compile(
            r'^a concurrent registration for capability "([^"]+)" mapped to "([^"]+)" attempts to commit$'
        ),
        step_when_blocked_registration_attempts,
    ),
    (
        re.compile(
            r'^the blocked registration fails closed with concurrency code "([^"]+)"$'
        ),
        step_then_blocked_fails_with_code,
    ),
    (
        re.compile(
            r'^the catalog remains unchanged at its pre-contention snapshot$'
        ),
        step_then_catalog_unchanged_snapshot,
    ),
    (
        re.compile(
            r'^(\d+) writers commit capabilities "([^"]+)" through "([^"]+)" concurrently while (\d+) readers inspect catalog snapshots$'
        ),
        step_when_writers_and_readers_concurrent,
    ),
    (
        re.compile(
            r'^every observed snapshot has matching catalog version, audit trail length, and complete capability-to-service references$'
        ),
        step_then_all_snapshots_linearizable,
    ),
    (
        re.compile(
            r'^a shared file-backed BDAT-BA traceability store initialized against choreography reference "([^"]+)"$'
        ),
        step_given_shared_file_backed_store,
    ),
    (
        re.compile(
            r'^(\d+) concurrent store instances commit distinct capabilities "([^"]+)" through "([^"]+)" to the same state file$'
        ),
        step_when_concurrent_file_instances_commit,
    ),
    (
        re.compile(
            r'^reloading the state file from disk recovers all (\d+) capabilities, (\d+) services, and monotonic audit sequences (\d+) through (\d+)$'
        ),
        step_then_reloaded_file_recovers_all,
    ),
)


def execute_concurrency_step(world: ConcurrencyScenarioWorld, step_text: str) -> None:
    """Match and execute a single concurrency Gherkin step."""
    for pattern, handler in CONCURRENCY_STEP_REGISTRY:
        match = pattern.match(step_text)
        if match:
            handler(world, *match.groups())
            return
    raise LookupError(f"Undefined concurrency Gherkin step: {step_text!r}")


def run_concurrency_feature_file(feature_path: pathlib.Path) -> list[dict[str, Any]]:
    """Execute all scenarios in the PLT-788 concurrency .feature file."""
    scenarios = parse_feature_scenarios(feature_path)
    if not scenarios:
        raise AssertionError(f"No scenarios parsed from {feature_path}")
    results: list[dict[str, Any]] = []
    for name, steps_list in scenarios:
        world = ConcurrencyScenarioWorld()
        try:
            for step_text in steps_list:
                execute_concurrency_step(world, step_text)
        finally:
            world.cleanup()
        results.append({"scenario": name, "steps": len(steps_list), "status": "passed"})
    return results
