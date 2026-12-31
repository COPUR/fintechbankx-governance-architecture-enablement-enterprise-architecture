"""Unit, Gherkin acceptance, concurrency, and CLI tests for PLT-805 BDAT-BA data ownership alignment."""
from __future__ import annotations

import copy
import io
import json
import pathlib
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
for entry in (str(ROOT), str(SRC)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from bdat_ba import (
    BusinessDataOwnershipService,
    ConcurrentOwnershipStore,
    ConfigError,
    FileBackedOwnershipStore,
    OwnershipConflictError,
    TraceabilityConfig,
    TraceabilityValidationError,
    cli,
    validate_and_parse_ownership_request,
)
from tests.steps import bdat_ba_business_data_ownership_steps as steps

FEATURE_FILE = (
    ROOT
    / "tests"
    / "features"
    / "bdat-ba"
    / "bdat_ba_business_data_ownership_followup_11.feature"
)


class TestBdatBaOwnershipGherkinAcceptance(unittest.TestCase):
    def test_gherkin_feature_tags_and_all_scenarios_pass(self) -> None:
        self.assertTrue(FEATURE_FILE.is_file(), f"Missing Gherkin feature: {FEATURE_FILE}")
        content = FEATURE_FILE.read_text(encoding="utf-8")
        for tag in (
            "@PLT-805",
            "@UC-BDAT-01",
            "@BDAT-FS-01",
            "@BDAT-F01",
            "@ba-mvp",
            "@p0",
            "@happy",
            "@negative",
            "@concurrency",
        ):
            self.assertIn(tag, content)
        results = steps.run_feature_file(FEATURE_FILE)
        self.assertEqual(len(results), 8)
        self.assertTrue(all(item["status"] == "passed" for item in results))

    def test_undefined_step_fails_closed(self) -> None:
        world = steps.OwnershipScenarioWorld()
        with self.assertRaises(LookupError):
            steps.execute_step(world, "an undefined ownership concurrency step")


class TestBdatBaOwnershipConfig(unittest.TestCase):
    def test_ownership_config_defaults_and_overrides(self) -> None:
        defaults = TraceabilityConfig.from_env({})
        self.assertEqual(defaults.max_entities, 200)
        self.assertEqual(defaults.lock_timeout_seconds, 5.0)

        custom = TraceabilityConfig.from_env(
            {
                "BDAT_BA_MAX_ENTITIES": "75",
                "BDAT_BA_LOCK_TIMEOUT_SECONDS": "1.25",
            }
        )
        self.assertEqual(custom.max_entities, 75)
        self.assertAlmostEqual(custom.lock_timeout_seconds, 1.25)

    def test_invalid_ownership_config_fails_closed(self) -> None:
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_MAX_ENTITIES": "0"})
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_LOCK_TIMEOUT_SECONDS": "0"})
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_LOCK_TIMEOUT_SECONDS": "not-a-float"})
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_LOCK_TIMEOUT_SECONDS": "120.0"})


class TestBdatBaOwnershipValidation(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})

    def test_non_dict_and_strict_mode_unexpected_fields(self) -> None:
        with self.assertRaises(TraceabilityValidationError) as ctx:
            validate_and_parse_ownership_request("not-a-dict", self.config)
        self.assertIn("MALFORMED_PAYLOAD", {v.code for v in ctx.exception.violations})

        payload = steps.build_valid_ownership_payload("PLT-805")
        payload["unexpected_key"] = "rejected"
        with self.assertRaises(TraceabilityValidationError) as ctx2:
            validate_and_parse_ownership_request(payload, self.config)
        self.assertIn("UNEXPECTED_FIELD", {v.code for v in ctx2.exception.violations})

        non_strict = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_STRICT_MODE": "false"}
        )
        parsed = validate_and_parse_ownership_request(payload, non_strict)
        self.assertEqual(parsed.card_id, "PLT-805")

    def test_entity_validation_errors_and_gaps(self) -> None:
        payload = steps.build_valid_ownership_payload("PLT-805")
        payload["card_id"] = "bad!"
        payload["request_id"] = "bad id!"
        payload["actor_role"] = "123-invalid"
        entity1 = copy.deepcopy(steps.CANONICAL_BANKING_ENTITIES[0])
        entity1["entity_id"] = "bad id!"
        entity1["bounded_context"] = "Invalid Context!"
        entity1["owner_service_id"] = "bad service!"
        entity1["owner_role"] = ""
        entity1["data_store"] = "Invalid Store"
        entity1["schema_name"] = "Invalid Schema"
        entity1["access_policy"] = "ftp_dump"
        entity1["data_classification"] = "top_secret"
        entity1["expected_version"] = -1
        payload["entities"] = [entity1, "not-an-object"]

        with self.assertRaises(TraceabilityValidationError) as ctx:
            validate_and_parse_ownership_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        for expected in (
            "INVALID_FORMAT",
            "MISSING_OWNER_ROLE",
            "INVALID_ACCESS_POLICY",
            "INVALID_DATA_CLASSIFICATION",
            "INVALID_EXPECTED_VERSION",
            "INVALID_TYPE",
        ):
            self.assertIn(expected, codes)
        self.assertTrue(any(g.gap_type == "MISSING_OWNER_ROLE" for g in ctx.exception.gaps))

    def test_boolean_expected_version_and_empty_overlimit_collections(self) -> None:
        bad_bool = steps.build_valid_ownership_payload("PLT-805")
        bad_bool["entities"][0]["expected_version"] = True
        with self.assertRaises(TraceabilityValidationError) as ctx:
            validate_and_parse_ownership_request(bad_bool, self.config)
        self.assertIn("INVALID_EXPECTED_VERSION", {v.code for v in ctx.exception.violations})

        empty_entities = steps.build_valid_ownership_payload("PLT-805", entities=[])
        with self.assertRaises(TraceabilityValidationError) as ctx2:
            validate_and_parse_ownership_request(empty_entities, self.config)
        self.assertIn("EMPTY_COLLECTION", {v.code for v in ctx2.exception.violations})

        bad_list = steps.build_valid_ownership_payload("PLT-805")
        bad_list["entities"] = "not-a-list"
        with self.assertRaises(TraceabilityValidationError) as ctx3:
            validate_and_parse_ownership_request(bad_list, self.config)
        self.assertIn("INVALID_TYPE", {v.code for v in ctx3.exception.violations})

        tiny_cfg = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_MAX_ENTITIES": "1"}
        )
        over_limit = steps.build_valid_ownership_payload(
            "PLT-805",
            entities=[
                copy.deepcopy(steps.CANONICAL_BANKING_ENTITIES[0]),
                copy.deepcopy(steps.CANONICAL_BANKING_ENTITIES[1]),
            ],
        )
        with self.assertRaises(TraceabilityValidationError) as ctx4:
            validate_and_parse_ownership_request(over_limit, tiny_cfg)
        self.assertIn("COLLECTION_LIMIT_EXCEEDED", {v.code for v in ctx4.exception.violations})

    def test_duplicate_entity_id_and_in_batch_shared_schema_conflict(self) -> None:
        e1 = copy.deepcopy(steps.CANONICAL_BANKING_ENTITIES[0])
        e2 = copy.deepcopy(steps.CANONICAL_BANKING_ENTITIES[0])
        e3 = copy.deepcopy(steps.CANONICAL_BANKING_ENTITIES[0])
        e3["entity_id"] = "ENT-LOAN-SCHEDULE-CONFLICT"
        e3["owner_service_id"] = "svc-pay-initiation-settlement"
        payload = steps.build_valid_ownership_payload("PLT-805", entities=[e1, e2, e3])
        with self.assertRaises(TraceabilityValidationError) as ctx:
            validate_and_parse_ownership_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        self.assertIn("DUPLICATE_ENTITY_ID", codes)
        self.assertIn("SHARED_DATA_STORE_CONFLICT", codes)

    def test_same_service_multiple_entities_in_same_schema_allowed(self) -> None:
        e1 = copy.deepcopy(steps.CANONICAL_BANKING_ENTITIES[0])
        e2 = copy.deepcopy(steps.CANONICAL_BANKING_ENTITIES[0])
        e2["entity_id"] = "ENT-LOAN-SCHEDULE"
        e2["entity_name"] = "LoanSchedule"
        payload = steps.build_valid_ownership_payload("PLT-805", entities=[e1, e2])
        parsed = validate_and_parse_ownership_request(payload, self.config)
        self.assertEqual(len(parsed.entities), 2)


class TestBdatBaOwnershipConcurrencyAndPersistence(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})
        self.fixed_clock = lambda: datetime(2026, 12, 31, 3, 0, 0, tzinfo=timezone.utc)

    def test_optimistic_create_nonzero_expected_version_rejected(self) -> None:
        store = ConcurrentOwnershipStore()
        svc = BusinessDataOwnershipService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        entity = copy.deepcopy(steps.CANONICAL_BANKING_ENTITIES[0])
        entity["expected_version"] = 2
        payload = steps.build_valid_ownership_payload("PLT-805", entities=[entity])
        with self.assertRaises(OwnershipConflictError) as ctx:
            svc.align_ownership(payload)
        self.assertEqual(ctx.exception.conflict_code, "OPTIMISTIC_LOCK_CONFLICT")
        self.assertEqual(ctx.exception.to_dict()["status"], "CONFLICT")
        self.assertEqual(len(store.audit_records()), 0)

    def test_store_rollback_on_swap_failure_zero_corruption(self) -> None:
        class FailingSwapOwnershipStore(ConcurrentOwnershipStore):
            def _before_swap_hook(self) -> None:
                raise RuntimeError("simulated persistence crash")

        store = FailingSwapOwnershipStore()
        svc = BusinessDataOwnershipService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        before = store.snapshot()
        with self.assertRaises(RuntimeError):
            svc.align_ownership(steps.build_valid_ownership_payload("PLT-805"))
        self.assertEqual(store.snapshot(), before)

    def test_report_ownership_gaps_is_non_mutating(self) -> None:
        store = ConcurrentOwnershipStore()
        logs = io.StringIO()
        text_cfg = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "text"}
        )
        svc = BusinessDataOwnershipService(
            config=text_cfg, store=store, clock=self.fixed_clock, log_stream=logs
        )
        ok_report = svc.report_ownership_gaps(steps.build_valid_ownership_payload("PLT-805"))
        self.assertTrue(ok_report["valid"])
        self.assertEqual(len(store.audit_records()), 0)

        bad_entity = copy.deepcopy(steps.CANONICAL_BANKING_ENTITIES[0])
        bad_entity["access_policy"] = "direct_db"
        bad_report = svc.report_ownership_gaps(
            steps.build_valid_ownership_payload("PLT-805", entities=[bad_entity])
        )
        self.assertFalse(bad_report["valid"])
        self.assertEqual(bad_report["violations"][0]["code"], "DIRECT_DB_ACCESS_FORBIDDEN")
        self.assertIn("bdat_ba.ownership.rejected", logs.getvalue())

    def test_file_backed_ownership_store_concurrent_threads_and_reload(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "ownership-state.json"
            store = FileBackedOwnershipStore(state_path)
            svc = BusinessDataOwnershipService(
                config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
            )
            payloads = [
                steps.build_valid_ownership_payload(
                    "PLT-805",
                    request_id=f"REQ-FILE-{idx + 1:03d}",
                    entities=[copy.deepcopy(steps.CANONICAL_BANKING_ENTITIES[idx])],
                )
                for idx in range(4)
            ]
            barrier = threading.Barrier(len(payloads))

            def _run(req: dict[str, object]) -> None:
                barrier.wait(timeout=5.0)
                svc.align_ownership(req)

            with ThreadPoolExecutor(max_workers=4) as pool:
                for fut in [pool.submit(_run, item) for item in payloads]:
                    fut.result(timeout=10.0)

            reloaded = FileBackedOwnershipStore(state_path)
            self.assertEqual(len(reloaded.audit_records()), 4)
            self.assertEqual(
                [r.sequence for r in reloaded.audit_records()],
                [1, 2, 3, 4],
            )
            self.assertEqual(
                reloaded.get_schema_owner("db_ln_loan_lifecycle", "sc_ln_loan_lifecycle"),
                "svc-ln-loan-lifecycle",
            )

    def test_store_single_thread_conflicts_lock_timeout_and_file_rollback(self) -> None:
        store = ConcurrentOwnershipStore()
        svc = BusinessDataOwnershipService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        p1 = steps.build_valid_ownership_payload("PLT-805", request_id="REQ-ST-001")
        svc.align_ownership(p1)

        # Duplicate request ID fails closed with zero state corruption
        snap = store.snapshot()
        with self.assertRaises(OwnershipConflictError) as dup_ctx:
            svc.align_ownership(p1)
        self.assertEqual(dup_ctx.exception.conflict_code, "DUPLICATE_REQUEST_ID")
        self.assertEqual(store.snapshot(), snap)

        # Shared data store/schema conflict across different owning services
        competing_entity = copy.deepcopy(steps.CANONICAL_BANKING_ENTITIES[0])
        competing_entity["entity_id"] = "ENT-CONFLICT-SCHEMA"
        competing_entity["owner_service_id"] = "svc-pay-initiation-settlement"
        p_conflict = steps.build_valid_ownership_payload(
            "PLT-805", request_id="REQ-ST-002", entities=[competing_entity]
        )
        with self.assertRaises(OwnershipConflictError) as schema_ctx:
            svc.align_ownership(p_conflict)
        self.assertEqual(schema_ctx.exception.conflict_code, "SHARED_DATA_STORE_CONFLICT")
        self.assertEqual(store.snapshot(), snap)

        # acquire_write_lock context manager timeout on contended lock
        with store.acquire_write_lock(timeout=1.0):
            with self.assertRaises(TimeoutError):
                with store.acquire_write_lock(timeout=0.01):
                    pass

        # FileBackedOwnershipStore rollback on persistence error and file-lock timeout
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "rollback-state.json"

            class FailingPersistOwnershipStore(FileBackedOwnershipStore):
                def _persist_atomic_unlocked(self) -> None:
                    raise OSError("simulated disk full")

            failing_store = FailingPersistOwnershipStore(state_path)
            failing_svc = BusinessDataOwnershipService(
                config=self.config,
                store=failing_store,
                clock=self.fixed_clock,
                log_stream=io.StringIO(),
            )
            before = failing_store.snapshot()
            with self.assertRaises(OSError):
                failing_svc.align_ownership(
                    steps.build_valid_ownership_payload("PLT-805", request_id="REQ-DISK-FAIL")
                )
            self.assertEqual(failing_store.snapshot(), before)

            # File-lock timeout when another handle holds flock on lock file
            import fcntl

            fast_cfg = TraceabilityConfig.from_env(
                {
                    "BDAT_BA_REPO_ROOT": str(ROOT),
                    "BDAT_BA_LOCK_TIMEOUT_SECONDS": "0.03",
                }
            )
            flocked_store = FileBackedOwnershipStore(state_path)
            flocked_svc = BusinessDataOwnershipService(
                config=fast_cfg,
                store=flocked_store,
                clock=self.fixed_clock,
                log_stream=io.StringIO(),
            )
            lock_file_path = state_path.with_suffix(state_path.suffix + ".lock")
            with open(lock_file_path, "a+", encoding="utf-8") as external_lock:
                fcntl.flock(external_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                try:
                    with self.assertRaises(OwnershipConflictError) as flock_ctx:
                        flocked_svc.align_ownership(
                            steps.build_valid_ownership_payload("PLT-805", request_id="REQ-FLOCK-001")
                        )
                    self.assertEqual(flock_ctx.exception.conflict_code, "CONCURRENCY_LOCK_TIMEOUT")
                finally:
                    fcntl.flock(external_lock.fileno(), fcntl.LOCK_UN)

            # In-process lock timeout on FileBackedOwnershipStore
            with flocked_store.acquire_write_lock(timeout=1.0):
                with self.assertRaises(OwnershipConflictError) as inproc_ctx:
                    flocked_svc.align_ownership(
                        steps.build_valid_ownership_payload("PLT-805", request_id="REQ-INPROC-001")
                    )
                self.assertEqual(inproc_ctx.exception.conflict_code, "CONCURRENCY_LOCK_TIMEOUT")


class TestBdatBaOwnershipCli(unittest.TestCase):
    def test_cli_ownership_process_validate_and_conflict_exit_codes(self) -> None:
        env = {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "json"}
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "ownership-cli-state.json"
            valid_payload = steps.build_valid_ownership_payload("PLT-805")

            # Validate mode
            out_v, err_v = io.StringIO(), io.StringIO()
            code_v = cli.main(
                ["--domain", "ownership", "--mode", "validate"],
                stdin=io.StringIO(json.dumps(valid_payload)),
                stdout=out_v,
                stderr=err_v,
                env=env,
            )
            self.assertEqual(code_v, 0)
            self.assertTrue(json.loads(out_v.getvalue())["valid"])

            # Process mode (commits v1)
            out_p, err_p = io.StringIO(), io.StringIO()
            code_p = cli.main(
                ["--domain", "ownership", "--mode", "process", "--state-file", str(state_path)],
                stdin=io.StringIO(json.dumps(valid_payload)),
                stdout=out_p,
                stderr=err_p,
                env=env,
            )
            self.assertEqual(code_p, 0)
            parsed = json.loads(out_p.getvalue())
            self.assertEqual(parsed["status"], "ALIGNED")
            self.assertEqual(parsed["entity_versions"]["ENT-LOAN-ACCOUNT"], 1)

            # Re-submit stale expected_version=0 with new request_id -> CONFLICT (exit 4)
            stale = copy.deepcopy(valid_payload)
            stale["request_id"] = "REQ-PLT-805-STALE-002"
            out_c, err_c = io.StringIO(), io.StringIO()
            code_c = cli.main(
                ["--domain", "ownership", "--mode", "process", "--state-file", str(state_path)],
                stdin=io.StringIO(json.dumps(stale)),
                stdout=out_c,
                stderr=err_c,
                env=env,
            )
            self.assertEqual(code_c, 4)
            conflict_json = json.loads(out_c.getvalue())
            self.assertEqual(conflict_json["status"], "CONFLICT")
            self.assertEqual(conflict_json["conflict_code"], "OPTIMISTIC_LOCK_CONFLICT")


if __name__ == "__main__":
    unittest.main()
