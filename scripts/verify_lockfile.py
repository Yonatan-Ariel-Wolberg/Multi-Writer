#!/usr/bin/env python3
"""
Multi-Writer — Reproducible Lockfile & Commercial License Verifier
======================================================================
Module:       scripts/verify_lockfile.py
Layer:        Packaging & CI Security
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (argparse, pathlib, re, sys)

Purpose:
    Deterministically audits `requirements.lock` against `requirements.txt` to
    guarantee reproducible exact-pinned builds, zero duplicate specs, matched
    `PySide6` / `PySide6-Addons` ABI pins, lower-bound satisfaction, and strict
    exclusion of GPLv3 `PyQt6` packages.
"""

import argparse
import pathlib
import re
import sys
from typing import Dict, List, Optional, Sequence, Tuple

_REQ_LINE_RE = re.compile(r"^([A-Za-z0-9_.\-]+)\s*(==|>=|<=|>|<|~=)\s*([0-9][A-Za-z0-9_.\-]*)$")
_FORBIDDEN_GPL_PACKAGES = frozenset({
    "pyqt6",
    "pyqt6-qt6",
    "pyqt6-sip",
    "pyqt6-webengine",
    "pyqt6-webengine-qt6",
    "pyqt5",
    "pyqt5-qt5",
})


def _norm_pkg(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def _parse_ver_tuple(ver: str) -> Tuple[int, ...]:
    nums = re.findall(r"\d+", ver)
    return tuple(int(n) for n in nums) if nums else (0,)


def _parse_requirements(path: pathlib.Path) -> List[Tuple[str, str, str, int]]:
    entries: List[Tuple[str, str, str, int]] = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        m = _REQ_LINE_RE.match(line)
        if not m:
            raise ValueError(f"{path.name}:{lineno}: unparseable requirement spec: {line!r}")
        entries.append((m.group(1), m.group(2), m.group(3), lineno))
    return entries


def verify_lockfile(req_path: pathlib.Path, lock_path: pathlib.Path) -> List[str]:
    """Return a list of violation strings (empty list means PASS)."""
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

    lock_map: Dict[str, str] = {}
    for pkg, op, ver, lineno in lock_entries:
        norm = _norm_pkg(pkg)
        if norm in _FORBIDDEN_GPL_PACKAGES:
            errors.append(f"{lock_path.name}:{lineno}: forbidden GPL package `{pkg}` found in lockfile")
        if op != "==":
            errors.append(f"{lock_path.name}:{lineno}: lockfile entry `{pkg}{op}{ver}` must use exact `==` pin")
        if norm in lock_map:
            errors.append(f"{lock_path.name}:{lineno}: duplicate lockfile pin for `{pkg}`")
        lock_map[norm] = ver

    req_map: Dict[str, Tuple[str, str]] = {}
    for pkg, op, ver, lineno in req_entries:
        norm = _norm_pkg(pkg)
        if norm in _FORBIDDEN_GPL_PACKAGES:
            errors.append(f"{req_path.name}:{lineno}: forbidden GPL package `{pkg}` found in requirements.txt")
        req_map[norm] = (op, ver)
        if norm not in lock_map:
            errors.append(f"{lock_path.name}: missing exact pin for direct dependency `{pkg}` from {req_path.name}")
            continue
        locked_ver = lock_map[norm]
        if op == ">=" and _parse_ver_tuple(locked_ver) < _parse_ver_tuple(ver):
            errors.append(
                f"{lock_path.name}: `{pkg}=={locked_ver}` violates {req_path.name} minimum `{pkg}>={ver}`"
            )
        elif op == "==" and locked_ver != ver:
            errors.append(
                f"{lock_path.name}: `{pkg}=={locked_ver}` disagrees with {req_path.name} `{pkg}=={ver}`"
            )

    # Ensure PySide6 and PySide6-Addons share identical exact pin (Qt ABI invariant)
    ps6 = lock_map.get("pyside6")
    ps6_addons = lock_map.get("pyside6-addons")
    if ps6 and ps6_addons and ps6 != ps6_addons:
        errors.append(
            f"{lock_path.name}: PySide6=={ps6} and PySide6-Addons=={ps6_addons} must share identical version pin"
        )

    return errors


def main(argv: Optional[Sequence[str]] = None) -> int:
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Verify Multi-Writer requirements.lock integrity.")
    parser.add_argument("--requirements", type=pathlib.Path, default=repo_root / "requirements.txt")
    parser.add_argument("--lockfile", type=pathlib.Path, default=repo_root / "requirements.lock")
    args = parser.parse_args(argv)

    errors = verify_lockfile(args.requirements, args.lockfile)
    if errors:
        print("Lockfile verification FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(f"Lockfile verification PASSED ({args.lockfile.name} aligned with {args.requirements.name}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
