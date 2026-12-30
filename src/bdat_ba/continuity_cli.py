"""Twelve-Factor CLI entrypoint for BDAT-BA service continuity catalog and audit trail."""
from __future__ import annotations

import argparse
import json
import pathlib
import signal
import sys
from typing import Mapping, Sequence, TextIO

from bdat_ba.config import ConfigError, TraceabilityConfig
from bdat_ba.continuity_models import ContinuityCatalogError
from bdat_ba.continuity_service import ServiceContinuityCatalogService
from bdat_ba.continuity_store import AtomicContinuityStore, FileBackedContinuityStore


class GracefulShutdown(SystemExit):
    """Raised when the CLI receives SIGTERM for disposable shutdown (Factor IX)."""


def _handle_sigterm(_signum: int, _frame: object) -> None:
    raise GracefulShutdown(143)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bdat-ba-continuity",
        description="Manage banking service continuity requirements catalog and verify its audit trail.",
    )
    parser.add_argument(
        "--mode",
        choices=("process", "validate", "verify-audit", "export-audit"),
        default="process",
        help="Run atomic commit, read-only validation, audit chain verification, or audit export.",
    )
    parser.add_argument(
        "--input",
        default="-",
        help="Path to JSON continuity payload, or '-' to read from stdin.",
    )
    parser.add_argument(
        "--state-file",
        default=None,
        help="Optional path to atomic JSON state file for one-off admin runs.",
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
        store = (
            FileBackedContinuityStore(pathlib.Path(args.state_file))
            if args.state_file
            else AtomicContinuityStore()
        )
        service = ServiceContinuityCatalogService(
            config=config, store=store, log_stream=err_stream
        )

        if args.mode == "verify-audit":
            verification = service.verify_audit_trail()
            out_stream.write(json.dumps(verification.to_dict(), indent=2, sort_keys=True) + "\n")
            return 0 if verification.valid else 2

        if args.mode == "export-audit":
            bundle = service.export_audit_trail()
            out_stream.write(json.dumps(bundle, indent=2, sort_keys=True) + "\n")
            return 0 if bundle["verification"]["valid"] else 2

        if args.input == "-":
            raw_text = in_stream.read()
        else:
            raw_text = pathlib.Path(args.input).read_text(encoding="utf-8")
        payload = json.loads(raw_text)

        if args.mode == "validate":
            report = service.validate_report(payload)
            out_stream.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
            return 0 if report["valid"] else 2

        outcome = service.process_request(payload)
        out_stream.write(json.dumps(outcome.to_dict(), indent=2, sort_keys=True) + "\n")
        return 0
    except ContinuityCatalogError as exc:
        out_stream.write(json.dumps(exc.to_dict(), indent=2, sort_keys=True) + "\n")
        return 2
    except (ConfigError, json.JSONDecodeError, OSError) as exc:
        err_stream.write(json.dumps({"event": "bdat_ba.continuity_cli.error", "error": str(exc)}) + "\n")
        return 3
    except GracefulShutdown:
        err_stream.write(json.dumps({"event": "bdat_ba.continuity_cli.sigterm"}) + "\n")
        return 143
    finally:
        signal.signal(signal.SIGTERM, previous_handler)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
