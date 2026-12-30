"""Unit, Gherkin acceptance, and CLI tests for PLT-779 BDAT-BA traceability validation."""
from __future__ import annotations

import io
import json
import pathlib
import signal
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
    AtomicTraceabilityStore,
    CapabilityTraceabilityService,
    ConfigError,
    FileBackedTraceabilityStore,
    TraceabilityConfig,
    TraceabilityValidationError,
    cli,
    validate_and_parse_request,
    validate_choreography_ref,
)
from tests.steps import bdat_ba_capability_traceability_steps as steps

FEATURE_FILE = (
    ROOT
    / "tests"
    / "features"
    / "bdat-ba"
    / "bdat_ba_capability_service_traceability_followup_7.feature"
)


class TestBdatBaGherkinAcceptance(unittest.TestCase):
    def test_gherkin_feature_tags_and_all_scenarios_pass(self) -> None:
        self.assertTrue(FEATURE_FILE.is_file(), f"Missing Gherkin feature: {FEATURE_FILE}")
        content = FEATURE_FILE.read_text(encoding="utf-8")
        for tag in ("@PLT-779", "@UC-BDAT-01", "@BDAT-FS-01", "@BDAT-F01", "@ba-mvp", "@p0", "@happy", "@negative"):
            self.assertIn(tag, content)
        results = steps.run_feature_file(FEATURE_FILE)
        self.assertEqual(len(results), 6)
        self.assertTrue(all(item["status"] == "passed" for item in results))

    def test_undefined_step_fails_closed(self) -> None:
        world = steps.ScenarioWorld()
        with self.assertRaises(LookupError):
            steps.execute_step(world, "a step that does not exist anywhere")


class TestBdatBaConfig(unittest.TestCase):
    def test_default_config_from_empty_env(self) -> None:
        cfg = TraceabilityConfig.from_env({})
        self.assertEqual(cfg.default_choreography_ref, "docs/README.md")
        self.assertTrue(cfg.strict_mode)
        self.assertEqual(cfg.max_capabilities, 200)
        self.assertEqual(cfg.max_services, 500)
        self.assertEqual(cfg.log_format, "json")

    def test_valid_env_overrides(self) -> None:
        cfg = TraceabilityConfig.from_env(
            {
                "BDAT_BA_REPO_ROOT": str(ROOT),
                "BDAT_BA_CHOREOGRAPHY_REF": "README.md",
                "BDAT_BA_STRICT_MODE": "false",
                "BDAT_BA_MAX_CAPABILITIES": "50",
                "BDAT_BA_MAX_SERVICES": "100",
                "BDAT_BA_LOG_FORMAT": "text",
            }
        )
        self.assertEqual(cfg.repo_root, ROOT.resolve())
        self.assertEqual(cfg.default_choreography_ref, "README.md")
        self.assertFalse(cfg.strict_mode)
        self.assertEqual(cfg.max_capabilities, 50)
        self.assertEqual(cfg.max_services, 100)
        self.assertEqual(cfg.log_format, "text")

    def test_invalid_env_values_fail_closed(self) -> None:
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_STRICT_MODE": "maybe"})
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_MAX_CAPABILITIES": "0"})
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_MAX_CAPABILITIES": "not-an-int"})
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_MAX_SERVICES": "99999"})
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_LOG_FORMAT": "xml"})
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_CHOREOGRAPHY_REF": "   "})


class TestBdatBaValidationRules(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})

    def test_non_dict_payload_rejected(self) -> None:
        with self.assertRaises(TraceabilityValidationError) as ctx:
            validate_and_parse_request(["not", "a", "dict"], self.config)
        codes = {v.code for v in ctx.exception.violations}
        self.assertIn("MALFORMED_PAYLOAD", codes)
        err_dict = ctx.exception.to_dict()
        self.assertEqual(err_dict["status"], "REJECTED")
        self.assertEqual(err_dict["card_id"], "UNKNOWN")

    def test_unexpected_top_level_key_rejected_in_strict_mode(self) -> None:
        payload = steps.build_valid_payload("PLT-779")
        payload["unrecognized_field"] = "injected"
        with self.assertRaises(TraceabilityValidationError) as ctx:
            validate_and_parse_request(payload, self.config)
        self.assertIn("UNEXPECTED_FIELD", {v.code for v in ctx.exception.violations})

    def test_unexpected_top_level_key_allowed_when_strict_mode_false(self) -> None:
        non_strict = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_STRICT_MODE": "false"}
        )
        payload = steps.build_valid_payload("PLT-779")
        payload["extra_metadata"] = "ok"
        parsed = validate_and_parse_request(payload, non_strict)
        self.assertEqual(parsed.card_id, "PLT-779")

    def test_choreography_ref_validation_errors(self) -> None:
        self.assertTrue(validate_choreography_ref(123, ROOT))
        self.assertTrue(validate_choreography_ref("", ROOT))
        self.assertTrue(validate_choreography_ref("/etc/passwd", ROOT))
        self.assertTrue(validate_choreography_ref("../escape.md", ROOT))
        self.assertTrue(validate_choreography_ref("docs\\README.md", ROOT))
        self.assertTrue(validate_choreography_ref("docs/DOES_NOT_EXIST.md", ROOT))
        self.assertTrue(validate_choreography_ref("docs", ROOT))
        self.assertEqual(validate_choreography_ref("docs/README.md", ROOT), [])

    def test_duplicate_ids_and_invalid_fields_rejected(self) -> None:
        payload = steps.build_valid_payload("PLT-779")
        payload["card_id"] = "bad card!"
        payload["request_id"] = ""
        payload["actor_role"] = "owner@corp.example"
        payload["services"].append(dict(payload["services"][0]))
        payload["services"][1]["owner"] = ""
        payload["services"][1]["repo_slug"] = "Invalid_Slug!"
        payload["capabilities"].append(dict(payload["capabilities"][0]))
        payload["capabilities"][1]["bdat_layer"] = "unknown-layer"
        payload["capabilities"][1]["criticality"] = "tier-99"
        payload["capabilities"][0]["supporting_service_ids"] = [
            "svc-payment-initiation",
            "svc-payment-initiation",
        ]
        with self.assertRaises(TraceabilityValidationError) as ctx:
            validate_and_parse_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        for expected in (
            "INVALID_FORMAT",
            "MISSING_FIELD",
            "POLICY_ANONYMITY_VIOLATION",
            "DUPLICATE_SERVICE_ID",
            "MISSING_SERVICE_OWNER",
            "DUPLICATE_CAPABILITY_ID",
            "INVALID_BDAT_LAYER",
            "INVALID_CRITICALITY",
            "DUPLICATE_SERVICE_REFERENCE",
        ):
            self.assertIn(expected, codes)

    def test_empty_and_overlimit_collections_and_non_dict_items(self) -> None:
        small_cfg = TraceabilityConfig.from_env(
            {
                "BDAT_BA_REPO_ROOT": str(ROOT),
                "BDAT_BA_MAX_CAPABILITIES": "1",
                "BDAT_BA_MAX_SERVICES": "1",
            }
        )
        payload = steps.build_valid_payload("PLT-779")
        with self.assertRaises(TraceabilityValidationError) as ctx:
            validate_and_parse_request(payload, small_cfg)
        codes = {v.code for v in ctx.exception.violations}
        self.assertIn("COLLECTION_LIMIT_EXCEEDED", codes)

        bad_types = steps.build_valid_payload("PLT-779")
        bad_types["services"] = ["not-a-dict"]
        bad_types["capabilities"] = ["not-a-dict"]
        with self.assertRaises(TraceabilityValidationError) as ctx2:
            validate_and_parse_request(bad_types, self.config)
        self.assertIn("INVALID_TYPE", {v.code for v in ctx2.exception.violations})

        empty_cols = steps.build_valid_payload("PLT-779")
        empty_cols["services"] = []
        empty_cols["capabilities"] = []
        with self.assertRaises(TraceabilityValidationError) as ctx3:
            validate_and_parse_request(empty_cols, self.config)
        self.assertIn("EMPTY_COLLECTION", {v.code for v in ctx3.exception.violations})

    def test_secret_and_local_path_patterns_rejected(self) -> None:
        payload = steps.build_valid_payload("PLT-779")
        payload["services"][0]["name"] = "BEGIN " + "PRIVATE KEY leaked"
        payload["capabilities"][0]["name"] = "Path " + "/" + "Users" + "/local/file"
        with self.assertRaises(TraceabilityValidationError) as ctx:
            validate_and_parse_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        self.assertIn("POLICY_SECRET_VIOLATION", codes)
        self.assertIn("POLICY_ANONYMITY_VIOLATION", codes)


class TestBdatBaServiceAndAtomicStore(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})
        self.fixed_clock = lambda: datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)

    def test_atomic_commit_and_idempotency_conflict_zero_corruption(self) -> None:
        store = AtomicTraceabilityStore()
        logs = io.StringIO()
        svc = CapabilityTraceabilityService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=logs
        )
        payload = steps.build_valid_payload("PLT-779")
        outcome = svc.process_request(payload)
        self.assertEqual(outcome.audit_record.sequence, 1)
        self.assertEqual(outcome.audit_record.timestamp_utc, "2026-12-30T12:00:00Z")

        # Re-submitting same request_id fails closed with ZERO state corruption
        snap = store.snapshot()
        with self.assertRaises(TraceabilityValidationError) as ctx:
            svc.process_request(payload)
        self.assertIn("DUPLICATE_REQUEST_ID", {v.code for v in ctx.exception.violations})
        self.assertEqual(store.snapshot(), snap)

    def test_store_commit_failure_rolls_back_cleanly(self) -> None:
        class FailingHookStore(AtomicTraceabilityStore):
            def _before_swap_hook(self) -> None:
                raise RuntimeError("simulated disk write failure")

        store = FailingHookStore()
        svc = CapabilityTraceabilityService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        before = store.snapshot()
        with self.assertRaises(RuntimeError):
            svc.process_request(steps.build_valid_payload("PLT-779"))
        self.assertEqual(store.snapshot(), before)
        self.assertEqual(len(store.audit_records()), 0)

    def test_report_gaps_is_non_mutating(self) -> None:
        store = AtomicTraceabilityStore()
        svc = CapabilityTraceabilityService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        ok_report = svc.report_gaps(steps.build_valid_payload("PLT-779"))
        self.assertTrue(ok_report["valid"])
        self.assertEqual(ok_report["gaps"], [])
        self.assertEqual(len(store.audit_records()), 0)

        bad = steps.build_valid_payload("PLT-779")
        bad["capabilities"][0]["supporting_service_ids"] = []
        gap_report = svc.report_gaps(bad)
        self.assertFalse(gap_report["valid"])
        self.assertEqual(len(gap_report["gaps"]), 1)
        self.assertEqual(gap_report["gaps"][0]["gap_type"], "MISSING_SUPPORTING_SERVICE")
        self.assertEqual(len(store.audit_records()), 0)

    def test_file_backed_store_persists_and_reloads_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "traceability-state.json"
            store1 = FileBackedTraceabilityStore(state_path)
            svc1 = CapabilityTraceabilityService(
                config=self.config, store=store1, clock=self.fixed_clock, log_stream=io.StringIO()
            )
            outcome = svc1.process_request(steps.build_valid_payload("PLT-779"))
            self.assertTrue(state_path.is_file())

            store2 = FileBackedTraceabilityStore(state_path)
            self.assertIsNotNone(store2.get_capability("CAP-PAYMENTS-01"))
            self.assertIsNotNone(store2.get_service("svc-payment-initiation"))
            self.assertEqual(len(store2.audit_records()), 1)
            self.assertEqual(store2.audit_records()[0].audit_id, outcome.audit_record.audit_id)


class TestBdatBaCli(unittest.TestCase):
    def test_cli_process_and_validate_modes(self) -> None:
        env = {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "json"}
        valid_json = json.dumps(steps.build_valid_payload("PLT-779"))

        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["--mode", "process"], stdin=io.StringIO(valid_json), stdout=out, stderr=err, env=env)
        self.assertEqual(code, 0)
        parsed = json.loads(out.getvalue())
        self.assertEqual(parsed["status"], "RECORDED")
        self.assertEqual(parsed["card_id"], "PLT-779")

        out_val, err_val = io.StringIO(), io.StringIO()
        code_val = cli.main(["--mode", "validate"], stdin=io.StringIO(valid_json), stdout=out_val, stderr=err_val, env=env)
        self.assertEqual(code_val, 0)
        self.assertTrue(json.loads(out_val.getvalue())["valid"])

    def test_cli_rejects_invalid_payload_and_malformed_json(self) -> None:
        env = {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "text"}
        bad = steps.build_valid_payload("PLT-779")
        bad["capabilities"][0]["supporting_service_ids"] = []

        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["--mode", "process"], stdin=io.StringIO(json.dumps(bad)), stdout=out, stderr=err, env=env)
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out.getvalue())["status"], "REJECTED")

        out2, err2 = io.StringIO(), io.StringIO()
        code2 = cli.main(["--mode", "process"], stdin=io.StringIO("{not-json"), stdout=out2, stderr=err2, env=env)
        self.assertEqual(code2, 3)

    def test_cli_file_input_and_state_file_and_sigterm_handler(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            in_path = pathlib.Path(tmpdir) / "req.json"
            state_path = pathlib.Path(tmpdir) / "state.json"
            in_path.write_text(json.dumps(steps.build_valid_payload("PLT-779")), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            code = cli.main(
                ["--mode", "process", "--input", str(in_path), "--state-file", str(state_path)],
                stdout=out,
                stderr=err,
                env={"BDAT_BA_REPO_ROOT": str(ROOT)},
            )
            self.assertEqual(code, 0)
            self.assertTrue(state_path.is_file())

        with self.assertRaises(cli.GracefulShutdown):
            cli._handle_sigterm(signal.SIGTERM, None)


if __name__ == "__main__":
    unittest.main()
