"""Unit, Gherkin acceptance, and CLI tests for PLT-770 BDAT-BA service continuity idempotency."""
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
    AtomicContinuityStore,
    ConfigError,
    ContinuityValidationError,
    FileBackedContinuityStore,
    IdempotencyConflictError,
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
    / "bdat_ba_service_continuity_catalog_followup_3.feature"
)


class TestBdatBaContinuityGherkinAcceptance(unittest.TestCase):
    def test_gherkin_feature_tags_and_all_scenarios_pass(self) -> None:
        self.assertTrue(FEATURE_FILE.is_file(), f"Missing Gherkin feature: {FEATURE_FILE}")
        content = FEATURE_FILE.read_text(encoding="utf-8")
        for tag in (
            "@PLT-770",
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
        world = steps.ContinuityScenarioWorld()
        with self.assertRaises(LookupError):
            steps.execute_step(world, "a continuity step that does not exist")


class TestBdatBaContinuityConfig(unittest.TestCase):
    def test_continuity_max_requirements_config_defaults_and_bounds(self) -> None:
        cfg = TraceabilityConfig.from_env({})
        self.assertEqual(cfg.max_continuity_requirements, 200)

        custom = TraceabilityConfig.from_env({"BDAT_BA_MAX_CONTINUITY_REQUIREMENTS": "75"})
        self.assertEqual(custom.max_continuity_requirements, 75)

        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_MAX_CONTINUITY_REQUIREMENTS": "0"})
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_MAX_CONTINUITY_REQUIREMENTS": "abc"})


class TestBdatBaContinuityValidation(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})

    def test_non_dict_and_strict_mode_top_level_keys(self) -> None:
        with self.assertRaises(ContinuityValidationError) as ctx:
            validate_and_parse_continuity_request(["bad"], self.config)
        self.assertIn("MALFORMED_PAYLOAD", {v.code for v in ctx.exception.violations})
        self.assertEqual(ctx.exception.to_dict()["status"], "REJECTED")

        payload = steps.build_valid_continuity_payload("PLT-770")
        payload["unexpected_extra"] = True
        with self.assertRaises(ContinuityValidationError) as ctx2:
            validate_and_parse_continuity_request(payload, self.config)
        self.assertIn("UNEXPECTED_FIELD", {v.code for v in ctx2.exception.violations})

        non_strict = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_STRICT_MODE": "false"}
        )
        parsed = validate_and_parse_continuity_request(payload, non_strict)
        self.assertEqual(parsed.card_id, "PLT-770")

    def test_idempotency_key_and_requirement_field_validation(self) -> None:
        payload = steps.build_valid_continuity_payload("PLT-770", idempotency_key="bad")
        payload["card_id"] = "invalid card!"
        payload["request_id"] = ""
        payload["actor_role"] = "user@corp.example"
        payload["requirements"].append(dict(payload["requirements"][0]))
        payload["requirements"][1]["continuity_tier"] = "tier-99"
        payload["requirements"][1]["failover_mode"] = "manual-hope"
        payload["requirements"][1]["rto_minutes"] = -5
        payload["requirements"][1]["rpo_minutes"] = "not-int"
        payload["requirements"][1]["recovery_runbook_ref"] = "../escape.md"

        with self.assertRaises(ContinuityValidationError) as ctx:
            validate_and_parse_continuity_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        for expected in (
            "INVALID_IDEMPOTENCY_KEY",
            "INVALID_FORMAT",
            "MISSING_FIELD",
            "POLICY_ANONYMITY_VIOLATION",
            "DUPLICATE_REQUIREMENT_ID",
            "DUPLICATE_SERVICE_CONTINUITY",
            "INVALID_CONTINUITY_TIER",
            "INVALID_FAILOVER_MODE",
            "INVALID_RTO_MINUTES",
            "INVALID_RPO_MINUTES",
            "INVALID_RUNBOOK_REF",
        ):
            self.assertIn(expected, codes)

    def test_rpo_exceeds_rto_and_rpo_exceeds_tier_limit_rejected(self) -> None:
        payload = steps.build_valid_continuity_payload("PLT-770")
        payload["requirements"][0]["continuity_tier"] = "tier-0"
        payload["requirements"][0]["rto_minutes"] = 10
        payload["requirements"][0]["rpo_minutes"] = 12
        with self.assertRaises(ContinuityValidationError) as ctx:
            validate_and_parse_continuity_request(payload, self.config)
        codes = {v.code for v in ctx.exception.violations}
        self.assertIn("RPO_EXCEEDS_RTO", codes)
        self.assertIn("RPO_EXCEEDS_TIER_LIMIT", codes)
        self.assertTrue(ctx.exception.gaps)

    def test_empty_overlimit_and_non_dict_requirements_rejected(self) -> None:
        small_cfg = TraceabilityConfig.from_env(
            {
                "BDAT_BA_REPO_ROOT": str(ROOT),
                "BDAT_BA_MAX_CONTINUITY_REQUIREMENTS": "1",
            }
        )
        payload = steps.build_valid_continuity_payload("PLT-770")
        with self.assertRaises(ContinuityValidationError) as ctx:
            validate_and_parse_continuity_request(payload, small_cfg)
        self.assertIn("COLLECTION_LIMIT_EXCEEDED", {v.code for v in ctx.exception.violations})

        bad_type = steps.build_valid_continuity_payload("PLT-770")
        bad_type["requirements"] = ["not-a-dict"]
        with self.assertRaises(ContinuityValidationError) as ctx2:
            validate_and_parse_continuity_request(bad_type, self.config)
        self.assertIn("INVALID_TYPE", {v.code for v in ctx2.exception.violations})

        empty_req = steps.build_valid_continuity_payload("PLT-770")
        empty_req["requirements"] = []
        with self.assertRaises(ContinuityValidationError) as ctx3:
            validate_and_parse_continuity_request(empty_req, self.config)
        self.assertIn("EMPTY_COLLECTION", {v.code for v in ctx3.exception.violations})

        bad_list = steps.build_valid_continuity_payload("PLT-770")
        bad_list["requirements"] = "not-a-list"
        with self.assertRaises(ContinuityValidationError) as ctx4:
            validate_and_parse_continuity_request(bad_list, self.config)
        self.assertIn("INVALID_TYPE", {v.code for v in ctx4.exception.violations})


class TestBdatBaContinuityServiceAndIdempotency(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})
        self.fixed_clock = lambda: datetime(2026, 12, 30, 17, 0, 0, tzinfo=timezone.utc)

    def test_idempotent_replay_and_conflict_and_text_logging(self) -> None:
        text_cfg = TraceabilityConfig.from_env(
            {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "text"}
        )
        store = AtomicContinuityStore()
        logs = io.StringIO()
        svc = ServiceContinuityCatalogService(
            config=text_cfg, store=store, clock=self.fixed_clock, log_stream=logs
        )

        payload = steps.build_valid_continuity_payload("PLT-770", idempotency_key="IDEM-KEY-001")
        first = svc.process_request(payload)
        self.assertEqual(first.status, "RECORDED")
        self.assertFalse(first.idempotent_replay)
        self.assertEqual(first.requirements_recorded, 2)
        self.assertEqual(first.to_dict()["status"], "RECORDED")
        self.assertIsNotNone(store.get_requirement("CONT-PAYMENTS-01"))
        self.assertEqual(len(store.audit_records()), 1)

        # Replay with identical payload (even if requirements list order differs, canonical hash matches)
        reordered = copy.deepcopy(payload)
        reordered["requirements"] = list(reversed(reordered["requirements"]))
        replayed = svc.process_request(reordered)
        self.assertEqual(replayed.status, "REPLAYED")
        self.assertTrue(replayed.idempotent_replay)
        self.assertEqual(replayed.audit_record, first.audit_record)
        self.assertEqual(len(store.audit_records()), 1)

        # Mutated payload with same idempotency_key raises IdempotencyConflictError with zero state corruption
        snap = store.snapshot()
        mutated = copy.deepcopy(payload)
        mutated["requirements"][0]["rpo_minutes"] = 4
        with self.assertRaises(IdempotencyConflictError) as ctx:
            svc.process_request(mutated)
        self.assertEqual(ctx.exception.idempotency_key, "IDEM-KEY-001")
        self.assertIn("IDEMPOTENCY_CONFLICT", {v.code for v in ctx.exception.violations})
        self.assertEqual(ctx.exception.to_dict()["status"], "REJECTED")
        self.assertEqual(store.snapshot(), snap)
        self.assertIn("bdat_ba.continuity.replayed", logs.getvalue())
        self.assertIn("bdat_ba.continuity.idempotency_conflict", logs.getvalue())

    def test_file_backed_store_persists_idempotency_across_restarts(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = pathlib.Path(tmpdir) / "continuity-state.json"
            store1 = FileBackedContinuityStore(state_file)
            svc1 = ServiceContinuityCatalogService(
                config=self.config, store=store1, clock=self.fixed_clock, log_stream=io.StringIO()
            )
            payload = steps.build_valid_continuity_payload("PLT-770", idempotency_key="IDEM-PERSIST-01")
            first = svc1.process_request(payload)

            # Simulate restart by loading a fresh store from the same JSON file
            store2 = FileBackedContinuityStore(state_file)
            svc2 = ServiceContinuityCatalogService(
                config=self.config, store=store2, clock=self.fixed_clock, log_stream=io.StringIO()
            )
            replayed = svc2.process_request(copy.deepcopy(payload))
            self.assertEqual(replayed.status, "REPLAYED")
            self.assertTrue(replayed.idempotent_replay)
            self.assertEqual(replayed.audit_record, first.audit_record)
            self.assertEqual(len(store2.audit_records()), 1)

            mutated = copy.deepcopy(payload)
            mutated["requirements"][0]["failover_mode"] = "active-passive"
            with self.assertRaises(IdempotencyConflictError):
                svc2.process_request(mutated)
            self.assertEqual(len(store2.audit_records()), 1)

    def test_store_commit_failure_rolls_back_cleanly(self) -> None:
        class FailingStore(AtomicContinuityStore):
            def _before_swap_hook(self) -> None:
                raise OSError("simulated continuity store failure")

        store = FailingStore()
        svc = ServiceContinuityCatalogService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        snap = store.snapshot()
        with self.assertRaises(OSError):
            svc.process_request(steps.build_valid_continuity_payload("PLT-770", idempotency_key="IDEM-FAIL-01"))
        self.assertEqual(store.snapshot(), snap)
        self.assertIsNone(store.get_idempotency_record("IDEM-FAIL-01"))

    def test_report_gaps_is_non_mutating(self) -> None:
        store = AtomicContinuityStore()
        svc = ServiceContinuityCatalogService(
            config=self.config, store=store, clock=self.fixed_clock, log_stream=io.StringIO()
        )
        valid_report = svc.report_gaps(steps.build_valid_continuity_payload("PLT-770"))
        self.assertTrue(valid_report["valid"])
        self.assertEqual(store.audit_records(), ())

        bad = steps.build_valid_continuity_payload("PLT-770")
        bad["requirements"][0]["owner"] = ""
        bad_report = svc.report_gaps(bad)
        self.assertFalse(bad_report["valid"])
        self.assertTrue(bad_report["gaps"])
        self.assertEqual(store.audit_records(), ())


class TestBdatBaContinuityCli(unittest.TestCase):
    def test_cli_continuity_process_replay_conflict_and_validate(self) -> None:
        payload = steps.build_valid_continuity_payload("PLT-770", idempotency_key="IDEM-CLI-001")
        env = {"BDAT_BA_REPO_ROOT": str(ROOT)}

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "cli-continuity-state.json"

            # First process run -> RECORDED (exit 0)
            out1, err1 = io.StringIO(), io.StringIO()
            rc1 = cli.main(
                ["--catalog", "continuity", "--mode", "process", "--state-file", str(state_path)],
                stdin=io.StringIO(json.dumps(payload)),
                stdout=out1,
                stderr=err1,
                env=env,
            )
            self.assertEqual(rc1, 0)
            res1 = json.loads(out1.getvalue())
            self.assertEqual(res1["status"], "RECORDED")
            self.assertFalse(res1["idempotent_replay"])

            # Replay same key + payload -> REPLAYED (exit 0)
            out2, err2 = io.StringIO(), io.StringIO()
            rc2 = cli.main(
                ["--catalog", "continuity", "--mode", "process", "--state-file", str(state_path)],
                stdin=io.StringIO(json.dumps(payload)),
                stdout=out2,
                stderr=err2,
                env=env,
            )
            self.assertEqual(rc2, 0)
            res2 = json.loads(out2.getvalue())
            self.assertEqual(res2["status"], "REPLAYED")
            self.assertTrue(res2["idempotent_replay"])
            self.assertEqual(res2["audit_record"], res1["audit_record"])

            # Mutated payload with same key -> REJECTED (exit 2)
            mutated = copy.deepcopy(payload)
            mutated["requirements"][0]["rto_minutes"] = 5
            out3, err3 = io.StringIO(), io.StringIO()
            rc3 = cli.main(
                ["--catalog", "continuity", "--mode", "process", "--state-file", str(state_path)],
                stdin=io.StringIO(json.dumps(mutated)),
                stdout=out3,
                stderr=err3,
                env=env,
            )
            self.assertEqual(rc3, 2)
            res3 = json.loads(out3.getvalue())
            self.assertEqual(res3["status"], "REJECTED")

            # Validate mode -> valid (exit 0)
            out4, err4 = io.StringIO(), io.StringIO()
            rc4 = cli.main(
                ["--catalog", "continuity", "--mode", "validate"],
                stdin=io.StringIO(json.dumps(payload)),
                stdout=out4,
                stderr=err4,
                env=env,
            )
            self.assertEqual(rc4, 0)
            self.assertTrue(json.loads(out4.getvalue())["valid"])


if __name__ == "__main__":
    unittest.main()
