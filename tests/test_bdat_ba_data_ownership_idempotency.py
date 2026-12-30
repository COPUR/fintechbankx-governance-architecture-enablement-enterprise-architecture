"""Unit, Gherkin acceptance, and CLI tests for PLT-768 BDAT-BA business data ownership idempotency."""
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
    DataOwnershipValidationError,
    FileBackedDataOwnershipStore,
    TraceabilityConfig,
    cli,
    validate_and_parse_data_ownership_request,
)
from tests.steps import bdat_ba_data_ownership_steps as steps

FEATURE_FILE = (
    ROOT
    / "tests"
    / "features"
    / "bdat-ba"
    / "bdat_ba_business_data_ownership_followup_2.feature"
)


class TestBdatBaDataOwnershipGherkinAcceptance(unittest.TestCase):
    def test_gherkin_feature_tags_and_all_scenarios_pass(self) -> None:
        self.assertTrue(FEATURE_FILE.is_file(), f"Missing Gherkin feature: {FEATURE_FILE}")
        content = FEATURE_FILE.read_text(encoding="utf-8")
        for tag in (
            "@PLT-768",
            "@UC-BDAT-01",
            "@BDAT-FS-01",
            "@BDAT-F01",
            "@ba-mvp",
            "@p0",
            "@happy",
            "@negative",
            "@idempotency",
        ):
            self.assertIn(tag, content)
        results = steps.run_feature_file(FEATURE_FILE)
        self.assertEqual(len(results), 6)
        self.assertTrue(all(item["status"] == "passed" for item in results))

    def test_undefined_step_fails_closed(self) -> None:
        world = steps.DataOwnershipWorld()
        with self.assertRaises(LookupError):
            steps.execute_step(world, "a data ownership step that does not exist")


class TestBdatBaDataOwnershipValidation(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})

    def test_non_dict_payload_rejected(self) -> None:
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            validate_and_parse_data_ownership_request("not-a-dict", self.config)
        self.assertIn("MALFORMED_PAYLOAD", {v.code for v in ctx.exception.violations})
        err_dict = ctx.exception.to_dict()
        self.assertEqual(err_dict["status"], "REJECTED")
        self.assertEqual(err_dict["card_id"], "UNKNOWN")

    def test_unexpected_top_level_key_rejected_in_strict_mode(self) -> None:
        payload = steps.build_valid_data_ownership_payload("PLT-768")
        payload["unexpected_extra"] = True
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            validate_and_parse_data_ownership_request(payload, self.config)
        self.assertIn("UNEXPECTED_FIELD", {v.code for v in ctx.exception.violations})

    def test_invalid_fields_duplicates_and_policies_rejected(self) -> None:
        payload = steps.build_valid_data_ownership_payload("PLT-768")
        payload["card_id"] = "bad card!"
        payload["request_id"] = "bad request!"
        payload["idempotency_key"] = "bad key!"
        payload["actor_role"] = "user@corp.example"
        payload["choreography_ref"] = "../escape.md"
        payload["entities"].append(dict(payload["entities"][0]))
        payload["entities"][1]["owning_service_id"] = ""
        payload["entities"][1]["data_owner"] = ""
        payload["entities"][1]["schema_name"] = "Invalid Schema!"
        payload["entities"][1]["access_mode"] = "shared_table"
        payload["entities"][1]["classification"] = "top-secret-unknown"

        with self.assertRaises(DataOwnershipValidationError) as ctx:
            validate_and_parse_data_ownership_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        for expected in (
            "INVALID_FORMAT",
            "POLICY_ANONYMITY_VIOLATION",
            "INVALID_CHOREOGRAPHY_REF",
            "DUPLICATE_ENTITY_ID",
            "MISSING_OWNING_SERVICE",
            "MISSING_DATA_OWNER",
            "DIRECT_DB_ACCESS_FORBIDDEN",
            "INVALID_CLASSIFICATION",
        ):
            self.assertIn(expected, codes)

    def test_empty_overlimit_and_non_dict_entities_rejected(self) -> None:
        small_cfg = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_MAX_ENTITIES": "1"}
        )
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            validate_and_parse_data_ownership_request(
                steps.build_valid_data_ownership_payload("PLT-768"), small_cfg
            )
        self.assertIn("COLLECTION_LIMIT_EXCEEDED", {v.code for v in ctx.exception.violations})

        empty_payload = steps.build_valid_data_ownership_payload("PLT-768")
        empty_payload["entities"] = []
        with self.assertRaises(DataOwnershipValidationError) as ctx2:
            validate_and_parse_data_ownership_request(empty_payload, self.config)
        self.assertIn("EMPTY_COLLECTION", {v.code for v in ctx2.exception.violations})

        bad_type_payload = steps.build_valid_data_ownership_payload("PLT-768")
        bad_type_payload["entities"] = "not-a-list"
        with self.assertRaises(DataOwnershipValidationError) as ctx3:
            validate_and_parse_data_ownership_request(bad_type_payload, self.config)
        self.assertIn("INVALID_TYPE", {v.code for v in ctx3.exception.violations})

        bad_item_payload = steps.build_valid_data_ownership_payload("PLT-768")
        bad_item_payload["entities"] = ["not-a-dict"]
        with self.assertRaises(DataOwnershipValidationError) as ctx4:
            validate_and_parse_data_ownership_request(bad_item_payload, self.config)
        self.assertIn("INVALID_TYPE", {v.code for v in ctx4.exception.violations})


class TestBdatBaDataOwnershipServiceAndIdempotency(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})
        self.fixed_clock = lambda: datetime(2026, 12, 30, 19, 0, 0, tzinfo=timezone.utc)

    def test_idempotent_replay_is_order_independent_and_zero_mutation(self) -> None:
        store = AtomicDataOwnershipStore()
        logs = io.StringIO()
        svc = BusinessDataOwnershipService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=logs
        )
        payload = steps.build_valid_data_ownership_payload("PLT-768", "IDEM-PLT-768-100")
        first = svc.process_request(payload)
        self.assertEqual(first.status, "RECORDED")
        self.assertFalse(first.idempotent_replay)
        self.assertEqual(first.audit_record.sequence, 1)
        self.assertEqual(first.audit_record.timestamp_utc, "2026-12-30T19:00:00Z")

        # Replaying with reversed entity order produces identical canonical digest -> REPLAYED
        reordered = copy.deepcopy(payload)
        reordered["entities"] = list(reversed(reordered["entities"]))
        snap = store.snapshot()
        replay = svc.process_request(reordered)
        self.assertEqual(replay.status, "REPLAYED")
        self.assertTrue(replay.idempotent_replay)
        self.assertEqual(replay.audit_record, first.audit_record)
        self.assertEqual(replay.payload_sha256, first.payload_sha256)
        self.assertEqual(store.snapshot(), snap)
        self.assertEqual(len(store.audit_records()), 1)

    def test_cross_request_schema_ownership_conflict_fails_closed(self) -> None:
        store = AtomicDataOwnershipStore()
        svc = BusinessDataOwnershipService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        svc.process_request(steps.build_valid_data_ownership_payload("PLT-768", "IDEM-PLT-768-200"))
        snap = store.snapshot()

        # Different idempotency key, but another service tries to claim 'payment_transactions'
        hijack = {
            "request_id": "REQ-PLT-768-201",
            "idempotency_key": "IDEM-PLT-768-201",
            "card_id": "PLT-768",
            "choreography_ref": "docs/README.md",
            "actor_role": "Enterprise Data Architecture Squad",
            "entities": [
                {
                    "entity_id": "ENT-ROGUE-01",
                    "name": "RoguePaymentMirror",
                    "bounded_context": "analytics",
                    "owning_service_id": "svc-analytics-reporting",
                    "data_owner": "Analytics Squad",
                    "schema_name": "payment_transactions",
                    "access_mode": "api",
                    "classification": "internal",
                }
            ],
        }
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            svc.process_request(hijack)
        self.assertIn("SHARED_SCHEMA_OWNERSHIP_CONFLICT", {v.code for v in ctx.exception.violations})
        self.assertEqual(store.snapshot(), snap)

    def test_store_commit_failure_rolls_back_cleanly(self) -> None:
        class FailingHookStore(AtomicDataOwnershipStore):
            def _before_swap_hook(self) -> None:
                raise RuntimeError("simulated persistence fault")

        store = FailingHookStore()
        svc = BusinessDataOwnershipService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        before = store.snapshot()
        with self.assertRaises(RuntimeError):
            svc.process_request(steps.build_valid_data_ownership_payload("PLT-768", "IDEM-FAIL-01"))
        self.assertEqual(store.snapshot(), before)
        self.assertEqual(len(store.audit_records()), 0)

    def test_report_gaps_is_non_mutating(self) -> None:
        store = AtomicDataOwnershipStore()
        svc = BusinessDataOwnershipService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        valid_report = svc.report_gaps(steps.build_valid_data_ownership_payload("PLT-768"))
        self.assertTrue(valid_report["valid"])
        self.assertEqual(len(store.audit_records()), 0)

        bad = steps.build_valid_data_ownership_payload("PLT-768")
        bad["entities"][0]["access_mode"] = "direct_db"
        invalid_report = svc.report_gaps(bad)
        self.assertFalse(invalid_report["valid"])
        self.assertEqual(len(store.audit_records()), 0)

    def test_file_backed_store_persists_idempotency_across_restarts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "data-ownership-state.json"
            payload = steps.build_valid_data_ownership_payload("PLT-768", "IDEM-PERSIST-001")

            store1 = FileBackedDataOwnershipStore(state_path)
            svc1 = BusinessDataOwnershipService(
                config=self.config, store=store1, clock=self.fixed_clock, log_stream=io.StringIO()
            )
            first = svc1.process_request(payload)
            self.assertTrue(state_path.is_file())
            self.assertEqual(first.status, "RECORDED")

            # Reload from disk into a fresh process/store instance
            store2 = FileBackedDataOwnershipStore(state_path)
            svc2 = BusinessDataOwnershipService(
                config=self.config, store=store2, clock=self.fixed_clock, log_stream=io.StringIO()
            )
            replayed = svc2.process_request(payload)
            self.assertEqual(replayed.status, "REPLAYED")
            self.assertTrue(replayed.idempotent_replay)
            self.assertEqual(replayed.audit_record, first.audit_record)
            self.assertIsNotNone(store2.get_entity("ENT-PAYMENT-01"))
            self.assertEqual(store2.get_schema_owner("payment_transactions"), "svc-payment-initiation")

            # Conflicting payload with same key after restart still fails closed
            modified = copy.deepcopy(payload)
            modified["entities"][0]["name"] = "ModifiedPayment"
            with self.assertRaises(DataOwnershipValidationError) as ctx:
                svc2.process_request(modified)
            self.assertIn("IDEMPOTENCY_KEY_CONFLICT", {v.code for v in ctx.exception.violations})


class TestBdatBaDataOwnershipCli(unittest.TestCase):
    def test_cli_data_ownership_process_replay_and_validate_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "ownership-state.json"
            env = {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "json"}
            payload_json = json.dumps(
                steps.build_valid_data_ownership_payload("PLT-768", "IDEM-CLI-001")
            )

            out1, err1 = io.StringIO(), io.StringIO()
            code1 = cli.main(
                ["--domain", "data-ownership", "--mode", "process", "--state-file", str(state_path)],
                stdin=io.StringIO(payload_json),
                stdout=out1,
                stderr=err1,
                env=env,
            )
            self.assertEqual(code1, 0)
            res1 = json.loads(out1.getvalue())
            self.assertEqual(res1["status"], "RECORDED")
            self.assertFalse(res1["idempotent_replay"])

            out2, err2 = io.StringIO(), io.StringIO()
            code2 = cli.main(
                ["--domain", "data-ownership", "--mode", "process", "--state-file", str(state_path)],
                stdin=io.StringIO(payload_json),
                stdout=out2,
                stderr=err2,
                env=env,
            )
            self.assertEqual(code2, 0)
            res2 = json.loads(out2.getvalue())
            self.assertEqual(res2["status"], "REPLAYED")
            self.assertTrue(res2["idempotent_replay"])
            self.assertEqual(res2["audit_record"], res1["audit_record"])

            out3, err3 = io.StringIO(), io.StringIO()
            code3 = cli.main(
                ["--domain", "data-ownership", "--mode", "validate"],
                stdin=io.StringIO(payload_json),
                stdout=out3,
                stderr=err3,
                env=env,
            )
            self.assertEqual(code3, 0)
            self.assertTrue(json.loads(out3.getvalue())["valid"])


if __name__ == "__main__":
    unittest.main()
