#!/usr/bin/env python3
"""Zero-dependency Python 3.12 line coverage gate (>=85% bundle and per-module)."""
from __future__ import annotations

import ast
import os
import pathlib
import sys
import trace
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
MIN_COVERAGE_PCT = float(os.environ.get("BDAT_BA_MIN_COVERAGE_PCT", "85.0"))


def _executable_lines(file_path: pathlib.Path) -> set[int]:
    source = file_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(file_path))
    lines = source.splitlines()
    executable: set[int] = set()

    docstring_nodes: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                docstring_nodes.add(id(node.body[0]))

    def visit_block(stmts: list[ast.stmt], inside_protocol: bool = False) -> None:
        for stmt in stmts:
            if id(stmt) in docstring_nodes:
                continue
            line_text = lines[stmt.lineno - 1] if 0 < stmt.lineno <= len(lines) else ""
            if "pragma: no cover" in line_text:
                continue
            if isinstance(stmt, ast.ClassDef):
                is_proto = any(
                    (isinstance(b, ast.Name) and b.id == "Protocol")
                    or (isinstance(b, ast.Attribute) and b.attr == "Protocol")
                    for b in stmt.bases
                )
                executable.add(stmt.lineno)
                visit_block(stmt.body, inside_protocol=inside_protocol or is_proto)
                continue
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                executable.add(stmt.lineno)
                if not inside_protocol:
                    visit_block(stmt.body, inside_protocol=False)
                continue
            if inside_protocol:
                continue
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis:
                continue
            executable.add(stmt.lineno)
            for attr in ("body", "orelse", "finalbody"):
                child = getattr(stmt, attr, None)
                if isinstance(child, list):
                    visit_block(child, inside_protocol=False)
            if isinstance(stmt, ast.Try):
                for handler in stmt.handlers:
                    executable.add(handler.lineno)
                    visit_block(handler.body, inside_protocol=False)

    visit_block(tree.body)
    return executable


def main() -> int:
    for entry in (str(ROOT), str(SRC)):
        if entry not in sys.path:
            sys.path.insert(0, entry)

    tracer = trace.Trace(count=True, trace=False)

    def _run_suite() -> unittest.TestResult:
        loader = unittest.TestLoader()
        suite = loader.discover(str(ROOT / "tests"))
        runner = unittest.TextTestRunner(verbosity=2)
        return runner.run(suite)

    result = tracer.runfunc(_run_suite)
    if not result.wasSuccessful():
        return 1

    counts = tracer.results().counts
    hit_by_file: dict[pathlib.Path, set[int]] = {}
    for (filename, lineno), hits in counts.items():
        if hits > 0:
            resolved = pathlib.Path(filename).resolve()
            hit_by_file.setdefault(resolved, set()).add(lineno)

    modules = sorted((SRC / "bdat_ba").glob("*.py"))
    if not modules:
        print("No modules found under src/bdat_ba", file=sys.stderr)
        return 1

    total_exec = 0
    total_hit = 0
    failed_modules: list[str] = []

    print("\n=== Python Line Coverage Report (gate >= %.1f%%) ===" % MIN_COVERAGE_PCT)
    for mod in modules:
        resolved = mod.resolve()
        exec_lines = _executable_lines(resolved)
        hit_lines = exec_lines & hit_by_file.get(resolved, set())
        pct = 100.0 if not exec_lines else (len(hit_lines) / len(exec_lines)) * 100.0
        total_exec += len(exec_lines)
        total_hit += len(hit_lines)
        rel = mod.relative_to(ROOT).as_posix()
        status = "PASS" if pct >= MIN_COVERAGE_PCT else "FAIL"
        print(f"  {rel:<35} {len(hit_lines):>4}/{len(exec_lines):<4} ({pct:5.1f}%) [{status}]")
        if pct < MIN_COVERAGE_PCT:
            missed = sorted(exec_lines - hit_lines)
            print(f"    missed lines: {missed}")
            failed_modules.append(rel)

    bundle_pct = 100.0 if total_exec == 0 else (total_hit / total_exec) * 100.0
    bundle_status = "PASS" if bundle_pct >= MIN_COVERAGE_PCT else "FAIL"
    print(f"  {'BUNDLE TOTAL':<35} {total_hit:>4}/{total_exec:<4} ({bundle_pct:5.1f}%) [{bundle_status}]")

    if failed_modules or bundle_pct < MIN_COVERAGE_PCT:
        print(
            f"Coverage gate FAILED (min {MIN_COVERAGE_PCT:.1f}%): failed modules={failed_modules}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
