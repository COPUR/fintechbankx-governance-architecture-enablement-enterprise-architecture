"""Unit, Gherkin acceptance, and CLI tests for PLT-787 BDAT-BA service continuity catalog validation."""
from __future__ import annotations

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
    AtomicContinuityStore,
    ConfigError,
    ContinuityValidationError,
    FileBackedContinuityStore,
    ServiceContinuityCatalogService,
    TraceabilityConfig,
    cli,
    validate_and_parse_continuity_request,
)
from tests.steps import bdat_ba_service_continuity_steps as steps

FEATURE_FILE = (
    ROOT
    / "tests"
    / "features"
    / "bdat-ba"
    / "bdat_ba_service_continuity_catalog_followup_9.feature"
)


class TestBdatBaContinuityGherkinAcceptance(unittest.TestCase):
    def test_gherkin_feature_tags_and_all_scenarios_pass(self) -> None:
        self.assertTrue(FEATURE_FILE.is_file(), f"Missing Gherkin feature: {FEATURE_FILE}")
        content = FEATURE_FILE.read_text(encoding="utf-8")
        for tag in (
            "@PLT-787",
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


class TestBdatBaContinuityConfig(unittest.TestCase):
    def test_continuity_limit_env_default_and_override(self) -> None:
        default_cfg = TraceabilityConfig.from_env({})
        self.assertEqual(default_cfg.max_continuity_requirements, 200)

        custom_cfg = TraceabilityConfig.from_env(
            {"BDAT_BA_MAX_CONTINUITY_REQUIREMENTS": "42"}
        )
        self.assertEqual(custom_cfg.max_continuity_requirements, 42)

        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_MAX_CONTINUITY_REQUIREMENTS": "0"})


class TestBdatBaContinuityValidationRules(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})

    def test_non_dict_payload_rejected(self) -> None:
        with self.assertRaises(ContinuityValidationError) as ctx:
            validate_and_parse_continuity_request(["bad"], self.config)
        self.assertIn("MALFORMED_PAYLOAD", {v.code for v in ctx.exception.violations})
        err_dict = ctx.exception.to_dict()
        self.assertEqual(err_dict["status"], "REJECTED")
        self.assertEqual(err_dict["card_id"], "UNKNOWN")

    def test_unexpected_top_level_key_strict_vs_non_strict(self) -> None:
        payload = steps.build_valid_continuity_payload("PLT-787")
        payload["unexpected_key"] = "extra"
        with self.assertRaises(ContinuityValidationError) as ctx:
            validate_and_parse_continuity_request(payload, self.config)
        self.assertIn("UNEXPECTED_FIELD", {v.code for v in ctx.exception.violations})

        non_strict = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_STRICT_MODE": "false"}
        )
        parsed = validate_and_parse_continuity_request(payload, non_strict)
        self.assertEqual(parsed.card_id, "PLT-787")

    def test_duplicate_ids_and_tier_sla_violations_rejected(self) -> None:
        payload = steps.build_valid_continuity_payload("PLT-787")
        payload["card_id"] = "invalid card!"
        payload["request_id"] = "bad request!"
        payload["actor_role"] = "owner@corp.example"
        dup = dict(payload["requirements"][0])
        payload["requirements"].append(dup)
        payload["requirements"][1]["criticality"] = "tier-99"
        payload["requirements"][1]["failover_mode"] = "magic-failover"
        payload["requirements"][1]["rto_minutes"] = -1
        payload["requirements"][1]["rpo_minutes"] = "five"
        payload["requirements"][1]["mtpd_minutes"] = 0
        payload["requirements"][1]["dr_test_cadence_days"] = 0
        payload["requirements"][1]["backup_regions"] = ["uae-central-1", "uae-central-1"]

        with self.assertRaises(ContinuityValidationError) as ctx:
            validate_and_parse_continuity_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        for expected in (
            "INVALID_FORMAT",
            "POLICY_ANONYMITY_VIOLATION",
            "DUPLICATE_REQUIREMENT_ID",
            "DUPLICATE_SERVICE_ID",
            "INVALID_CRITICALITY",
            "INVALID_FAILOVER_MODE",
            "INVALID_METRIC_VALUE",
            "INVALID_TYPE",
            "DUPLICATE_BACKUP_REGION",
        ):
            self.assertIn(expected, codes)

    def test_tier_sla_ceilings_and_runbook_traversal_rejected(self) -> None:
        payload = steps.build_valid_continuity_payload("PLT-787")
        payload["requirements"][0]["rto_minutes"] = 25
        payload["requirements"][0]["rpo_minutes"] = 10
        payload["requirements"][0]["mtpd_minutes"] = 60
        payload["requirements"][0]["dr_test_cadence_days"] = 120
        payload["requirements"][0]["runbook_ref"] = "../escape.md"

        with self.assertRaises(ContinuityValidationError) as ctx:
            validate_and_parse_continuity_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        for expected in (
            "RTO_EXCEEDS_TIER_POLICY",
            "RPO_EXCEEDS_TIER_POLICY",
            "DR_CADENCE_EXCEEDS_TIER_POLICY",
            "INVALID_RUNBOOK_REF",
        ):
            self.assertIn(expected, codes)

    def test_empty_overlimit_and_non_dict_requirements_rejected(self) -> None:
        small_cfg = TraceabilityConfig.from_env(
            {
                "BDAT_BA_REPO_ROOT": str(ROOT),
                "BDAT_BA_MAX_CONTINUITY_REQUIREMENTS": "1",
            }
        )
        with self.assertRaises(ContinuityValidationError) as ctx:
            validate_and_parse_continuity_request(
                steps.build_valid_continuity_payload("PLT-787"), small_cfg
            )
        self.assertIn("COLLECTION_LIMIT_EXCEEDED", {v.code for v in ctx.exception.violations})

        empty_payload = steps.build_valid_continuity_payload("PLT-787")
        empty_payload["requirements"] = []
        with self.assertRaises(ContinuityValidationError) as ctx2:
            validate_and_parse_continuity_request(empty_payload, self.config)
        self.assertIn("EMPTY_COLLECTION", {v.code for v in ctx2.exception.violations})

        bad_type_payload = steps.build_valid_continuity_payload("PLT-787")
        bad_type_payload["requirements"] = ["not-an-object"]
        with self.assertRaises(ContinuityValidationError) as ctx3:
            validate_and_parse_continuity_request(bad_type_payload, self.config)
        self.assertIn("INVALID_TYPE", {v.code for v in ctx3.exception.violations})

        non_list_payload = steps.build_valid_continuity_payload("PLT-787")
        non_list_payload["requirements"] = {"not": "a list"}
        with self.assertRaises(ContinuityValidationError) as ctx4:
            validate_and_parse_continuity_request(non_list_payload, self.config)
        self.assertIn("INVALID_TYPE", {v.code for v in ctx4.exception.violations})

    def test_secret_and_local_path_patterns_rejected(self) -> None:
        payload = steps.build_valid_continuity_payload("PLT-787")
        payload["requirements"][0]["service_name"] = "BEGIN " + "PRIVATE KEY leaked"
        payload["requirements"][1]["service_name"] = "Path " + "/" + "Users" + "/local/file"
        with self.assertRaises(ContinuityValidationError) as ctx:
            validate_and_parse_continuity_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        self.assertIn("POLICY_SECRET_VIOLATION", codes)
        self.assertIn("POLICY_ANONYMITY_VIOLATION", codes)

    def test_booleans_not_accepted_as_numeric_metrics(self) -> None:
        payload = steps.build_valid_continuity_payload("PLT-787")
        payload["requirements"][0]["rto_minutes"] = True
        payload["requirements"][0]["rpo_minutes"] = False
        with self.assertRaises(ContinuityValidationError) as ctx:
            validate_and_parse_continuity_request(payload, self.config)
        self.assertIn("INVALID_TYPE", {v.code for v in ctx.exception.violations})


class TestBdatBaContinuityServiceAndStore(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})
        self.fixed_clock = lambda: datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc)

    def test_atomic_commit_and_duplicate_request_rejection(self) -> None:
        store = AtomicContinuityStore()
        logs = io.StringIO()
        svc = ServiceContinuityCatalogService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=logs
        )
        payload = steps.build_valid_continuity_payload("PLT-787")
        outcome = svc.process_request(payload)
        self.assertEqual(outcome.status, "RECORDED")
        self.assertEqual(outcome.audit_record.sequence, 1)
        self.assertEqual(outcome.audit_record.timestamp_utc, "2026-12-30T12:00:00Z")
        self.assertIsNotNone(store.get_by_service("svc-payment-initiation"))

        snap = store.snapshot()
        with self.assertRaises(ContinuityValidationError) as ctx:
            svc.process_request(payload)
        self.assertIn("DUPLICATE_REQUEST_ID", {v.code for v in ctx.exception.violations})
        self.assertEqual(store.snapshot(), snap)

    def test_store_commit_failure_rolls_back_cleanly(self) -> None:
        class FailingHookStore(AtomicContinuityStore):
            def _before_swap_hook(self) -> None:
                raise RuntimeError("simulated continuity disk write failure")

        store = FailingHookStore()
        svc = ServiceContinuityCatalogService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        before = store.snapshot()
        with self.assertRaises(RuntimeError):
            svc.process_request(steps.build_valid_continuity_payload("PLT-787"))
        self.assertEqual(store.snapshot(), before)
        self.assertEqual(len(store.audit_records()), 0)

    def test_report_gaps_is_non_mutating(self) -> None:
        store = AtomicContinuityStore()
        svc = ServiceContinuityCatalogService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        ok_report = svc.report_gaps(steps.build_valid_continuity_payload("PLT-787"))
        self.assertTrue(ok_report["valid"])
        self.assertEqual(ok_report["gaps"], [])
        self.assertEqual(len(store.audit_records()), 0)

        bad = steps.build_valid_continuity_payload("PLT-787")
        bad["requirements"][0]["runbook_ref"] = ""
        gap_report = svc.report_gaps(bad)
        self.assertFalse(gap_report["valid"])
        self.assertEqual(gap_report["gaps"][0]["gap_type"], "MISSING_RUNBOOK_REF")
        self.assertEqual(len(store.audit_records()), 0)

    def test_file_backed_store_persists_and_reloads_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "continuity-state.json"
            store1 = FileBackedContinuityStore(state_path)
            svc1 = ServiceContinuityCatalogService(
                config=self.config, store=store1, clock=self.fixed_clock, log_stream=io.StringIO()
            )
            outcome = svc1.process_request(steps.build_valid_continuity_payload("PLT-787"))
            self.assertTrue(state_path.is_file())

            store2 = FileBackedContinuityStore(state_path)
            self.assertIsNotNone(store2.get_requirement("CONT-PAYMENTS-01"))
            self.assertIsNotNone(store2.get_by_service("svc-consent-authorization"))
            self.assertEqual(len(store2.audit_records()), 1)
            self.assertEqual(store2.audit_records()[0].audit_id, outcome.audit_record.audit_id)


class TestBdatBaContinuityCli(unittest.TestCase):
    def test_cli_continuity_process_validate_and_reject(self) -> None:
        env = {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "json"}
        valid_json = json.dumps(steps.build_valid_continuity_payload("PLT-787"))

        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            ["--domain", "continuity", "--mode", "process"],
            stdin=io.StringIO(valid_json),
            stdout=out,
            stderr=err,
            env=env,
        )
        self.assertEqual(code, 0)
        parsed = json.loads(out.getvalue())
        self.assertEqual(parsed["status"], "RECORDED")
        self.assertEqual(parsed["card_id"], "PLT-787")

        out_val, err_val = io.StringIO(), io.StringIO()
        code_val = cli.main(
            ["--domain", "continuity", "--mode", "validate"],
            stdin=io.StringIO(valid_json),
            stdout=out_val,
            stderr=err_val,
            env=env,
        )
        self.assertEqual(code_val, 0)
        self.assertTrue(json.loads(out_val.getvalue())["valid"])

        bad = steps.build_valid_continuity_payload("PLT-787")
        bad["requirements"][0]["backup_regions"] = ["uae-central-1"]
        out_bad, err_bad = io.StringIO(), io.StringIO()
        code_bad = cli.main(
            ["--domain", "continuity", "--mode", "process"],
            stdin=io.StringIO(json.dumps(bad)),
            stdout=out_bad,
            stderr=err_bad,
            env={"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "text"},
        )
        self.assertEqual(code_bad, 2)
        self.assertEqual(json.loads(out_bad.getvalue())["status"], "REJECTED")

    def test_cli_continuity_state_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            in_path = pathlib.Path(tmpdir) / "continuity-req.json"
            state_path = pathlib.Path(tmpdir) / "continuity-state.json"
            in_path.write_text(
                json.dumps(steps.build_valid_continuity_payload("PLT-787")),
                encoding="utf-8",
            )
            out, err = io.StringIO(), io.StringIO()
            code = cli.main(
                [
                    "--domain",
                    "continuity",
                    "--mode",
                    "process",
                    "--input",
                    str(in_path),
                    "--state-file",
                    str(state_path),
                ],
                stdout=out,
                stderr=err,
                env={"BDAT_BA_REPO_ROOT": str(ROOT)},
            )
            self.assertEqual(code, 0)
            self.assertTrue(state_path.is_file())


if __name__ == "__main__":
    unittest.main()
