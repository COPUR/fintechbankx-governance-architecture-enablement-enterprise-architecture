"""Unit, Gherkin acceptance, audit-trail integrity, and CLI tests for PLT-773."""
from __future__ import annotations

import io
import json
import pathlib
import sys
import tempfile
import unittest
from dataclasses import replace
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
    / "bdat_ba_business_data_ownership_followup_5.feature"
)


class TestBdatBaOwnershipGherkinAcceptance(unittest.TestCase):
    def test_gherkin_feature_tags_and_all_scenarios_pass(self) -> None:
        self.assertTrue(FEATURE_FILE.is_file(), f"Missing Gherkin feature: {FEATURE_FILE}")
        content = FEATURE_FILE.read_text(encoding="utf-8")
        for tag in (
            "@PLT-773",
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
        self.assertEqual(len(results), 6)
        self.assertTrue(all(item["status"] == "passed" for item in results))

    def test_undefined_step_fails_closed(self) -> None:
        world = steps.OwnershipScenarioWorld()
        with self.assertRaises(LookupError):
            steps.execute_step(world, "an undefined ownership step")


class TestBdatBaOwnershipConfig(unittest.TestCase):
    def test_max_entities_default_and_override(self) -> None:
        default_cfg = TraceabilityConfig.from_env({})
        self.assertEqual(default_cfg.max_entities, 500)

        custom_cfg = TraceabilityConfig.from_env({"BDAT_BA_MAX_ENTITIES": "42"})
        self.assertEqual(custom_cfg.max_entities, 42)

        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_MAX_ENTITIES": "0"})
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_MAX_ENTITIES": "not-an-int"})


class TestBdatBaOwnershipValidation(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})

    def test_non_dict_and_unexpected_fields(self) -> None:
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            validate_and_parse_ownership_request(["invalid"], self.config)
        self.assertIn("MALFORMED_PAYLOAD", {v.code for v in ctx.exception.violations})
        err_dict = ctx.exception.to_dict()
        self.assertEqual(err_dict["status"], "REJECTED")
        self.assertEqual(err_dict["card_id"], "UNKNOWN")

        payload = steps.build_valid_ownership_payload("PLT-773")
        payload["unexpected_key"] = "extra"
        with self.assertRaises(DataOwnershipValidationError) as ctx2:
            validate_and_parse_ownership_request(payload, self.config)
        self.assertIn("UNEXPECTED_FIELD", {v.code for v in ctx2.exception.violations})

        non_strict = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_STRICT_MODE": "false"}
        )
        parsed = validate_and_parse_ownership_request(payload, non_strict)
        self.assertEqual(parsed.card_id, "PLT-773")

    def test_duplicate_entities_invalid_enums_and_schema_format(self) -> None:
        payload = steps.build_valid_ownership_payload("PLT-773")
        payload["card_id"] = "bad card!"
        payload["actor_role"] = "123invalid"
        payload["entities"].append(dict(payload["entities"][0]))
        payload["entities"][0]["data_store_schema"] = "Invalid Schema!"
        payload["entities"][0]["data_classification"] = "top-secret-invalid"
        payload["entities"][1]["access_policy"] = "unknown-policy"
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            validate_and_parse_ownership_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        self.assertIn("INVALID_CARD_ID", codes)
        self.assertIn("INVALID_ACTOR_ROLE", codes)
        self.assertIn("DUPLICATE_ENTITY_ID", codes)
        self.assertIn("INVALID_SCHEMA_NAME", codes)
        self.assertIn("INVALID_DATA_CLASSIFICATION", codes)
        self.assertIn("INVALID_ACCESS_POLICY", codes)

    def test_empty_non_list_overlimit_and_non_dict_entity(self) -> None:
        for bad_entities, expected_code in (
            ([], "EMPTY_ENTITIES"),
            ("not-a-list", "INVALID_TYPE"),
            (["not-a-dict"], "INVALID_ENTITY_ENTRY"),
        ):
            payload = steps.build_valid_ownership_payload("PLT-773")
            payload["entities"] = bad_entities
            with self.assertRaises(DataOwnershipValidationError) as ctx:
                validate_and_parse_ownership_request(payload, self.config)
            self.assertIn(expected_code, {v.code for v in ctx.exception.violations})

        small_cfg = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_MAX_ENTITIES": "1"}
        )
        payload = steps.build_valid_ownership_payload("PLT-773")
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            validate_and_parse_ownership_request(payload, small_cfg)
        self.assertIn("ENTITIES_LIMIT_EXCEEDED", {v.code for v in ctx.exception.violations})

    def test_local_path_and_secret_patterns_rejected(self) -> None:
        payload = steps.build_valid_ownership_payload("PLT-773")
        payload["entities"][0]["owner_role"] = "/" + "home" + "/operator/path"
        payload["entities"][1]["name"] = "ghp_" + "A" * 36
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            validate_and_parse_ownership_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        self.assertIn("POLICY_ANONYMITY_VIOLATION", codes)
        self.assertIn("POLICY_SECRET_VIOLATION", codes)


class TestBdatBaOwnershipAuditTrailAndStore(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})

    def test_hash_chain_query_idempotency_and_existing_schema_conflict(self) -> None:
        store = AtomicDataOwnershipStore()
        logs = io.StringIO()
        fixed_clock = lambda: datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)
        service = BusinessDataOwnershipService(
            config=self.config, store=store, clock=fixed_clock, log_stream=logs
        )

        # Empty audit trail verifies cleanly
        empty_report = service.verify_audit_trail()
        self.assertTrue(empty_report.valid)
        self.assertEqual(empty_report.entries_verified, 0)

        # First alignment (CREATED)
        first = steps.build_valid_ownership_payload("PLT-773", request_id="OWN-REQ-001")
        out1 = service.process_alignment(first)
        self.assertEqual(out1.audit_entry.sequence, 1)
        self.assertEqual(out1.audit_entry.previous_hash, "0" * 64)
        self.assertEqual(out1.audit_entry.action, "ALIGN_REGISTERED")
        self.assertEqual(out1.to_dict()["status"], "ALIGNED")

        # Idempotency conflict fails closed with zero state corruption
        snap_before = store.snapshot()
        with self.assertRaises(DataOwnershipValidationError) as ctx:
            service.process_alignment(first)
        self.assertIn("DUPLICATE_REQUEST_ID", {v.code for v in ctx.exception.violations})
        self.assertEqual(store.snapshot(), snap_before)

        # Cross-service schema conflict against existing store fails closed
        conflict = steps.build_valid_ownership_payload("PLT-773", request_id="OWN-REQ-CONFLICT")
        conflict["entities"] = [
            {
                "entity_id": "ENT-LOAN-01",
                "name": "LoanAccount",
                "bounded_context": "lending",
                "owning_service_id": "svc-loan-origination",
                "owner_role": "Lending Squad",
                "data_store_schema": "payment_transactions",
                "access_policy": "api-and-events",
                "data_classification": "confidential",
            }
        ]
        with self.assertRaises(DataOwnershipValidationError) as ctx2:
            service.process_alignment(conflict)
        self.assertIn("SHARED_SCHEMA_VIOLATION", {v.code for v in ctx2.exception.violations})
        self.assertEqual(store.snapshot(), snap_before)

        # Confirming same ownership (CONFIRMED)
        confirm = steps.build_valid_ownership_payload("PLT-773", request_id="OWN-REQ-002")
        out2 = service.process_alignment(confirm)
        self.assertEqual(out2.audit_entry.sequence, 2)
        self.assertEqual(out2.audit_entry.previous_hash, out1.audit_entry.entry_sha256)
        self.assertEqual(out2.audit_entry.action, "ALIGN_CONFIRMED")
        self.assertTrue(all(c.change_type == "CONFIRMED" for c in out2.audit_entry.ownership_changes))

        # Query audit trail filters
        by_entity = service.query_audit_trail(entity_id="ENT-PAYMENT-01")
        self.assertEqual(len(by_entity), 2)
        by_card = service.query_audit_trail(card_id="PLT-773")
        self.assertEqual(len(by_card), 2)
        by_actor = service.query_audit_trail(actor_role="Data Governance Architect")
        self.assertEqual(len(by_actor), 2)
        by_service = service.query_audit_trail(owning_service_id="svc-consent-authorization")
        self.assertEqual(len(by_service), 2)
        none_match = service.query_audit_trail(entity_id="ENT-NONEXISTENT")
        self.assertEqual(none_match, ())

        # Verify integrity report
        report = service.verify_audit_trail()
        self.assertTrue(report.valid)
        self.assertEqual(report.entries_verified, 2)
        self.assertEqual(report.head_hash, out2.audit_entry.entry_sha256)
        self.assertTrue(report.to_dict()["valid"])

    def test_verify_detects_sequence_gap_and_broken_previous_hash(self) -> None:
        store = AtomicDataOwnershipStore()
        service = BusinessDataOwnershipService(config=self.config, store=store, log_stream=io.StringIO())
        service.process_alignment(steps.build_valid_ownership_payload("PLT-773", request_id="OWN-SEQ-1"))
        service.process_alignment(steps.build_valid_ownership_payload("PLT-773", request_id="OWN-SEQ-2"))
        entries = list(store.audit_trail())

        bad_seq = (replace(entries[0], sequence=5), entries[1])
        report_seq = service.verify_audit_trail(bad_seq)
        self.assertFalse(report_seq.valid)
        self.assertIn("SEQUENCE_GAP", {v.code for v in report_seq.violations})

        bad_prev = (entries[0], replace(entries[1], previous_hash="f" * 64))
        report_prev = service.verify_audit_trail(bad_prev)
        self.assertFalse(report_prev.valid)
        self.assertIn("BROKEN_HASH_CHAIN", {v.code for v in report_prev.violations})

    def test_file_backed_ownership_store_persists_reloads_and_rolls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = pathlib.Path(tmp) / "ownership_state.json"
            store1 = FileBackedDataOwnershipStore(state_path)
            svc1 = BusinessDataOwnershipService(config=self.config, store=store1, log_stream=io.StringIO())
            out = svc1.process_alignment(steps.build_valid_ownership_payload("PLT-773", request_id="OWN-FILE-1"))
            self.assertTrue(state_path.is_file())

            store2 = FileBackedDataOwnershipStore(state_path)
            svc2 = BusinessDataOwnershipService(config=self.config, store=store2, log_stream=io.StringIO())
            self.assertEqual(store2.get_entity("ENT-PAYMENT-01").owning_service_id, "svc-payment-initiation")
            self.assertEqual(len(store2.audit_trail()), 1)
            self.assertEqual(store2.audit_trail()[0].audit_id, out.audit_entry.audit_id)
            self.assertTrue(svc2.verify_audit_trail().valid)
            self.assertEqual(len(store2.list_entities()), 2)

            # Simulate persistence failure -> rollback preserves prior snapshot
            snap_before = store2.snapshot()
            original_persist = store2._persist_atomic

            def _boom() -> None:
                raise OSError("simulated disk error")

            store2._persist_atomic = _boom  # type: ignore[method-assign]
            try:
                with self.assertRaises(OSError):
                    svc2.process_alignment(
                        steps.build_valid_ownership_payload("PLT-773", request_id="OWN-FILE-2")
                    )
            finally:
                store2._persist_atomic = original_persist  # type: ignore[method-assign]
            self.assertEqual(store2.snapshot(), snap_before)

    def test_report_gaps_is_non_mutating_and_text_log_format_works(self) -> None:
        text_cfg = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "text"}
        )
        store = AtomicDataOwnershipStore()
        logs = io.StringIO()
        svc = BusinessDataOwnershipService(config=text_cfg, store=store, log_stream=logs)

        valid_report = svc.report_gaps(steps.build_valid_ownership_payload("PLT-773"))
        self.assertTrue(valid_report["valid"])
        self.assertEqual(store.audit_trail(), ())

        bad = steps.build_valid_ownership_payload("PLT-773")
        bad["entities"][0]["access_policy"] = "direct-db"
        invalid_report = svc.report_gaps(bad)
        self.assertFalse(invalid_report["valid"])
        self.assertTrue(invalid_report["gaps"])
        self.assertEqual(store.audit_trail(), ())
        self.assertIn("event=bdat_ba.ownership.rejected", logs.getvalue())


class TestBdatBaOwnershipCli(unittest.TestCase):
    def test_cli_ownership_align_validate_verify_and_query(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_path = pathlib.Path(tmp) / "ownership.json"
            payload = json.dumps(steps.build_valid_ownership_payload("PLT-773", request_id="OWN-CLI-1"))
            env = {"BDAT_BA_REPO_ROOT": str(ROOT)}

            # Validate mode
            out_v, err_v = io.StringIO(), io.StringIO()
            rc_v = cli.main(
                ["--domain", "ownership", "--mode", "validate", "--input", "-"],
                stdin=io.StringIO(payload),
                stdout=out_v,
                stderr=err_v,
                env=env,
            )
            self.assertEqual(rc_v, 0)
            self.assertTrue(json.loads(out_v.getvalue())["valid"])

            # Align/process mode with state file
            out_p, err_p = io.StringIO(), io.StringIO()
            rc_p = cli.main(
                [
                    "--domain",
                    "ownership",
                    "--mode",
                    "process",
                    "--input",
                    "-",
                    "--state-file",
                    str(state_path),
                ],
                stdin=io.StringIO(payload),
                stdout=out_p,
                stderr=err_p,
                env=env,
            )
            self.assertEqual(rc_p, 0)
            self.assertEqual(json.loads(out_p.getvalue())["status"], "ALIGNED")

            # Verify audit trail mode
            out_ver, err_ver = io.StringIO(), io.StringIO()
            rc_ver = cli.main(
                [
                    "--domain",
                    "ownership",
                    "--mode",
                    "verify-audit",
                    "--state-file",
                    str(state_path),
                ],
                stdin=io.StringIO(""),
                stdout=out_ver,
                stderr=err_ver,
                env=env,
            )
            self.assertEqual(rc_ver, 0)
            ver_json = json.loads(out_ver.getvalue())
            self.assertTrue(ver_json["valid"])
            self.assertEqual(ver_json["entries_verified"], 1)

            # Query audit trail mode
            out_q, err_q = io.StringIO(), io.StringIO()
            rc_q = cli.main(
                [
                    "--domain",
                    "ownership",
                    "--mode",
                    "query-audit",
                    "--state-file",
                    str(state_path),
                    "--entity-id",
                    "ENT-PAYMENT-01",
                ],
                stdin=io.StringIO(""),
                stdout=out_q,
                stderr=err_q,
                env=env,
            )
            self.assertEqual(rc_q, 0)
            q_json = json.loads(out_q.getvalue())
            self.assertEqual(q_json["count"], 1)
            self.assertEqual(q_json["entries"][0]["card_id"], "PLT-773")

            # Invalid ownership payload returns exit code 2
            bad_payload = json.dumps({"card_id": "PLT-773", "entities": []})
            out_bad, err_bad = io.StringIO(), io.StringIO()
            rc_bad = cli.main(
                ["--domain", "ownership", "--mode", "process", "--input", "-"],
                stdin=io.StringIO(bad_payload),
                stdout=out_bad,
                stderr=err_bad,
                env=env,
            )
            self.assertEqual(rc_bad, 2)
            self.assertEqual(json.loads(out_bad.getvalue())["status"], "REJECTED")


if __name__ == "__main__":
    unittest.main()
