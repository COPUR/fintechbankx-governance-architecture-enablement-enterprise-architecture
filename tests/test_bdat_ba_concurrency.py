"""Unit, Gherkin acceptance, and stress tests for PLT-788 BDAT-BA concurrency."""
from __future__ import annotations

import concurrent.futures
import io
import json
import pathlib
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
for entry in (str(ROOT), str(SRC)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from bdat_ba import (
    AtomicTraceabilityStore,
    CapabilityTraceabilityService,
    ConfigError,
    FileBackedTraceabilityStore,
    TraceabilityConcurrencyError,
    TraceabilityConfig,
    TraceabilityValidationError,
    cli,
    validate_and_parse_request,
)
from tests.steps import bdat_ba_concurrency_steps as conc_steps

CONCURRENCY_FEATURE_FILE = (
    ROOT
    / "tests"
    / "features"
    / "bdat-ba"
    / "bdat_ba_capability_service_traceability_followup_10.feature"
)


class TestBdatBaConcurrencyGherkinAcceptance(unittest.TestCase):
    def test_concurrency_feature_tags_and_all_scenarios_pass(self) -> None:
        self.assertTrue(
            CONCURRENCY_FEATURE_FILE.is_file(),
            f"Missing Gherkin feature: {CONCURRENCY_FEATURE_FILE}",
        )
        content = CONCURRENCY_FEATURE_FILE.read_text(encoding="utf-8")
        for tag in (
            "@PLT-788",
            "@UC-BDAT-01",
            "@BDAT-FS-01",
            "@BDAT-F01",
            "@ba-mvp",
            "@p0",
            "@happy",
            "@negative",
        ):
            self.assertIn(tag, content)
        # Ensure Gate A compliance: no generic ticket-ID boilerplate inside scenario steps
        self.assertNotIn("a valid domain request for", content)
        self.assertNotIn("a malformed or out-of-policy request for", content)
        results = conc_steps.run_concurrency_feature_file(CONCURRENCY_FEATURE_FILE)
        self.assertEqual(len(results), 6)
        self.assertTrue(all(item["status"] == "passed" for item in results))

    def test_undefined_concurrency_step_fails_closed(self) -> None:
        world = conc_steps.ConcurrencyScenarioWorld()
        with self.assertRaises(LookupError):
            conc_steps.execute_concurrency_step(world, "a nonexistent concurrency step")


class TestBdatBaConcurrencyConfigAndValidation(unittest.TestCase):
    def test_lock_timeout_config_defaults_and_bounds(self) -> None:
        default_cfg = TraceabilityConfig.from_env({})
        self.assertEqual(default_cfg.lock_timeout_seconds, 5.0)

        custom_cfg = TraceabilityConfig.from_env({"BDAT_BA_LOCK_TIMEOUT_SECONDS": "0.25"})
        self.assertEqual(custom_cfg.lock_timeout_seconds, 0.25)

        for bad_value in ("0", "-1", "301", "not-a-float", "nan", "inf"):
            with self.assertRaises(ConfigError):
                TraceabilityConfig.from_env({"BDAT_BA_LOCK_TIMEOUT_SECONDS": bad_value})

    def test_expected_version_validation(self) -> None:
        cfg = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})

        valid = conc_steps.build_capability_payload(
            request_id="REQ-VER-001",
            capability_id="CAP-PAYMENTS-01",
            service_id="svc-payment-core",
            expected_version=0,
        )
        parsed = validate_and_parse_request(valid, cfg)
        self.assertEqual(parsed.expected_version, 0)

        for bad_ver in (-1, True, "1", 1.5):
            bad_payload = conc_steps.build_capability_payload(
                request_id="REQ-VER-BAD",
                capability_id="CAP-PAYMENTS-01",
                service_id="svc-payment-core",
            )
            bad_payload["expected_version"] = bad_ver
            with self.assertRaises(TraceabilityValidationError) as ctx:
                validate_and_parse_request(bad_payload, cfg)
            self.assertIn("INVALID_EXPECTED_VERSION", {v.code for v in ctx.exception.violations})


class TestBdatBaConcurrencyControls(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOCK_TIMEOUT_SECONDS": "2.0"}
        )
        self.fixed_clock = lambda: datetime(2026, 12, 30, 18, 0, 0, tzinfo=timezone.utc)

    def test_optimistic_concurrency_mismatch_fails_closed(self) -> None:
        store = AtomicTraceabilityStore()
        svc = CapabilityTraceabilityService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        first = conc_steps.build_capability_payload(
            request_id="REQ-OCC-1",
            capability_id="CAP-PAYMENTS-01",
            service_id="svc-payment-core",
            expected_version=0,
        )
        outcome = svc.process_request(first)
        self.assertEqual(outcome.catalog_version, 1)
        self.assertEqual(outcome.audit_record.catalog_version, 1)

        snap = store.snapshot()
        stale = conc_steps.build_capability_payload(
            request_id="REQ-OCC-2",
            capability_id="CAP-PAYMENTS-01",
            service_id="svc-payment-core",
            owner="Stale Squad",
            expected_version=0,
        )
        with self.assertRaises(TraceabilityConcurrencyError) as ctx:
            svc.process_request(stale)
        self.assertIn(
            "CONCURRENT_MODIFICATION_CONFLICT", {v.code for v in ctx.exception.violations}
        )
        self.assertEqual(store.snapshot(), snap)

    def test_concurrent_file_backed_store_duplicate_request_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "concurrent-state.json"
            barrier = threading.Barrier(4)
            outcomes = []
            errors = []
            lock = threading.Lock()

            def _worker() -> None:
                store = FileBackedTraceabilityStore(state_path)
                svc = CapabilityTraceabilityService(
                    config=self.config,
                    store=store,
                    clock=self.fixed_clock,
                    log_stream=io.StringIO(),
                )
                payload = conc_steps.build_capability_payload(
                    request_id="REQ-FILE-DUP-001",
                    capability_id="CAP-TREASURY-01",
                    service_id="svc-treasury-core",
                )
                barrier.wait(timeout=5.0)
                try:
                    out = svc.process_request(payload)
                    with lock:
                        outcomes.append(out)
                except Exception as exc:
                    with lock:
                        errors.append(exc)

            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                for fut in [pool.submit(_worker) for _ in range(4)]:
                    fut.result(timeout=10.0)

            self.assertEqual(len(outcomes), 1)
            self.assertEqual(len(errors), 3)
            for err in errors:
                self.assertIsInstance(err, TraceabilityConcurrencyError)
                self.assertIn("DUPLICATE_REQUEST_ID", {v.code for v in err.violations})

    def test_cli_surfaces_optimistic_concurrency_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "cli-state.json"
            env = {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOCK_TIMEOUT_SECONDS": "2.0"}
            first = conc_steps.build_capability_payload(
                request_id="REQ-CLI-OCC-1",
                capability_id="CAP-PAYMENTS-01",
                service_id="svc-payment-core",
                expected_version=0,
            )
            out1, err1 = io.StringIO(), io.StringIO()
            rc1 = cli.main(
                ["--mode", "process", "--state-file", str(state_path)],
                stdin=io.StringIO(json.dumps(first)),
                stdout=out1,
                stderr=err1,
                env=env,
            )
            self.assertEqual(rc1, 0)
            self.assertEqual(json.loads(out1.getvalue())["catalog_version"], 1)

            stale = conc_steps.build_capability_payload(
                request_id="REQ-CLI-OCC-2",
                capability_id="CAP-PAYMENTS-01",
                service_id="svc-payment-core",
                expected_version=0,
            )
            out2, err2 = io.StringIO(), io.StringIO()
            rc2 = cli.main(
                ["--mode", "process", "--state-file", str(state_path)],
                stdin=io.StringIO(json.dumps(stale)),
                stdout=out2,
                stderr=err2,
                env=env,
            )
            self.assertEqual(rc2, 2)
            body = json.loads(out2.getvalue())
            self.assertEqual(body["status"], "REJECTED")
            self.assertEqual(body["violations"][0]["code"], "CONCURRENT_MODIFICATION_CONFLICT")


if __name__ == "__main__":
    unittest.main()
