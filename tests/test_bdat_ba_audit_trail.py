"""Unit, Gherkin acceptance, and CLI tests for PLT-772 BDAT-BA audit trail & idempotency."""
from __future__ import annotations

import copy
import io
import json
import pathlib
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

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
)
from tests.steps import bdat_ba_audit_trail_steps as audit_steps

FEATURE_FILE = (
    ROOT
    / "tests"
    / "features"
    / "bdat-ba"
    / "bdat_ba_capability_service_traceability_followup_4.feature"
)


class TestBdatBaAuditTrailGherkinAcceptance(unittest.TestCase):
    def test_gherkin_feature_tags_and_all_scenarios_pass(self) -> None:
        self.assertTrue(FEATURE_FILE.is_file(), f"Missing Gherkin feature: {FEATURE_FILE}")
        content = FEATURE_FILE.read_text(encoding="utf-8")
        for tag in (
            "@PLT-772",
            "@UC-BDAT-01",
            "@BDAT-FS-01",
            "@BDAT-F01",
            "@ba-mvp",
            "@p0",
            "@happy",
            "@negative",
            "@idempotency",
            "@audit",
            "@tamper",
        ):
            self.assertIn(tag, content)
        # Guard against regression to generic boilerplate steps (DEBT-BDAT-BA-6D08A9EC)
        self.assertNotIn("a valid domain request for", content)
        results = audit_steps.run_audit_feature_file(FEATURE_FILE)
        self.assertEqual(len(results), 7)
        self.assertTrue(all(item["status"] == "passed" for item in results))

    def test_undefined_audit_step_fails_closed(self) -> None:
        world = audit_steps.AuditScenarioWorld()
        with self.assertRaises(LookupError):
            audit_steps.execute_audit_step(world, "a nonexistent audit step")


class TestBdatBaAuditChainPrimitives(unittest.TestCase):
    def setUp(self) -> None:
        self.config = TraceabilityConfig.from_env({"BDAT_BA_REPO_ROOT": str(ROOT)})
        self.tick = 0

    def _clock(self) -> datetime:
        ts = datetime(2026, 12, 30, 15, 0, 0, tzinfo=timezone.utc) + timedelta(seconds=self.tick)
        self.tick += 1
        return ts

    def test_empty_chain_verifies_at_genesis_hash(self) -> None:
        from bdat_ba.audit import GENESIS_HASH, verify_audit_chain

        result = verify_audit_chain(())
        self.assertTrue(result.valid)
        self.assertEqual(result.entry_count, 0)
        self.assertEqual(result.head_hash, GENESIS_HASH)
        self.assertEqual(result.violations, ())
        as_dict = result.to_dict()
        self.assertTrue(as_dict["valid"])
        self.assertEqual(as_dict["head_hash"], GENESIS_HASH)

    def test_hash_chain_detects_sequence_gap_broken_link_invalid_transition_and_tamper(self) -> None:
        from bdat_ba.audit import (
            AuditTrailVerificationError,
            verify_audit_chain,
        )

        store = AtomicTraceabilityStore()
        svc = CapabilityTraceabilityService(
            config=self.config, store=store, clock=self._clock, log_stream=io.StringIO()
        )
        p1 = audit_steps.build_traceability_payload(
            request_id="REQ-PLT-772-U1",
            card_id="PLT-772",
            actor_role="Architecture Enablement Squad",
            capability_id="CAP-PAYMENTS-01",
            service_ids=["svc-payment-initiation"],
        )
        p2 = audit_steps.build_traceability_payload(
            request_id="REQ-PLT-772-U2",
            card_id="PLT-772",
            actor_role="Architecture Enablement Squad",
            capability_id="CAP-PAYMENTS-01",
            service_ids=["svc-payment-initiation", "svc-payment-ledger"],
        )
        r1 = svc.process_request(p1).audit_record
        r2 = svc.process_request(p2).audit_record

        # Valid chain passes
        valid_res = verify_audit_chain((r1, r2))
        self.assertTrue(valid_res.valid)
        self.assertEqual(valid_res.head_hash, r2.entry_hash)

        # Sequence gap detected
        bad_seq = replace(r2, sequence=5)
        seq_res = verify_audit_chain((r1, bad_seq))
        self.assertFalse(seq_res.valid)
        self.assertIn("AUDIT_SEQUENCE_INVALID", {v.code for v in seq_res.violations})

        # Broken previous_hash link detected
        bad_prev = replace(r2, previous_hash="f" * 64)
        prev_res = verify_audit_chain((r1, bad_prev))
        self.assertFalse(prev_res.valid)
        self.assertIn("AUDIT_CHAIN_BROKEN", {v.code for v in prev_res.violations})

        # Invalid transition type detected
        bad_trans = replace(r1, transition_type="DELETED")
        trans_res = verify_audit_chain((bad_trans,))
        self.assertFalse(trans_res.valid)
        self.assertIn("AUDIT_INVALID_TRANSITION", {v.code for v in trans_res.violations})

        # Tampered payload field fails entry_hash recomputation
        tampered = replace(r1, actor_role="Unauthorized Role")
        tamper_res = verify_audit_chain((tampered, r2))
        self.assertFalse(tamper_res.valid)
        self.assertIn("AUDIT_CHAIN_TAMPERED", {v.code for v in tamper_res.violations})

        err = AuditTrailVerificationError(tamper_res.violations)
        err_dict = err.to_dict()
        self.assertEqual(err_dict["status"], "TAMPERED")
        self.assertGreaterEqual(len(err_dict["violations"]), 1)

    def test_audit_query_filters_by_all_supported_dimensions(self) -> None:
        store = AtomicTraceabilityStore()
        svc = CapabilityTraceabilityService(
            config=self.config, store=store, clock=self._clock, log_stream=io.StringIO()
        )
        svc.process_request(
            audit_steps.build_traceability_payload(
                request_id="REQ-Q-1",
                card_id="PLT-772",
                actor_role="Architecture Enablement Squad",
                capability_id="CAP-PAYMENTS-01",
                service_ids=["svc-payment-initiation"],
            )
        )
        svc.process_request(
            audit_steps.build_traceability_payload(
                request_id="REQ-Q-2",
                card_id="PLT-772",
                actor_role="Governance Guild",
                capability_id="CAP-PAYMENTS-01",
                service_ids=["svc-payment-initiation", "svc-payment-ledger"],
            )
        )
        svc.process_request(
            audit_steps.build_traceability_payload(
                request_id="REQ-Q-3",
                card_id="PLT-779",
                actor_role="Governance Guild",
                capability_id="CAP-RISK-01",
                service_ids=["svc-fraud-scoring"],
            )
        )

        self.assertEqual(len(svc.query_audit_trail()), 3)
        self.assertEqual(len(svc.query_audit_trail(card_id="PLT-772")), 2)
        self.assertEqual(len(svc.query_audit_trail(request_id="REQ-Q-2")), 1)
        self.assertEqual(len(svc.query_audit_trail(capability_id="CAP-PAYMENTS-01")), 2)
        self.assertEqual(len(svc.query_audit_trail(service_id="svc-payment-ledger")), 1)
        self.assertEqual(len(svc.query_audit_trail(actor_role="Governance Guild")), 2)
        self.assertEqual(len(svc.query_audit_trail(transition_type="UPDATED")), 1)
        self.assertEqual(
            len(
                svc.query_audit_trail(
                    card_id="PLT-772",
                    capability_id="CAP-PAYMENTS-01",
                    actor_role="Governance Guild",
                    transition_type="UPDATED",
                )
            ),
            1,
        )

    def test_idempotent_replay_and_conflict_and_audit_capacity_limit(self) -> None:
        limited_cfg = TraceabilityConfig.from_env(
            {
                "BDAT_BA_REPO_ROOT": str(ROOT),
                "BDAT_BA_AUDIT_MAX_ENTRIES": "2",
                "BDAT_BA_AUDIT_VERIFY_ON_LOAD": "true",
            }
        )
        self.assertEqual(limited_cfg.audit_max_entries, 2)
        self.assertTrue(limited_cfg.audit_verify_on_load)

        store = AtomicTraceabilityStore()
        logs = io.StringIO()
        svc = CapabilityTraceabilityService(
            config=limited_cfg, store=store, clock=self._clock, log_stream=logs
        )
        p1 = audit_steps.build_traceability_payload(
            request_id="REQ-IDEM-1",
            card_id="PLT-772",
            actor_role="Architecture Enablement Squad",
            capability_id="CAP-PAYMENTS-01",
            service_ids=["svc-payment-initiation"],
        )
        first = svc.process_idempotent_request(p1)
        self.assertEqual(first.status, "RECORDED")
        self.assertFalse(first.idempotent_replay)

        # Identical replay returns original audit_id without consuming extra audit capacity
        replay = svc.process_idempotent_request(copy.deepcopy(p1))
        self.assertEqual(replay.status, "IDEMPOTENT_REPLAY")
        self.assertTrue(replay.idempotent_replay)
        self.assertEqual(replay.audit_record.audit_id, first.audit_record.audit_id)
        self.assertEqual(len(store.audit_records()), 1)
        self.assertIn("bdat_ba.traceability.idempotent_replay", logs.getvalue())

        # Conflicting replay raises IDEMPOTENCY_CONFLICT and does not corrupt state
        conflicting = copy.deepcopy(p1)
        conflicting["services"] = [dict(audit_steps.SERVICE_CATALOG_FIXTURES["svc-payment-ledger"])]
        conflicting["capabilities"][0]["supporting_service_ids"] = ["svc-payment-ledger"]
        snap = store.snapshot()
        with self.assertRaises(TraceabilityValidationError) as ctx:
            svc.process_idempotent_request(conflicting)
        self.assertIn("IDEMPOTENCY_CONFLICT", {v.code for v in ctx.exception.violations})
        self.assertEqual(store.snapshot(), snap)

        # Fill second slot, then third request must fail closed with AUDIT_CAPACITY_EXCEEDED
        p2 = audit_steps.build_traceability_payload(
            request_id="REQ-IDEM-2",
            card_id="PLT-772",
            actor_role="Architecture Enablement Squad",
            capability_id="CAP-RISK-01",
            service_ids=["svc-fraud-scoring"],
        )
        svc.process_idempotent_request(p2)

        p3 = audit_steps.build_traceability_payload(
            request_id="REQ-IDEM-3",
            card_id="PLT-772",
            actor_role="Architecture Enablement Squad",
            capability_id="CAP-OPENFINANCE-01",
            service_ids=["svc-consent-authorization"],
        )
        snap_full = store.snapshot()
        with self.assertRaises(TraceabilityValidationError) as cap_ctx:
            svc.process_idempotent_request(p3)
        self.assertIn("AUDIT_CAPACITY_EXCEEDED", {v.code for v in cap_ctx.exception.violations})
        self.assertEqual(store.snapshot(), snap_full)

    def test_file_backed_store_verifies_chain_on_load_and_rejects_tampered_file(self) -> None:
        from bdat_ba.audit import AuditTrailVerificationError

        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "audit-chain.json"
            store1 = FileBackedTraceabilityStore(state_path)
            svc1 = CapabilityTraceabilityService(
                config=self.config, store=store1, clock=self._clock, log_stream=io.StringIO()
            )
            svc1.process_request(
                audit_steps.build_traceability_payload(
                    request_id="REQ-FILE-1",
                    card_id="PLT-772",
                    actor_role="Architecture Enablement Squad",
                    capability_id="CAP-PAYMENTS-01",
                    service_ids=["svc-payment-initiation"],
                )
            )

            # Valid reload succeeds and preserves idempotency index
            store2 = FileBackedTraceabilityStore(state_path, verify_on_load=True)
            self.assertIsNotNone(store2.get_audit_by_request_id("REQ-FILE-1"))

            # Tamper with file and verify fail-closed on reload
            raw = json.loads(state_path.read_text(encoding="utf-8"))
            raw["audit_log"][0]["evidence_sha256"] = "a" * 64
            state_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")

            with self.assertRaises(AuditTrailVerificationError):
                FileBackedTraceabilityStore(state_path, verify_on_load=True)

            # Service verify_audit_trail(raise_on_error=True) also raises
            tampered_store = FileBackedTraceabilityStore(state_path, verify_on_load=False)
            tampered_svc = CapabilityTraceabilityService(
                config=self.config,
                store=tampered_store,
                clock=self._clock,
                log_stream=io.StringIO(),
            )
            with self.assertRaises(AuditTrailVerificationError):
                tampered_svc.verify_audit_trail(raise_on_error=True)

    def test_invalid_audit_config_env_fails_closed(self) -> None:
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_AUDIT_MAX_ENTRIES": "0"})
        with self.assertRaises(ConfigError):
            TraceabilityConfig.from_env({"BDAT_BA_AUDIT_VERIFY_ON_LOAD": "invalid"})


class TestBdatBaAuditCli(unittest.TestCase):
    def test_cli_idempotent_process_audit_query_and_audit_verify_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "state.json"
            env = {"BDAT_BA_REPO_ROOT": str(ROOT), "BDAT_BA_LOG_FORMAT": "json"}
            payload = audit_steps.build_traceability_payload(
                request_id="REQ-CLI-772-1",
                card_id="PLT-772",
                actor_role="Architecture Enablement Squad",
                capability_id="CAP-PAYMENTS-01",
                service_ids=["svc-payment-initiation"],
            )
            payload_json = json.dumps(payload)

            # First idempotent CLI call records
            out1, err1 = io.StringIO(), io.StringIO()
            rc1 = cli.main(
                ["--mode", "process", "--idempotent", "--state-file", str(state_path)],
                stdin=io.StringIO(payload_json),
                stdout=out1,
                stderr=err1,
                env=env,
            )
            self.assertEqual(rc1, 0)
            body1 = json.loads(out1.getvalue())
            self.assertEqual(body1["status"], "RECORDED")
            self.assertFalse(body1["idempotent_replay"])

            # Second identical idempotent CLI call replays cleanly
            out2, err2 = io.StringIO(), io.StringIO()
            rc2 = cli.main(
                ["--mode", "process", "--idempotent", "--state-file", str(state_path)],
                stdin=io.StringIO(payload_json),
                stdout=out2,
                stderr=err2,
                env=env,
            )
            self.assertEqual(rc2, 0)
            body2 = json.loads(out2.getvalue())
            self.assertEqual(body2["status"], "IDEMPOTENT_REPLAY")
            self.assertTrue(body2["idempotent_replay"])
            self.assertEqual(body2["audit_record"]["audit_id"], body1["audit_record"]["audit_id"])

            # Query audit trail via CLI
            out_q, err_q = io.StringIO(), io.StringIO()
            rc_q = cli.main(
                [
                    "--mode",
                    "audit-query",
                    "--state-file",
                    str(state_path),
                    "--capability-id",
                    "CAP-PAYMENTS-01",
                ],
                stdout=out_q,
                stderr=err_q,
                env=env,
            )
            self.assertEqual(rc_q, 0)
            q_body = json.loads(out_q.getvalue())
            self.assertEqual(q_body["count"], 1)
            self.assertEqual(q_body["entries"][0]["request_id"], "REQ-CLI-772-1")

            # Verify valid audit trail via CLI
            out_v, err_v = io.StringIO(), io.StringIO()
            rc_v = cli.main(
                ["--mode", "audit-verify", "--state-file", str(state_path)],
                stdout=out_v,
                stderr=err_v,
                env=env,
            )
            self.assertEqual(rc_v, 0)
            v_body = json.loads(out_v.getvalue())
            self.assertTrue(v_body["valid"])
            self.assertEqual(v_body["entry_count"], 1)

            # Tamper with persisted state and verify CLI returns exit code 4
            raw = json.loads(state_path.read_text(encoding="utf-8"))
            raw["audit_log"][0]["actor_role"] = "Tampered Actor"
            state_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")

            out_t, err_t = io.StringIO(), io.StringIO()
            rc_t = cli.main(
                ["--mode", "audit-verify", "--state-file", str(state_path)],
                stdout=out_t,
                stderr=err_t,
                env=env,
            )
            self.assertEqual(rc_t, 4)
            t_body = json.loads(out_t.getvalue())
            self.assertFalse(t_body["valid"])
            self.assertIn("AUDIT_CHAIN_TAMPERED", {v["code"] for v in t_body["violations"]})

            # Loading tampered state in normal process mode also returns exit code 4
            out_p, err_p = io.StringIO(), io.StringIO()
            rc_p = cli.main(
                ["--mode", "process", "--state-file", str(state_path)],
                stdin=io.StringIO(payload_json),
                stdout=out_p,
                stderr=err_p,
                env=env,
            )
            self.assertEqual(rc_p, 4)


if __name__ == "__main__":
    unittest.main()
