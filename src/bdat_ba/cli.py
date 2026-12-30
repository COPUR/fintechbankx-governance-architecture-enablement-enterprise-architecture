"""Twelve-Factor CLI entrypoint for BDAT-BA capability-to-service traceability."""
from __future__ import annotations

import argparse
import json
import pathlib
import signal
import sys
from typing import Mapping, Sequence, TextIO

from bdat_ba.config import ConfigError, TraceabilityConfig
from bdat_ba.models import TraceabilityValidationError
from bdat_ba.ownership_models import DataOwnershipValidationError
from bdat_ba.ownership_service import BusinessDataOwnershipService
from bdat_ba.ownership_store import AtomicDataOwnershipStore, FileBackedDataOwnershipStore
from bdat_ba.service import CapabilityTraceabilityService
from bdat_ba.store import AtomicTraceabilityStore, FileBackedTraceabilityStore


class GracefulShutdown(SystemExit):
    """Raised when the CLI receives SIGTERM for disposable shutdown (Factor IX)."""


def _handle_sigterm(_signum: int, _frame: object) -> None:
    raise GracefulShutdown(143)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bdat-ba-traceability",
        description="Validate and record BDAT-BA capability traceability and data ownership alignment.",
    )
    parser.add_argument(
        "--domain",
        choices=("traceability", "ownership"),
        default="traceability",
        help="Validation domain: 'traceability' (capability-to-service) or 'ownership' (entity data ownership).",
    )
    parser.add_argument(
        "--mode",
        choices=("process", "validate"),
        default="process",
        help="Run atomic commit ('process') or read-only check ('validate').",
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
        if args.input == "-":
            raw_text = in_stream.read()
        else:
            raw_text = pathlib.Path(args.input).read_text(encoding="utf-8")
        payload = json.loads(raw_text)

        if args.domain == "ownership":
            ownership_store = (
                FileBackedDataOwnershipStore(pathlib.Path(args.state_file))
                if args.state_file
                else AtomicDataOwnershipStore()
            )
            ownership_service = BusinessDataOwnershipService(
                config=config, store=ownership_store, log_stream=err_stream
            )
            if args.mode == "validate":
                report = ownership_service.report_ownership_issues(payload)
                out_stream.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
                return 0 if report["valid"] else 2

            ownership_outcome = ownership_service.process_request(payload)
            out_stream.write(json.dumps(ownership_outcome.to_dict(), indent=2, sort_keys=True) + "\n")
            return 0

        store = (
            FileBackedTraceabilityStore(pathlib.Path(args.state_file))
            if args.state_file
            else AtomicTraceabilityStore()
        )
        service = CapabilityTraceabilityService(
            config=config, store=store, log_stream=err_stream
        )

        if args.mode == "validate":
            report = service.report_gaps(payload)
            out_stream.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
            return 0 if report["valid"] else 2

        outcome = service.process_request(payload)
        out_stream.write(json.dumps(outcome.to_dict(), indent=2, sort_keys=True) + "\n")
        return 0
    except (TraceabilityValidationError, DataOwnershipValidationError) as exc:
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
