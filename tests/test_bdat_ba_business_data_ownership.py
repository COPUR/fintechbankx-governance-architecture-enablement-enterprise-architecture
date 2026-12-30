"""Unit, Gherkin acceptance, and CLI tests for PLT-786 BDAT-BA business data ownership alignment."""
from __future__ import annotations

import copy
import io
import json
import pathlib
import sys
import tempfile
import unittest
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
for entry in (str(ROOT), str(SRC)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from bdat_ba import (
    AtomicDataOwnershipStore,
    BusinessDataOwnershipService,
    ConfigError,
    DataOwnershipValidationError,
    FileBackedDataOwnershipStore,
    TraceabilityConfig,
    cli,
    validate_and_parse_ownership_request,
)
from tests.steps import bdat_ba_business_data_ownership_steps as steps

FEATURE_FILE = (
    ROOT
    / "tests"
    / "features"
    / "bdat-ba"
    / "bdat_ba_business_data_ownership_followup_8.feature"
)


class TestBdatBaOwnershipGherkinAcceptance(unittest.TestCase):
    def test_gherkin_feature_tags_and_all_scenarios_pass(self) -> None:
        self.assertTrue(FEATURE_FILE.is_file(), f"Missing Gherkin feature: {FEATURE_FILE}")
        content = FEATURE_FILE.read_text(encoding="utf-8")
        for tag in (
            "@PLT-786",
            "@UC-BDAT-01",
            "@BDAT-FS-01",
            "@BDAT-F01",
            "@ba-mvp",
            "@p0",
            "@happy",
            "@negative",
        ):
            self.assertIn(tag, content)
        results = steps.run_feature_file(FEATURE_FILE)
        self.assertEqual(len(results), 9)
        self.assertTrue(all(item["status"] == "passed" for item in results))

    def test_undefined_step_fails_closed(self) -> None:
        world = steps.OwnershipScenarioWorld()
        with self.assertRaises(LookupError):
            steps.execute_step(world, "an undefined ownership step")


class TestBdatBaOwnershipConfig(unittest.TestCase):
    def test_max_entities_default_and_override_and_bounds(self) -> None:
        default_cfg = TraceabilityConfig.from_env({})
        self.assertEqual(default_cfg.max_entities, 500)

        custom_cfg = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_MAX_ENTITIES": "42"}
        )
        self.assertEqual(custom_cfg.max_entities, 42)

        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_MAX_ENTITIES": "0"})
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_MAX_ENTITIES": "not-an-int"})


class TestBdatBaOwnershipValidationRules(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})

    def test_non_dict_payload_rejected(self) -> None:
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            validate_and_parse_ownership_request(["invalid"], self.config)
        self.assertIn("MALFORMED_PAYLOAD", {v.code for v in ctx.exception.violations})
        err_dict = ctx.exception.to_dict()
        self.assertEqual(err_dict["status"], "REJECTED")
        self.assertEqual(err_dict["card_id"], "UNKNOWN")
        self.assertEqual(err_dict["affected_entities"], [])

    def test_unexpected_top_level_key_rejected_in_strict_mode_and_allowed_when_non_strict(self) -> None:
        payload = steps.build_valid_ownership_payload("PLT-786")
        payload["injected_key"] = "unexpected"
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            validate_and_parse_ownership_request(payload, self.config)
        self.assertIn("UNEXPECTED_FIELD", {v.code for v in ctx.exception.violations})

        non_strict = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_STRICT_MODE": "false"}
        )
        parsed = validate_and_parse_ownership_request(payload, non_strict)
        self.assertEqual(parsed.card_id, "PLT-786")
        self.assertEqual(len(parsed.business_entities), 3)

    def test_collection_types_empty_and_overlimit_rejected(self) -> None:
        small_cfg = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_MAX_ENTITIES": "2"}
        )
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            validate_and_parse_ownership_request(
                steps.build_valid_ownership_payload("PLT-786"), small_cfg
            )
        self.assertIn("COLLECTION_LIMIT_EXCEEDED", {v.code for v in ctx.exception.violations})

        bad_type = steps.build_valid_ownership_payload("PLT-786")
        bad_type["business_entities"] = "not-a-list"
        with self.assertRaises(DataOwnershipValidationError) as ctx2:
            validate_and_parse_ownership_request(bad_type, self.config)
        self.assertIn("INVALID_TYPE", {v.code for v in ctx2.exception.violations})

        empty_col = steps.build_valid_ownership_payload("PLT-786")
        empty_col["business_entities"] = []
        with self.assertRaises(DataOwnershipValidationError) as ctx3:
            validate_and_parse_ownership_request(empty_col, self.config)
        self.assertIn("EMPTY_COLLECTION", {v.code for v in ctx3.exception.violations})

        bad_item = steps.build_valid_ownership_payload("PLT-786")
        bad_item["business_entities"] = ["not-an-object"]
        with self.assertRaises(DataOwnershipValidationError) as ctx4:
            validate_and_parse_ownership_request(bad_item, self.config)
        self.assertIn("INVALID_TYPE", {v.code for v in ctx4.exception.violations})

    def test_entity_format_context_mismatch_owner_mismatch_and_classification_errors(self) -> None:
        payload = steps.build_valid_ownership_payload("PLT-786")
        payload["card_id"] = "bad card!"
        payload["request_id"] = "bad req!"
        payload["actor_role"] = "owner@corp.example"
        # Entity 0: invalid entity_id, invalid data_store, invalid classification, missing owning_service_id
        payload["business_entities"][0]["entity_id"] = "bad entity!"
        payload["business_entities"][0]["owning_service_id"] = ""
        payload["business_entities"][0]["data_store"] = "Invalid-Schema!"
        payload["business_entities"][0]["data_classification"] = "top-secret-unknown"
        # Entity 1: bounded_context mismatch AND service data_owner mismatch
        payload["business_entities"][1]["bounded_context"] = "payments"
        payload["business_entities"][1]["data_owner"] = "Different Context Owner"
        # Entity 2: duplicate exact entity_id with same service
        payload["business_entities"].append(copy.deepcopy(payload["business_entities"][2]))
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            validate_and_parse_ownership_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        conflict_types = {c.conflict_type for c in ctx.exception.conflicts}
        for expected_code in (
            "INVALID_FORMAT",
            "POLICY_ANONYMITY_VIOLATION",
            "MISSING_OWNING_SERVICE",
            "INVALID_DATA_CLASSIFICATION",
            "BOUNDED_CONTEXT_MISMATCH",
            "CONFLICTING_DATA_OWNER",
            "DUPLICATE_ENTITY_ID",
        ):
            self.assertIn(expected_code, codes)
        for expected_conflict in (
            "MISSING_OWNING_SERVICE",
            "BOUNDED_CONTEXT_MISMATCH",
            "CONFLICTING_DATA_OWNER",
            "DUPLICATE_ENTITY_ID",
        ):
            self.assertIn(expected_conflict, conflict_types)
        self.assertIn("ENT-CONSENT-01", ctx.exception.affected_entities)
        self.assertIn("ENT-LOAN-01", ctx.exception.affected_entities)

    def test_owner_role_format_and_secret_detection_rejected(self) -> None:
        payload = steps.build_valid_ownership_payload("PLT-786")
        payload["business_entities"][0]["data_owner"] = "123-invalid-role!"
        payload["business_entities"][1]["entity_name"] = "BEGIN " + "PRIVATE KEY leaked"
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            validate_and_parse_ownership_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        self.assertIn("INVALID_FORMAT", codes)
        self.assertIn("POLICY_SECRET_VIOLATION", codes)


class TestBdatBaOwnershipServiceAndAtomicStore(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})
        self.fixed_clock = lambda: datetime(2026, 12, 30, 12, 30, 0, tzinfo=timezone.utc)

    def test_atomic_commit_idempotency_and_cross_request_data_store_conflict(self) -> None:
        store = AtomicDataOwnershipStore()
        logs = io.StringIO()
        svc = BusinessDataOwnershipService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=logs
        )
        payload = steps.build_valid_ownership_payload("PLT-786")
        outcome = svc.process_request(payload)
        self.assertEqual(outcome.audit_record.sequence, 1)
        self.assertEqual(outcome.audit_record.timestamp_utc, "2026-12-30T12:30:00Z")
        self.assertEqual(outcome.to_dict()["entities_recorded"], 3)
        self.assertIsNotNone(store.get_service("svc-payment-initiation"))
        self.assertEqual(store.get_entity("ENT-PAYMENT-01").data_store, "payment_transactions")

        # Duplicate request_id fails closed with zero state corruption
        snap = store.snapshot()
        with self.assertRaises(DataOwnershipValidationError) as dup_ctx:
            svc.process_request(payload)
        self.assertIn("DUPLICATE_REQUEST_ID", {v.code for v in dup_ctx.exception.violations})
        self.assertEqual(store.snapshot(), snap)

        # Cross-request data store conflict against committed store state
        second = steps.build_valid_ownership_payload("PLT-786")
        second["request_id"] = "REQ-OWN-PLT-786-002"
        second["business_entities"] = [
            {
                "entity_id": "ENT-LOAN-SETTLEMENT-02",
                "entity_name": "Loan Settlement Mirror",
                "aggregate_root": "LoanSettlement",
                "bounded_context": "lending",
                "owning_service_id": "svc-loan-origination",
                "data_owner": "Loan Context Service",
                "data_store": "payment_transactions",
                "access_policy": "api-and-events",
                "data_classification": "confidential",
            }
        ]
        with self.assertRaises(DataOwnershipValidationError) as ds_ctx:
            svc.process_request(second)
        self.assertIn(
            "CONFLICTING_DATA_STORE_OWNERSHIP",
            {c.conflict_type for c in ds_ctx.exception.conflicts},
        )
        self.assertIn("ENT-LOAN-SETTLEMENT-02", ds_ctx.exception.affected_entities)
        self.assertEqual(store.snapshot(), snap)

    def test_store_commit_failure_rolls_back_cleanly(self) -> None:
        class FailingHookOwnershipStore(AtomicDataOwnershipStore):
            def _before_swap_hook(self) -> None:
                raise RuntimeError("simulated disk write failure")

        store = FailingHookOwnershipStore()
        svc = BusinessDataOwnershipService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        before = store.snapshot()
        with self.assertRaises(RuntimeError):
            svc.process_request(steps.build_valid_ownership_payload("PLT-786"))
        self.assertEqual(store.snapshot(), before)
        self.assertEqual(len(store.audit_records()), 0)

    def test_report_ownership_issues_is_non_mutating(self) -> None:
        store = AtomicDataOwnershipStore()
        svc = BusinessDataOwnershipService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        ok_report = svc.report_ownership_issues(steps.build_valid_ownership_payload("PLT-786"))
        self.assertTrue(ok_report["valid"])
        self.assertEqual(ok_report["conflicts"], [])
        self.assertEqual(ok_report["affected_entities"], [])
        self.assertEqual(len(store.audit_records()), 0)

        bad = steps.build_valid_ownership_payload("PLT-786")
        bad["business_entities"][0]["data_owner"] = ""
        err_report = svc.report_ownership_issues(bad)
        self.assertFalse(err_report["valid"])
        self.assertEqual(err_report["affected_entities"], ["ENT-PAYMENT-01"])
        self.assertEqual(err_report["conflicts"][0]["conflict_type"], "MISSING_DATA_OWNER")
        self.assertEqual(len(store.audit_records()), 0)

    def test_file_backed_ownership_store_persists_reloads_and_rolls_back_on_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "ownership-state.json"
            store1 = FileBackedDataOwnershipStore(state_path)
            svc1 = BusinessDataOwnershipService(
                config=self.config, store=store1, clock=self.fixed_clock, log_stream=io.StringIO()
            )
            outcome = svc1.process_request(steps.build_valid_ownership_payload("PLT-786"))
            self.assertTrue(state_path.is_file())

            store2 = FileBackedDataOwnershipStore(state_path)
            self.assertIsNotNone(store2.get_entity("ENT-PAYMENT-01"))
            self.assertIsNotNone(store2.get_service("svc-payment-initiation"))
            self.assertEqual(len(store2.audit_records()), 1)
            self.assertEqual(store2.audit_records()[0].audit_id, outcome.audit_record.audit_id)

            class BrokenPersistStore(FileBackedDataOwnershipStore):
                def _persist_atomic(self) -> None:
                    raise OSError("disk full")

            broken = BrokenPersistStore(state_path)
            snap = broken.snapshot()
            svc_broken = BusinessDataOwnershipService(
                config=self.config, store=broken, clock=self.fixed_clock, log_stream=io.StringIO()
            )
            next_req = steps.build_valid_ownership_payload("PLT-786")
            next_req["request_id"] = "REQ-OWN-PLT-786-999"
            with self.assertRaises(OSError):
                svc_broken.process_request(next_req)
            self.assertEqual(broken.snapshot(), snap)


class TestBdatBaOwnershipCli(unittest.TestCase):
    def test_cli_ownership_process_validate_and_state_file(self) -> None:
        env = {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "json"}
        valid_json = json.dumps(steps.build_valid_ownership_payload("PLT-786"))

        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            ["--domain", "ownership", "--mode", "process"],
            stdin=io.StringIO(valid_json),
            stdout=out,
            stderr=err,
            env=env,
        )
        self.assertEqual(code, 0)
        parsed = json.loads(out.getvalue())
        self.assertEqual(parsed["status"], "RECORDED")
        self.assertEqual(parsed["card_id"], "PLT-786")
        self.assertEqual(parsed["entities_recorded"], 3)

        out_val, err_val = io.StringIO(), io.StringIO()
        code_val = cli.main(
            ["--domain", "ownership", "--mode", "validate"],
            stdin=io.StringIO(valid_json),
            stdout=out_val,
            stderr=err_val,
            env=env,
        )
        self.assertEqual(code_val, 0)
        self.assertTrue(json.loads(out_val.getvalue())["valid"])

        bad = steps.build_valid_ownership_payload("PLT-786")
        bad["business_entities"][0]["data_owner"] = ""
        out_bad, err_bad = io.StringIO(), io.StringIO()
        code_bad = cli.main(
            ["--domain", "ownership", "--mode", "process"],
            stdin=io.StringIO(json.dumps(bad)),
            stdout=out_bad,
            stderr=err_bad,
            env={"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "text"},
        )
        self.assertEqual(code_bad, 2)
        rejected = json.loads(out_bad.getvalue())
        self.assertEqual(rejected["status"], "REJECTED")
        self.assertIn("ENT-PAYMENT-01", rejected["affected_entities"])

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "cli-ownership-state.json"
            out_file, err_file = io.StringIO(), io.StringIO()
            code_file = cli.main(
                ["--domain", "ownership", "--mode", "process", "--state-file", str(state_path)],
                stdin=io.StringIO(valid_json),
                stdout=out_file,
                stderr=err_file,
                env=env,
            )
            self.assertEqual(code_file, 0)
            self.assertTrue(state_path.is_file())


if __name__ == "__main__":
    unittest.main()
