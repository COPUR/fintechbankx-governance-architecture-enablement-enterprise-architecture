"""Unit, Gherkin acceptance, and CLI tests for PLT-777 BDAT-BA service continuity catalog audit trail."""
from __future__ import annotations

import io
import json
import pathlib
import signal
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
    AtomicContinuityStore,
    ContinuityCatalogError,
    FileBackedContinuityStore,
    ServiceContinuityCatalogService,
    TraceabilityConfig,
    continuity_cli,
    validate_and_parse_continuity_request,
)
from tests.steps import bdat_ba_service_continuity_steps as steps

FEATURE_FILE = (
    ROOT
    / "tests"
    / "features"
    / "bdat-ba"
    / "bdat_ba_service_continuity_catalog_followup_6.feature"
)


class TestBdatBaContinuityGherkinAcceptance(unittest.TestCase):
    def test_gherkin_feature_tags_and_all_scenarios_pass(self) -> None:
        self.assertTrue(FEATURE_FILE.is_file(), f"Missing Gherkin feature: {FEATURE_FILE}")
        content = FEATURE_FILE.read_text(encoding="utf-8")
        for tag in (
            "@PLT-777",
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
        self.assertEqual(len(results), 7)
        self.assertTrue(all(item["status"] == "passed" for item in results))

    def test_undefined_step_fails_closed(self) -> None:
        world = steps.ContinuityScenarioWorld()
        with self.assertRaises(LookupError):
            steps.execute_step(world, "an undefined continuity step")


class TestBdatBaContinuityValidation(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})

    def test_non_dict_payload_rejected(self) -> None:
        with self.assertRaises(ContinuityCatalogError) as ctx:
            validate_and_parse_continuity_request("not-a-dict", self.config)
        self.assertIn("MALFORMED_PAYLOAD", {v.code for v in ctx.exception.violations})
        err_dict = ctx.exception.to_dict()
        self.assertEqual(err_dict["status"], "REJECTED")
        self.assertEqual(err_dict["card_id"], "UNKNOWN")

    def test_unexpected_top_level_key_strict_vs_non_strict(self) -> None:
        payload = steps.build_valid_continuity_payload("PLT-777")
        payload["injected"] = True
        with self.assertRaises(ContinuityCatalogError) as ctx:
            validate_and_parse_continuity_request(payload, self.config)
        self.assertIn("UNEXPECTED_FIELD", {v.code for v in ctx.exception.violations})

        non_strict = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_STRICT_MODE": "false"}
        )
        parsed = validate_and_parse_continuity_request(payload, non_strict)
        self.assertEqual(parsed.card_id, "PLT-777")

    def test_invalid_fields_and_bounds_rejected(self) -> None:
        payload = steps.build_valid_continuity_payload("PLT-777")
        payload["card_id"] = "bad card"
        payload["request_id"] = ""
        payload["actor_role"] = "user@corp.example"
        payload["action"] = "DELETE_ALL"
        payload["requirements"].append(dict(payload["requirements"][0]))
        payload["requirements"][0]["continuity_tier"] = "tier-99"
        payload["requirements"][0]["rto_minutes"] = 0
        payload["requirements"][0]["rpo_minutes"] = -5
        payload["requirements"][0]["recovery_strategy"] = "magic"
        payload["requirements"][0]["last_dr_test_utc"] = "not-a-timestamp"
        payload["requirements"][1]["rto_minutes"] = 10
        payload["requirements"][1]["rpo_minutes"] = 20
        payload["requirements"][1]["owner"] = ""

        with self.assertRaises(ContinuityCatalogError) as ctx:
            validate_and_parse_continuity_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        for expected in (
            "INVALID_FORMAT",
            "MISSING_FIELD",
            "POLICY_ANONYMITY_VIOLATION",
            "INVALID_ACTION",
            "DUPLICATE_REQUIREMENT_ID",
            "INVALID_CONTINUITY_TIER",
            "INVALID_RTO_MINUTES",
            "INVALID_RPO_MINUTES",
            "INVALID_RECOVERY_STRATEGY",
            "INVALID_TIMESTAMP",
            "RPO_EXCEEDS_RTO",
            "MISSING_REQUIREMENT_OWNER",
        ):
            self.assertIn(expected, codes)

    def test_empty_non_list_and_overlimit_requirements_rejected(self) -> None:
        bad_type = steps.build_valid_continuity_payload("PLT-777")
        bad_type["requirements"] = "not-a-list"
        with self.assertRaises(ContinuityCatalogError) as ctx:
            validate_and_parse_continuity_request(bad_type, self.config)
        self.assertIn("INVALID_TYPE", {v.code for v in ctx.exception.violations})

        empty_req = steps.build_valid_continuity_payload("PLT-777")
        empty_req["requirements"] = []
        with self.assertRaises(ContinuityCatalogError) as ctx2:
            validate_and_parse_continuity_request(empty_req, self.config)
        self.assertIn("EMPTY_COLLECTION", {v.code for v in ctx2.exception.violations})

        non_dict_item = steps.build_valid_continuity_payload("PLT-777")
        non_dict_item["requirements"] = [123]
        with self.assertRaises(ContinuityCatalogError) as ctx3:
            validate_and_parse_continuity_request(non_dict_item, self.config)
        self.assertIn("INVALID_TYPE", {v.code for v in ctx3.exception.violations})

        small_cfg = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_MAX_CAPABILITIES": "1"}
        )
        with self.assertRaises(ContinuityCatalogError) as ctx4:
            validate_and_parse_continuity_request(
                steps.build_valid_continuity_payload("PLT-777"), small_cfg
            )
        self.assertIn("COLLECTION_LIMIT_EXCEEDED", {v.code for v in ctx4.exception.violations})

    def test_secret_and_boolean_rto_rejected(self) -> None:
        payload = steps.build_valid_continuity_payload("PLT-777")
        payload["requirements"][0]["service_name"] = "BEGIN " + "PRIVATE KEY leaked"
        payload["requirements"][0]["rto_minutes"] = True
        payload["requirements"][0]["rpo_minutes"] = False
        with self.assertRaises(ContinuityCatalogError) as ctx:
            validate_and_parse_continuity_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        self.assertIn("POLICY_SECRET_VIOLATION", codes)
        self.assertIn("INVALID_RTO_MINUTES", codes)
        self.assertIn("INVALID_RPO_MINUTES", codes)


class TestBdatBaContinuityServiceAndAuditTrail(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})
        self.fixed_clock = lambda: datetime(2026, 12, 30, 15, 30, 0, tzinfo=timezone.utc)

    def test_hash_chained_audit_trail_query_and_export(self) -> None:
        store = AtomicContinuityStore()
        logs = io.StringIO()
        svc = ServiceContinuityCatalogService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=logs
        )

        reg = svc.process_request(
            steps.build_valid_continuity_payload(
                "PLT-777", request_id="REQ-PLT-777-1", action="REGISTER"
            )
        )
        self.assertEqual(reg.audit_entry.sequence, 1)
        self.assertEqual(reg.audit_entry.previous_hash, "0" * 64)
        self.assertEqual(reg.audit_entry.timestamp_utc, "2026-12-30T15:30:00Z")

        upd_payload = steps.build_valid_continuity_payload(
            "PLT-777", request_id="REQ-PLT-777-2", action="UPDATE"
        )
        upd_payload["actor_role"] = "Platform Resilience Squad"
        upd_payload["requirements"] = [upd_payload["requirements"][0]]
        upd_payload["requirements"][0]["rto_minutes"] = 5
        upd = svc.process_request(upd_payload)
        self.assertEqual(upd.audit_entry.sequence, 2)
        self.assertEqual(upd.audit_entry.previous_hash, reg.audit_entry.entry_hash)

        # Query filters
        self.assertEqual(len(svc.query_audit_trail(card_id="PLT-777")), 2)
        self.assertEqual(len(svc.query_audit_trail(requirement_id="CONT-OPENFINANCE-01")), 1)
        self.assertEqual(len(svc.query_audit_trail(actor_role="Platform Resilience Squad")), 1)
        self.assertEqual(len(svc.query_audit_trail(action="UPDATE")), 1)
        self.assertEqual(len(svc.query_audit_trail(card_id="PLT-999")), 0)

        # Export bundle
        exported = svc.export_audit_trail()
        self.assertTrue(exported["verification"]["valid"])
        self.assertEqual(exported["verification"]["entry_count"], 2)
        self.assertEqual(exported["verification"]["head_hash"], upd.audit_entry.entry_hash)
        self.assertEqual(len(exported["entries"]), 2)

    def test_duplicate_request_and_duplicate_register_zero_corruption(self) -> None:
        store = AtomicContinuityStore()
        svc = ServiceContinuityCatalogService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        payload = steps.build_valid_continuity_payload("PLT-777", request_id="REQ-DUP-1")
        svc.process_request(payload)
        snap = store.snapshot()

        with self.assertRaises(ContinuityCatalogError) as ctx:
            svc.process_request(payload)
        self.assertIn("DUPLICATE_REQUEST_ID", {v.code for v in ctx.exception.violations})
        self.assertEqual(store.snapshot(), snap)

        payload2 = steps.build_valid_continuity_payload("PLT-777", request_id="REQ-DUP-2")
        with self.assertRaises(ContinuityCatalogError) as ctx2:
            svc.process_request(payload2)
        self.assertIn("DUPLICATE_REQUIREMENT_ID", {v.code for v in ctx2.exception.violations})
        self.assertEqual(store.snapshot(), snap)

    def test_store_commit_failure_rolls_back_cleanly(self) -> None:
        class FailingHookStore(AtomicContinuityStore):
            def _before_swap_hook(self) -> None:
                raise RuntimeError("simulated commit failure")

        store = FailingHookStore()
        svc = ServiceContinuityCatalogService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        before = store.snapshot()
        with self.assertRaises(RuntimeError):
            svc.process_request(steps.build_valid_continuity_payload("PLT-777"))
        self.assertEqual(store.snapshot(), before)
        self.assertEqual(len(store.audit_entries()), 0)

    def test_verify_audit_trail_detects_sequence_and_chain_and_hash_tampering(self) -> None:
        store = AtomicContinuityStore()
        svc = ServiceContinuityCatalogService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        svc.process_request(
            steps.build_valid_continuity_payload("PLT-777", request_id="REQ-T-1", action="REGISTER")
        )
        svc.process_request(
            steps.build_valid_continuity_payload("PLT-777", request_id="REQ-T-2", action="UPDATE")
        )

        # Tamper sequence and previous_hash on entry 2
        store._audit_log[1] = replace(
            store._audit_log[1],
            sequence=99,
            previous_hash="f" * 64,
        )
        result = svc.verify_audit_trail()
        self.assertFalse(result.valid)
        codes = {v.code for v in result.violations}
        self.assertIn("AUDIT_SEQUENCE_GAP", codes)
        self.assertIn("AUDIT_CHAIN_BROKEN", codes)
        self.assertIn("AUDIT_HASH_MISMATCH", codes)

    def test_validate_only_report_is_non_mutating(self) -> None:
        store = AtomicContinuityStore()
        svc = ServiceContinuityCatalogService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        ok_report = svc.validate_report(steps.build_valid_continuity_payload("PLT-777"))
        self.assertTrue(ok_report["valid"])
        self.assertEqual(len(store.audit_entries()), 0)

        bad = steps.build_valid_continuity_payload("PLT-777")
        bad["requirements"][0]["rpo_minutes"] = 999
        bad_report = svc.validate_report(bad)
        self.assertFalse(bad_report["valid"])
        self.assertEqual(len(store.audit_entries()), 0)

    def test_file_backed_continuity_store_persists_reloads_and_detects_disk_tamper(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "continuity-state.json"
            store1 = FileBackedContinuityStore(state_path)
            svc1 = ServiceContinuityCatalogService(
                config=self.config, store=store1, clock=self.fixed_clock, log_stream=io.StringIO()
            )
            outcome = svc1.process_request(steps.build_valid_continuity_payload("PLT-777"))
            self.assertTrue(state_path.is_file())

            store2 = FileBackedContinuityStore(state_path)
            svc2 = ServiceContinuityCatalogService(
                config=self.config, store=store2, clock=self.fixed_clock, log_stream=io.StringIO()
            )
            self.assertIsNotNone(store2.get_requirement("CONT-PAYMENTS-01"))
            self.assertEqual(len(store2.audit_entries()), 1)
            self.assertEqual(store2.audit_entries()[0].audit_id, outcome.audit_entry.audit_id)
            self.assertTrue(svc2.verify_audit_trail().valid)

            # Tamper with JSON file on disk
            raw = json.loads(state_path.read_text(encoding="utf-8"))
            raw["audit_log"][0]["actor_role"] = "Tampered On Disk"
            state_path.write_text(json.dumps(raw), encoding="utf-8")

            store3 = FileBackedContinuityStore(state_path)
            svc3 = ServiceContinuityCatalogService(
                config=self.config, store=store3, clock=self.fixed_clock, log_stream=io.StringIO()
            )
            self.assertFalse(svc3.verify_audit_trail().valid)


class TestBdatBaContinuityCli(unittest.TestCase):
    def test_cli_process_validate_verify_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "continuity.json"
            in_path = pathlib.Path(tmpdir) / "req.json"
            payload = steps.build_valid_continuity_payload("PLT-777")
            in_path.write_text(json.dumps(payload), encoding="utf-8")
            env = {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "json"}

            out, err = io.StringIO(), io.StringIO()
            code = continuity_cli.main(
                ["--mode", "process", "--input", str(in_path), "--state-file", str(state_path)],
                stdout=out,
                stderr=err,
                env=env,
            )
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out.getvalue())["status"], "RECORDED")

            out_val, err_val = io.StringIO(), io.StringIO()
            code_val = continuity_cli.main(
                ["--mode", "validate"],
                stdin=io.StringIO(json.dumps(payload)),
                stdout=out_val,
                stderr=err_val,
                env=env,
            )
            self.assertEqual(code_val, 0)
            self.assertTrue(json.loads(out_val.getvalue())["valid"])

            out_ver, err_ver = io.StringIO(), io.StringIO()
            code_ver = continuity_cli.main(
                ["--mode", "verify-audit", "--state-file", str(state_path)],
                stdout=out_ver,
                stderr=err_ver,
                env=env,
            )
            self.assertEqual(code_ver, 0)
            self.assertTrue(json.loads(out_ver.getvalue())["valid"])

            out_exp, err_exp = io.StringIO(), io.StringIO()
            code_exp = continuity_cli.main(
                ["--mode", "export-audit", "--state-file", str(state_path)],
                stdout=out_exp,
                stderr=err_exp,
                env=env,
            )
            self.assertEqual(code_exp, 0)
            self.assertEqual(len(json.loads(out_exp.getvalue())["entries"]), 1)

    def test_cli_error_codes_and_sigterm(self) -> None:
        env = {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "text"}
        bad = steps.build_valid_continuity_payload("PLT-777")
        bad["requirements"][0]["rpo_minutes"] = 999

        out, err = io.StringIO(), io.StringIO()
        code = continuity_cli.main(
            ["--mode", "process"],
            stdin=io.StringIO(json.dumps(bad)),
            stdout=out,
            stderr=err,
            env=env,
        )
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out.getvalue())["status"], "REJECTED")

        out2, err2 = io.StringIO(), io.StringIO()
        code2 = continuity_cli.main(
            ["--mode", "process"],
            stdin=io.StringIO("{bad-json"),
            stdout=out2,
            stderr=err2,
            env=env,
        )
        self.assertEqual(code2, 3)

        with self.assertRaises(continuity_cli.GracefulShutdown):
            continuity_cli._handle_sigterm(signal.SIGTERM, None)


if __name__ == "__main__":
    unittest.main()
