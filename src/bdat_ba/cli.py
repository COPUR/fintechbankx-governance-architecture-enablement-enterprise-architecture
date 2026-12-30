"""Twelve-Factor CLI entrypoint for BDAT-BA capability-to-service traceability."""
from __future__ import annotations

import argparse
import json
import pathlib
import signal
import sys
from typing import Mapping, Sequence, TextIO

from bdat_ba.audit import AuditTrailVerificationError
from bdat_ba.config import ConfigError, TraceabilityConfig
from bdat_ba.models import TraceabilityValidationError
from bdat_ba.service import CapabilityTraceabilityService
from bdat_ba.store import AtomicTraceabilityStore, FileBackedTraceabilityStore


class GracefulShutdown(SystemExit):
    """Raised when the CLI receives SIGTERM for disposable shutdown (Factor IX)."""


def _handle_sigterm(_signum: int, _frame: object) -> None:
    raise GracefulShutdown(143)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bdat-ba-traceability",
        description="Validate, record, query, and verify banking capability to service traceability.",
    )
    parser.add_argument(
        "--mode",
        choices=("process", "validate", "audit-query", "audit-verify"),
        default="process",
        help="Run commit ('process'), gap check ('validate'), or audit ('audit-query'/'audit-verify').",
    )
    parser.add_argument(
        "--idempotent",
        action="store_true",
        help="Enable idempotent replay handling when processing repeated requests.",
    )
    parser.add_argument(
        "--input",
        default="-",
        help="Path to JSON traceability payload, or '-' to read from stdin.",
    )
    parser.add_argument(
        "--state-file",
        default=None,
        help="Optional path to atomic JSON state file for one-off admin runs.",
    )
    parser.add_argument("--card-id", default=None, help="Filter audit-query by card_id.")
    parser.add_argument("--request-id", default=None, help="Filter audit-query by request_id.")
    parser.add_argument("--capability-id", default=None, help="Filter audit-query by capability_id.")
    parser.add_argument("--service-id", default=None, help="Filter audit-query by service_id.")
    parser.add_argument("--actor-role", default=None, help="Filter audit-query by actor_role.")
    parser.add_argument(
        "--transition-type", default=None, help="Filter audit-query by transition_type."
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    in_stream = sys.stdin if stdin is None else stdin
    out_stream = sys.stdout if stdout is None else stdout
    err_stream = sys.stderr if stderr is None else stderr

    previous_handler = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGTERM, _handle_sigterm)
    try:
        args = _build_parser().parse_args(list(argv) if argv is not None else None)
        config = TraceabilityConfig.from_env(env)
        verify_on_load = config.audit_verify_on_load and args.mode != "audit-verify"

        store = (
            FileBackedTraceabilityStore(
                pathlib.Path(args.state_file), verify_on_load=verify_on_load
            )
            if args.state_file
            else AtomicTraceabilityStore()
        )
        service = CapabilityTraceabilityService(
            config=config, store=store, log_stream=err_stream
        )

        if args.mode == "audit-verify":
            result = service.verify_audit_trail()
            out_stream.write(json.dumps(result.to_dict(), indent=2, sort_keys=True) + "\n")
            return 0 if result.valid else 4

        if args.mode == "audit-query":
            entries = service.query_audit_trail(
                card_id=args.card_id,
                request_id=args.request_id,
                capability_id=args.capability_id,
                service_id=args.service_id,
                actor_role=args.actor_role,
                transition_type=args.transition_type,
            )
            report = {
                "count": len(entries),
                "entries": [entry.to_dict() for entry in entries],
            }
            out_stream.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
            return 0

        if args.input == "-":
            raw_text = in_stream.read()
        else:
            raw_text = pathlib.Path(args.input).read_text(encoding="utf-8")
        payload = json.loads(raw_text)

        if args.mode == "validate":
            report = service.report_gaps(payload)
            out_stream.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
            return 0 if report["valid"] else 2

        outcome = service.process_request(payload, idempotent=args.idempotent)
        out_stream.write(json.dumps(outcome.to_dict(), indent=2, sort_keys=True) + "\n")
        return 0
    except AuditTrailVerificationError as exc:
        out_stream.write(json.dumps(exc.to_dict(), indent=2, sort_keys=True) + "\n")
        return 4
    except TraceabilityValidationError as exc:
        out_stream.write(json.dumps(exc.to_dict(), indent=2, sort_keys=True) + "\n")
        return 2
    except (ConfigError, json.JSONDecodeError, OSError) as exc:
        err_stream.write(json.dumps({"event": "bdat_ba.cli.error", "error": str(exc)}) + "\n")
        return 3
    except GracefulShutdown:
        err_stream.write(json.dumps({"event": "bdat_ba.cli.sigterm"}) + "\n")
        return 143
    finally:
        signal.signal(signal.SIGTERM, previous_handler)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
