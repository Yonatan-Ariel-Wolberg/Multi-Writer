#!/usr/bin/env python3
"""
Multi-Writer — Rootless Bundled Tectonic (MIT) & Typst (Apache-2.0) Stager
======================================================================
Module:       scripts/bundle_tex_engines.py
Layer:        Packaging & Scripts
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (argparse, hashlib, json, os, pathlib, platform, shutil, stat)

Purpose:
    Stages rootless, commercial-safe, zero-install offline PDF compilers into
    Multi-Writer's `tex_bundle/` directory so bare-PC workstations compile native
    LaTeX (via Tectonic, MIT) and Typst (Apache-2.0) PDFs without requiring
    system-wide TeX Live, MiKTeX, or Administrator privileges.

Key Invariants & Design Notes:
    - 100% air-gap & commercial-safe: stages verified local binaries offline
      (`--local-tectonic`, `--local-typst`) with optional SHA-256 verification,
      and writes a deterministic `tex_bundle_manifest.json` recording SHA-256
      hashes and SPDX licenses (`MIT` for Tectonic, `Apache-2.0` for Typst).
    - Never requires admin/sudo privileges; defaults to Multi-Writer's rootless
      user-space bundle directory discovered by `discover_tex_engines()`.
"""

import argparse
import hashlib
import json
import os
import platform
import shutil
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

ENGINE_CATALOG: Dict[str, Dict[str, str]] = {
    "tectonic": {
        "name": "Tectonic",
        "license": "MIT",
        "commercial_safe": "true",
        "homepage": "https://tectonic-typesetting.github.io/",
        "posix_bin": "tectonic",
        "windows_bin": "tectonic.exe",
    },
    "typst": {
        "name": "Typst",
        "license": "Apache-2.0",
        "commercial_safe": "true",
        "homepage": "https://typst.app/",
        "posix_bin": "typst",
        "windows_bin": "typst.exe",
    },
}


def get_default_tex_bundle_dir() -> Path:
    """Return the rootless user-space `tex_bundle/` path checked by `discover_tex_engines()`."""
    if sys.platform == "win32" or os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local_app) / "Multi-Writer" / "tex_bundle"
    return Path.home() / ".local" / "share" / "multi-writer" / "tex_bundle"


def compute_file_sha256(path: Path) -> str:
    """Compute streaming SHA-256 hex digest of a binary file."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stage_engine_binary(
    engine: str,
    source_binary: Path,
    target_dir: Path,
    *,
    expected_sha256: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Stage a single verified engine binary (`tectonic` or `typst`) into `target_dir`."""
    key = str(engine or "").strip().lower()
    if key not in ENGINE_CATALOG:
        raise ValueError(f"Unsupported engine {engine!r}. Allowed: {', '.join(sorted(ENGINE_CATALOG))}")

    meta = ENGINE_CATALOG[key]
    src = Path(source_binary).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Source binary for {key} not found: {src}")

    actual_sha = compute_file_sha256(src)
    if expected_sha256:
        want = expected_sha256.strip().lower()
        if actual_sha.lower() != want:
            raise ValueError(
                f"SHA-256 mismatch for {key} ({src.name}): expected {want}, got {actual_sha}"
            )

    is_win = (sys.platform == "win32" or os.name == "nt") or src.suffix.lower() == ".exe"
    dest_name = meta["windows_bin"] if is_win else meta["posix_bin"]
    dest = Path(target_dir).resolve() / dest_name

    if not dry_run:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(dest))
        if os.name == "posix":
            cur_mode = dest.stat().st_mode
            dest.chmod(cur_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    return {
        "engine": key,
        "name": meta["name"],
        "license": meta["license"],
        "commercial_safe": True,
        "filename": dest_name,
        "path": str(dest),
        "sha256": actual_sha,
        "bytes": src.stat().st_size,
        "staged": not dry_run,
    }


def write_bundle_manifest(target_dir: Path, entries: Sequence[Dict[str, Any]]) -> Path:
    """Write deterministic `tex_bundle_manifest.json` documenting staged engines and hashes."""
    target_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = target_dir / "tex_bundle_manifest.json"
    payload = {
        "schema_version": 1,
        "platform": platform.system().lower(),
        "arch": platform.machine().lower(),
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "engines": list(entries),
    }
    manifest_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest_path


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Stage rootless MIT Tectonic and Apache-2.0 Typst binaries into Multi-Writer's tex_bundle/."
    )
    parser.add_argument(
        "--target-dir",
        type=Path,
        default=get_default_tex_bundle_dir(),
        help="Destination rootless tex_bundle directory (default: user-space Multi-Writer tex_bundle).",
    )
    parser.add_argument(
        "--engines",
        default="tectonic,typst",
        help="Comma-separated engines to inspect or stage: tectonic,typst",
    )
    parser.add_argument("--local-tectonic", type=Path, default=None, help="Path to local Tectonic binary to stage.")
    parser.add_argument("--local-typst", type=Path, default=None, help="Path to local Typst binary to stage.")
    parser.add_argument("--tectonic-sha256", default=None, help="Optional expected SHA-256 hex digest for Tectonic.")
    parser.add_argument("--typst-sha256", default=None, help="Optional expected SHA-256 hex digest for Typst.")
    parser.add_argument("--dry-run", action="store_true", help="Plan staging and verify hashes without writing files.")
    args = parser.parse_args(argv)

    requested = [e.strip().lower() for e in str(args.engines).split(",") if e.strip()]
    local_map: Dict[str, Optional[Path]] = {
        "tectonic": args.local_tectonic,
        "typst": args.local_typst,
    }
    sha_map: Dict[str, Optional[str]] = {
        "tectonic": args.tectonic_sha256,
        "typst": args.typst_sha256,
    }

    staged_entries: List[Dict[str, Any]] = []
    for eng in requested:
        if eng not in ENGINE_CATALOG:
            print(f"[ERROR] Unknown engine: {eng}", file=sys.stderr)
            return 2
        src = local_map.get(eng)
        if src is None:
            which_path = shutil.which(eng)
            if which_path:
                src = Path(which_path)
        if src is None:
            meta = ENGINE_CATALOG[eng]
            print(
                f"[INFO] {meta['name']} ({meta['license']}) not provided locally and not on PATH. "
                f"Download from {meta['homepage']} and re-run with --local-{eng} <binary>."
            )
            continue
        entry = stage_engine_binary(
            eng,
            src,
            args.target_dir,
            expected_sha256=sha_map.get(eng),
            dry_run=bool(args.dry_run),
        )
        staged_entries.append(entry)
        verb = "Would stage" if args.dry_run else "Staged"
        print(f"[OK] {verb} {entry['name']} ({entry['license']}) -> {entry['path']} (sha256={entry['sha256'][:16]}...)")

    if staged_entries and not args.dry_run:
        mpath = write_bundle_manifest(args.target_dir, staged_entries)
        print(f"[OK] Wrote manifest: {mpath}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
