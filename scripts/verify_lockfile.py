#!/usr/bin/env python3
"""
Multi-Writer — HealthBeacon & SentinelScan: Reproducible Lockfile & License Verifier
==============================================================================
Module:       scripts/verify_lockfile.py
Layer:        Packaging & CI Security — HealthBeacon / SentinelScan
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (argparse, pathlib, re, sys)

Purpose:
    Deterministically audits `requirements.lock` against `requirements.txt`
    across Python 3.9–3.12 to enforce exact `==` pins, valid PEP 508 markers,
    complete non-overlapping dependency coverage, `PySide6`/`PySide6-Addons`
    ABI pin parity, `Requires-Python` floor compliance, and strong-copyleft
    exclusion.

Security & Rootless Invariants:
    - Pure-Python stdlib, read-only, offline, zero dynamic code evaluation;
      fails closed with non-zero exit code on any drift or prohibited binding.

Key Exports:
    - `evaluate_marker`, `parse_requirement_line`, `required_python_floor`,
      `verify_lockfile`, `main`
"""

import argparse
import pathlib
import re
import sys
from typing import Dict, List, Optional, Sequence, Tuple

SUPPORTED_PYTHON_VERSIONS: Tuple[str, ...] = ("3.9", "3.10", "3.11", "3.12")
SUPPORTED_SYS_PLATFORMS: Tuple[str, ...] = ("linux", "win32", "darwin")

_REQ_SPEC_RE = re.compile(r"^([A-Za-z0-9_.\-]+)\s*(==|>=|<=|>|<|~=)\s*([0-9][A-Za-z0-9_.\-]*)$")
_MARKER_TOKEN_RE = re.compile(
    r"""\s*(?:
        (?P<LPAREN>\()
      | (?P<RPAREN>\))
      | (?P<OP>==|!=|<=|>=|<|>)
      | (?P<AND>\band\b)
      | (?P<OR>\bor\b)
      | (?P<VAR>python_version|python_full_version|sys_platform)
      | (?P<STR>"[^"]*"|'[^']*')
    )""",
    re.VERBOSE,
)

_FORBIDDEN_GPL_PACKAGES = frozenset({
    "pyqt6",
    "pyqt6-qt6",
    "pyqt6-sip",
    "pyqt6-webengine",
    "pyqt6-webengine-qt6",
    "pyqt5",
    "pyqt5-qt5",
})

# Real PyPI Requires-Python compatibility rules:
# Mapping normalized package name -> ordered list of (min_pkg_version_inclusive, required_python_tuple).
# Checked from highest min_pkg_version to lowest.
KNOWN_REQUIRES_PYTHON_FLOORS: Dict[str, Tuple[Tuple[Tuple[int, ...], Tuple[int, ...]], ...]] = {
    "pillow": (
        ((13, 0, 0), (3, 11)),
        ((12, 0, 0), (3, 10)),
        ((11, 0, 0), (3, 9)),
    ),
    "markdown": (
        ((3, 11, 0), (3, 11)),
        ((3, 10, 0), (3, 10)),
        ((3, 8, 0), (3, 9)),
    ),
    "pypdf": (
        ((7, 0, 0), (3, 10)),
        ((6, 0, 0), (3, 9)),
    ),
    "plotly": (
        ((6, 0, 0), (3, 10)),
    ),
    "python-docx": (
        ((1, 2, 0), (3, 9)),
    ),
    "cryptography": (
        ((51, 0, 0), (3, 9)),
    ),
    "pyside6": (
        ((6, 8, 0), (3, 9)),
    ),
    "pyside6-addons": (
        ((6, 8, 0), (3, 9)),
    ),
}


def _norm_pkg(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def _parse_ver_tuple(ver: str) -> Tuple[int, ...]:
    nums = re.findall(r"\d+", ver)
    return tuple(int(n) for n in nums) if nums else (0,)


def _cmp_versions(lhs: Tuple[int, ...], op: str, rhs: Tuple[int, ...]) -> bool:
    max_len = max(len(lhs), len(rhs))
    a = lhs + (0,) * (max_len - len(lhs))
    b = rhs + (0,) * (max_len - len(rhs))
    if op == "==":
        return a == b
    if op == "!=":
        return a != b
    if op == "<":
        return a < b
    if op == "<=":
        return a <= b
    if op == ">":
        return a > b
    if op == ">=":
        return a >= b
    raise ValueError(f"Unsupported marker comparison operator: {op!r}")


def _tokenize_marker(marker: str) -> List[Tuple[str, str]]:
    tokens: List[Tuple[str, str]] = []
    pos = 0
    length = len(marker)
    while pos < length:
        if marker[pos].isspace():
            pos += 1
            continue
        m = _MARKER_TOKEN_RE.match(marker, pos)
        if not m:
            raise ValueError(f"Unsupported or invalid PEP 508 marker syntax near {marker[pos:]!r}")
        kind = m.lastgroup
        assert kind is not None
        val = m.group(kind)
        if kind == "STR":
            val = val[1:-1]
        tokens.append((kind, val))
        pos = m.end()
    if not tokens:
        raise ValueError("Empty PEP 508 environment marker after ';'")
    return tokens


def _cmp_strings(lhs: str, op: str, rhs: str) -> bool:
    if op == "==":
        return lhs == rhs
    if op == "!=":
        return lhs != rhs
    if op == "<":
        return lhs < rhs
    if op == "<=":
        return lhs <= rhs
    if op == ">":
        return lhs > rhs
    if op == ">=":
        return lhs >= rhs
    raise ValueError(f"Unsupported marker comparison operator: {op!r}")


def evaluate_marker(marker: Optional[str], python_version: str, sys_platform: str = "linux") -> bool:
    """Safely evaluate a PEP 508 `python_version` / `sys_platform` marker."""
    if marker is None:
        return True
    tokens = _tokenize_marker(marker)
    py_tuple = _parse_ver_tuple(python_version)
    plat_str = str(sys_platform).strip().lower()
    idx = 0

    def _peek() -> Optional[Tuple[str, str]]:
        return tokens[idx] if idx < len(tokens) else None

    def _consume(expected_kind: Optional[str] = None) -> Tuple[str, str]:
        nonlocal idx
        if idx >= len(tokens):
            raise ValueError(f"Unexpected end of PEP 508 marker {marker!r}")
        tok = tokens[idx]
        if expected_kind is not None and tok[0] != expected_kind:
            raise ValueError(
                f"Expected {expected_kind} in PEP 508 marker {marker!r}, got {tok[0]} ({tok[1]!r})"
            )
        idx += 1
        return tok

    def _parse_or() -> bool:
        val = _parse_and()
        while _peek() is not None and _peek()[0] == "OR":
            _consume("OR")
            rhs = _parse_and()
            val = val or rhs
        return val

    def _parse_and() -> bool:
        val = _parse_atom()
        while _peek() is not None and _peek()[0] == "AND":
            _consume("AND")
            rhs = _parse_atom()
            val = val and rhs
        return val

    def _parse_atom() -> bool:
        nxt = _peek()
        if nxt is None:
            raise ValueError(f"Incomplete PEP 508 marker {marker!r}")
        if nxt[0] == "LPAREN":
            _consume("LPAREN")
            val = _parse_or()
            _consume("RPAREN")
            return val
        lhs_kind, lhs_val = _consume()
        op_kind, op_val = _consume("OP")
        del op_kind
        rhs_kind, rhs_val = _consume()
        if lhs_kind == "VAR" and rhs_kind == "STR":
            if lhs_val == "sys_platform":
                return _cmp_strings(plat_str, op_val, rhs_val.lower())
            return _cmp_versions(py_tuple, op_val, _parse_ver_tuple(rhs_val))
        if lhs_kind == "STR" and rhs_kind == "VAR":
            if rhs_val == "sys_platform":
                return _cmp_strings(lhs_val.lower(), op_val, plat_str)
            return _cmp_versions(_parse_ver_tuple(lhs_val), op_val, py_tuple)
        raise ValueError(
            f"PEP 508 marker comparison must compare python_version/sys_platform against a quoted string: {marker!r}"
        )

    result = _parse_or()
    if idx != len(tokens):
        raise ValueError(f"Unexpected trailing token in PEP 508 marker {marker!r}: {tokens[idx]!r}")
    return result


def parse_requirement_line(raw: str, source_name: str, lineno: int) -> Optional[Tuple[str, str, str, Optional[str], int]]:
    """Parse one requirement line into `(pkg, op, ver, marker, lineno)` or `None` if blank/comment."""
    line = raw.split("#", 1)[0].strip()
    if not line:
        return None
    if ";" in line:
        spec_part, marker_part = line.split(";", 1)
        spec_part = spec_part.strip()
        marker: Optional[str] = marker_part.strip()
        if not marker:
            raise ValueError(f"{source_name}:{lineno}: empty environment marker after ';'")
        # Validate marker grammar immediately
        evaluate_marker(marker, SUPPORTED_PYTHON_VERSIONS[0])
    else:
        spec_part = line
        marker = None
    m = _REQ_SPEC_RE.match(spec_part)
    if not m:
        raise ValueError(f"{source_name}:{lineno}: unparseable requirement spec: {line!r}")
    return (m.group(1), m.group(2), m.group(3), marker, lineno)


def _parse_requirements(path: pathlib.Path) -> List[Tuple[str, str, str, Optional[str], int]]:
    entries: List[Tuple[str, str, str, Optional[str], int]] = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        parsed = parse_requirement_line(raw, path.name, lineno)
        if parsed is not None:
            entries.append(parsed)
    return entries


def required_python_floor(pkg_norm: str, pkg_version: str) -> Optional[Tuple[int, ...]]:
    """Return known upstream minimum Python version tuple for `(pkg_norm, pkg_version)` if applicable."""
    rules = KNOWN_REQUIRES_PYTHON_FLOORS.get(pkg_norm)
    if not rules:
        return None
    ver_tuple = _parse_ver_tuple(pkg_version)
    for min_pkg_ver, min_py_ver in rules:
        if _cmp_versions(ver_tuple, ">=", min_pkg_ver):
            return min_py_ver
    return None


def verify_lockfile(
    req_path: pathlib.Path,
    lock_path: pathlib.Path,
    *,
    python_versions: Sequence[str] = SUPPORTED_PYTHON_VERSIONS,
    sys_platforms: Sequence[str] = SUPPORTED_SYS_PLATFORMS,
) -> List[str]:
    """Return a list of violation strings across all supported Python versions & platforms (empty list means PASS)."""
    errors: List[str] = []
    if not req_path.is_file():
        return [f"Missing requirements file: {req_path}"]
    if not lock_path.is_file():
        return [f"Missing lockfile: {lock_path}"]

    try:
        req_entries = _parse_requirements(req_path)
    except ValueError as exc:
        return [str(exc)]
    try:
        lock_entries = _parse_requirements(lock_path)
    except ValueError as exc:
        return [str(exc)]

    # 1. Line-level checks (forbidden GPL packages & exact `==` pins regardless of marker)
    for pkg, op, ver, _marker, lineno in lock_entries:
        norm = _norm_pkg(pkg)
        if norm in _FORBIDDEN_GPL_PACKAGES:
            errors.append(f"{lock_path.name}:{lineno}: forbidden GPL package `{pkg}` found in lockfile")
        if op != "==":
            errors.append(f"{lock_path.name}:{lineno}: lockfile entry `{pkg}{op}{ver}` must use exact `==` pin")

    for pkg, _op, _ver, _marker, lineno in req_entries:
        norm = _norm_pkg(pkg)
        if norm in _FORBIDDEN_GPL_PACKAGES:
            errors.append(f"{req_path.name}:{lineno}: forbidden GPL package `{pkg}` found in requirements.txt")

    # 2. Per-Python-version PEP 508 resolution, coverage, lower-bound, ABI, and Requires-Python checks
    seen_errors = set(errors)

    def _add_error(msg: str) -> None:
        if msg not in seen_errors:
            seen_errors.add(msg)
            errors.append(msg)

    for py_ver in python_versions:
        py_tuple = _parse_ver_tuple(py_ver)
        for plat in sys_platforms:
            active_lock: Dict[str, Tuple[str, str, int]] = {}
            for pkg, op, ver, marker, lineno in lock_entries:
                if not evaluate_marker(marker, py_ver, sys_platform=plat):
                    continue
                norm = _norm_pkg(pkg)
                if norm in active_lock:
                    _add_error(
                        f"{lock_path.name}:{lineno}: duplicate active lockfile pin for `{pkg}` on Python {py_ver} ({plat})"
                    )
                active_lock[norm] = (pkg, ver, lineno)

                # Check known upstream PyPI Requires-Python compatibility
                min_py = required_python_floor(norm, ver)
                if min_py is not None and _cmp_versions(py_tuple, "<", min_py):
                    min_py_str = ".".join(str(x) for x in min_py)
                    _add_error(
                        f"{lock_path.name}:{lineno}: `{pkg}=={ver}` requires Python >={min_py_str} "
                        f"and breaks declared Python {py_ver} (guard with PEP 508 `python_version` marker)"
                    )

            # Coverage & lower-bound satisfaction against requirements.txt for this Python version & platform
            for pkg, op, ver, marker, _lineno in req_entries:
                if not evaluate_marker(marker, py_ver, sys_platform=plat):
                    continue
                norm = _norm_pkg(pkg)
                if norm not in active_lock:
                    _add_error(
                        f"{lock_path.name}: missing exact pin for direct dependency `{pkg}` "
                        f"from {req_path.name} on Python {py_ver} ({plat})"
                    )
                    continue
                _locked_pkg, locked_ver, _lock_lineno = active_lock[norm]
                if op == ">=" and _parse_ver_tuple(locked_ver) < _parse_ver_tuple(ver):
                    _add_error(
                        f"{lock_path.name}: `{pkg}=={locked_ver}` violates {req_path.name} minimum "
                        f"`{pkg}>={ver}` on Python {py_ver} ({plat})"
                    )
                elif op == "==" and locked_ver != ver:
                    _add_error(
                        f"{lock_path.name}: `{pkg}=={locked_ver}` disagrees with {req_path.name} "
                        f"`{pkg}=={ver}` on Python {py_ver} ({plat})"
                    )

            # Ensure PySide6 and PySide6-Addons share identical exact pin (Qt ABI invariant)
            ps6 = active_lock.get("pyside6")
            ps6_addons = active_lock.get("pyside6-addons")
            if ps6 and ps6_addons and ps6[1] != ps6_addons[1]:
                _add_error(
                    f"{lock_path.name}: PySide6=={ps6[1]} and PySide6-Addons=={ps6_addons[1]} "
                    f"must share identical version pin on Python {py_ver} ({plat})"
                )

    return errors


def main(argv: Optional[Sequence[str]] = None) -> int:
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(
        description="Verify Multi-Writer requirements.lock PEP 508 markers & Python 3.9–3.12 compatibility."
    )
    parser.add_argument("--requirements", type=pathlib.Path, default=repo_root / "requirements.txt")
    parser.add_argument("--lockfile", type=pathlib.Path, default=repo_root / "requirements.lock")
    parser.add_argument(
        "--python-versions",
        default=",".join(SUPPORTED_PYTHON_VERSIONS),
        help="Comma-separated supported Python versions to verify (default: 3.9,3.10,3.11,3.12)",
    )
    args = parser.parse_args(argv)

    py_versions = tuple(v.strip() for v in str(args.python_versions).split(",") if v.strip())
    errors = verify_lockfile(args.requirements, args.lockfile, python_versions=py_versions)
    if errors:
        print("Lockfile verification FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(
        f"Lockfile verification PASSED ({args.lockfile.name} aligned with {args.requirements.name} "
        f"across Python {', '.join(py_versions)})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
