"""
Multi-Writer — Air-Gap Offline TeX Cache Pack Manager
======================================================================
Module:       multiwriter.tex_cache_manager
Layer:        Dual-Engine Compiler / Air-Gap Infrastructure
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (datetime, hashlib, hmac, io, json, logging,
              os, pathlib, shutil, subprocess, tarfile, tempfile)

Purpose:
    Provides ``TexCacheManager`` for inspecting local TeX/Typst toolchains,
    verifying air-gapped CTAN package readiness without network access, and
    exporting/importing cryptographically verified ``.tar.gz`` offline TeX /
    Tectonic / CTAN cache packs across air-gapped workstations.

Key Invariants & Design Notes:
    - 100% offline: performs zero HTTP, DNS, or external network requests.
    - Fail-closed archive security: ``import_cache_bundle`` validates EVERY
      archive member (rejecting path traversal ``..``, absolute paths, drive
      prefixes, symlinks, hardlinks, special device files, and SHA-256
      mismatches against ``MANIFEST.json``) BEFORE writing a single byte to
      ``target_dir``.
    - Atomic bundle creation: ``export_cache_bundle`` writes to a temporary
      sibling file and atomically swaps via ``os.replace``.
    - Zero silent ``except ...: pass`` blocks.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import io
import json
import logging
import os
import posixpath
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

_logger = logging.getLogger("multiwriter.tex_cache_manager")

TEX_ENGINES: Tuple[str, ...] = (
    "pdflatex",
    "xelatex",
    "lualatex",
    "latexmk",
    "biber",
    "bibtex",
    "tectonic",
    "typst",
    "kpsewhich",
)

PRIMARY_PDF_ENGINES: Tuple[str, ...] = (
    "pdflatex",
    "xelatex",
    "lualatex",
    "tectonic",
    "typst",
)

CRITICAL_CTAN_PACKAGES: Tuple[str, ...] = (
    "elsarticle",
    "IEEEtran",
    "llncs",
    "beamer",
    "pgfplots",
    "tikz",
    "biber",
    "listings",
    "booktabs",
    "diagbox",
    "threeparttable",
    "longtable",
    "tabularx",
    "rotating",
    "amsmath",
    "amssymb",
    "hyperref",
    "graphicx",
)

_PACKAGE_PROBE_FILES: Dict[str, Tuple[str, ...]] = {
    "elsarticle": ("elsarticle.cls", "elsarticle.sty"),
    "IEEEtran": ("IEEEtran.cls",),
    "llncs": ("llncs.cls",),
    "beamer": ("beamer.cls",),
    "pgfplots": ("pgfplots.sty",),
    "tikz": ("tikz.sty",),
    "biber": ("biblatex.sty",),
    "listings": ("listings.sty",),
    "booktabs": ("booktabs.sty",),
    "diagbox": ("diagbox.sty",),
    "threeparttable": ("threeparttable.sty",),
    "longtable": ("longtable.sty",),
    "tabularx": ("tabularx.sty",),
    "rotating": ("rotating.sty",),
    "amsmath": ("amsmath.sty",),
    "amssymb": ("amssymb.sty",),
    "hyperref": ("hyperref.sty",),
    "graphicx": ("graphicx.sty",),
}

MANIFEST_FILENAME = "MANIFEST.json"
MANIFEST_SCHEMA_VERSION = "1.0"
MANIFEST_FORMAT = "multiwriter-tex-cache-bundle"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Union[str, os.PathLike]) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _is_safe_archive_relpath(raw_name: str) -> Tuple[bool, str, str]:
    """Validate and normalize a tar archive member path against traversal/absolute-path attacks."""
    if not raw_name or "\x00" in raw_name:
        return False, "", "Empty or NUL-containing archive path"
    if "\\" in raw_name:
        return False, "", f"Backslash path separator rejected: {raw_name!r}"
    if raw_name.startswith("/") or raw_name.startswith("~"):
        return False, "", f"Absolute or tilde archive path rejected: {raw_name!r}"

    # Reject Windows drive letters like C:foo
    if len(raw_name) >= 2 and raw_name[1] == ":" and raw_name[0].isalpha():
        return False, "", f"Drive-prefixed archive path rejected: {raw_name!r}"

    stripped = raw_name.lstrip("./") if raw_name.startswith("./") else raw_name
    parts = PurePosixPath(stripped).parts
    if not parts:
        return False, "", f"Degenerate archive path rejected: {raw_name!r}"
    for part in parts:
        if part in ("..", "/", ""):
            return False, "", f"Path traversal component rejected: {raw_name!r}"

    norm = posixpath.normpath(stripped)
    if norm in (".", "..") or norm.startswith("../") or norm.startswith("/"):
        return False, "", f"Normalized path escapes bundle root: {raw_name!r}"
    return True, norm, ""


def _sanitize_slug(name: str, fallback: str) -> str:
    cleaned = "".join(ch if (ch.isalnum() or ch in ("-", "_", ".")) else "_" for ch in name).strip("._")
    return cleaned or fallback


class TexCacheManager:
    """
    Offline TeX/Typst toolchain inspector, air-gap CTAN readiness verifier,
    and SHA-256-verified `.tar.gz` TeX cache bundle exporter/importer.
    """

    ENGINES: Tuple[str, ...] = TEX_ENGINES
    CRITICAL_PACKAGES: Tuple[str, ...] = CRITICAL_CTAN_PACKAGES

    def __init__(
        self,
        cache_dirs: Optional[Sequence[Union[str, os.PathLike]]] = None,
        kpsewhich_timeout_s: float = 10.0,
    ) -> None:
        self.cache_dirs: List[str] = [
            os.path.abspath(os.fspath(d))
            for d in (cache_dirs or ())
            if d and str(d).strip()
        ]
        self.kpsewhich_timeout_s: float = max(1.0, float(kpsewhich_timeout_s))

    @staticmethod
    def _candidate_filenames_for_package(pkg: str) -> Tuple[str, ...]:
        key = str(pkg or "").strip()
        if not key:
            return ()
        if key in _PACKAGE_PROBE_FILES:
            return _PACKAGE_PROBE_FILES[key]
        if key.endswith((".sty", ".cls", ".bst", ".def")):
            return (key,)
        return (f"{key}.sty", f"{key}.cls")

    def _scan_local_cache_files(self, needed_filenames: Sequence[str]) -> Dict[str, str]:
        """Locate `.sty`/`.cls` files inside explicitly configured local cache directories."""
        found: Dict[str, str] = {}
        wanted = set(needed_filenames)
        if not wanted or not self.cache_dirs:
            return found
        for root_dir in self.cache_dirs:
            if not os.path.isdir(root_dir):
                continue
            for dirpath, _dirnames, filenames in os.walk(root_dir, followlinks=False):
                for fname in filenames:
                    if fname in wanted and fname not in found:
                        found[fname] = os.path.join(dirpath, fname)
                if len(found) == len(wanted):
                    return found
        return found

    def _probe_kpsewhich_batch(
        self,
        kpsewhich_path: Optional[str],
        filenames: Sequence[str],
    ) -> Dict[str, str]:
        """Batch-resolve TeX filenames using local ``kpsewhich`` with zero network activity."""
        resolved: Dict[str, str] = {}
        unique_files = list(dict.fromkeys(f for f in filenames if f))
        if not kpsewhich_path or not unique_files:
            return resolved

        env = os.environ.copy()
        if self.cache_dirs:
            extra_texinputs = os.pathsep.join(f"{d}//" for d in self.cache_dirs)
            existing = env.get("TEXINPUTS", "")
            env["TEXINPUTS"] = f"{extra_texinputs}{os.pathsep}{existing}" if existing else f"{extra_texinputs}{os.pathsep}"

        try:
            proc = subprocess.run(
                [kpsewhich_path, *unique_files],
                capture_output=True,
                text=True,
                timeout=self.kpsewhich_timeout_s,
                check=False,
                env=env,
            )
            for raw_line in (proc.stdout or "").splitlines():
                line = raw_line.strip()
                if not line:
                    continue
                base = os.path.basename(line)
                if base not in resolved:
                    resolved[base] = line
        except (OSError, subprocess.SubprocessError) as exc:
            _logger.debug("kpsewhich batch probe failed: %s", exc)
        return resolved

    def inspect_environment(
        self,
        packages: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """
        Inspect locally installed TeX/Typst binaries and critical CTAN packages.
        Strictly offline: never invokes package managers or network lookups.
        """
        engines_info: Dict[str, Dict[str, Any]] = {}
        available_engines: List[str] = []
        for eng in self.ENGINES:
            bin_path = shutil.which(eng)
            is_avail = bool(bin_path)
            engines_info[eng] = {
                "available": is_avail,
                "path": bin_path,
            }
            if is_avail:
                available_engines.append(eng)

        target_packages = list(dict.fromkeys(packages if packages is not None else self.CRITICAL_PACKAGES))
        all_candidates: List[str] = []
        for pkg in target_packages:
            all_candidates.extend(self._candidate_filenames_for_package(pkg))

        kpse_path = engines_info["kpsewhich"]["path"]
        kpse_hits = self._probe_kpsewhich_batch(kpse_path, all_candidates)
        local_hits = self._scan_local_cache_files(all_candidates)

        packages_info: Dict[str, Dict[str, Any]] = {}
        for pkg in target_packages:
            resolved_path: Optional[str] = None
            source = "missing"
            if pkg == "biber" and engines_info["biber"]["available"]:
                resolved_path = engines_info["biber"]["path"]
                source = "binary"
            else:
                for cand in self._candidate_filenames_for_package(pkg):
                    if cand in local_hits:
                        resolved_path = local_hits[cand]
                        source = "local_cache"
                        break
                    if cand in kpse_hits:
                        resolved_path = kpse_hits[cand]
                        source = "kpsewhich"
                        break
            packages_info[pkg] = {
                "available": resolved_path is not None,
                "path": resolved_path,
                "source": source,
            }

        return {
            "airgap_safe": True,
            "engines": engines_info,
            "available_engines": available_engines,
            "packages": packages_info,
            "cache_dirs": list(self.cache_dirs),
        }

    def verify_airgap_readiness(
        self,
        required_packages: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """
        Verify whether the local machine is ready for 100% offline TeX compilation.
        Returns ``{ready, engines, present_packages, missing_packages, recommendations}``
        with zero network calls.
        """
        req_pkgs = list(dict.fromkeys(required_packages if required_packages is not None else self.CRITICAL_PACKAGES))
        env = self.inspect_environment(packages=req_pkgs)
        engines = env["engines"]
        pkg_map = env["packages"]

        present_packages = [p for p in req_pkgs if pkg_map.get(p, {}).get("available")]
        missing_packages = [p for p in req_pkgs if not pkg_map.get(p, {}).get("available")]
        has_pdf_engine = any(engines.get(e, {}).get("available") for e in PRIMARY_PDF_ENGINES)

        recommendations: List[str] = []
        if not has_pdf_engine:
            recommendations.append(
                "No local TeX/PDF engine detected (pdflatex, xelatex, lualatex, tectonic, typst). "
                "Install TeX Live / TinyTeX or import an air-gapped cache bundle via "
                "'multiwriter tex-cache import --bundle <pack.tar.gz> --target <dir>'."
            )
        if not engines.get("kpsewhich", {}).get("available") and not self.cache_dirs:
            recommendations.append(
                "kpsewhich is unavailable; package verification relied solely on configured local cache directories."
            )
        if not engines.get("biber", {}).get("available") and not engines.get("bibtex", {}).get("available"):
            recommendations.append(
                "Neither biber nor bibtex was found locally; bibliography compilation will require installing biber/bibtex."
            )
        if missing_packages:
            sample = ", ".join(missing_packages[:8])
            suffix = f" (+{len(missing_packages) - 8} more)" if len(missing_packages) > 8 else ""
            recommendations.append(
                f"Missing {len(missing_packages)} required CTAN package(s): {sample}{suffix}. "
                "Export a TeX cache pack from a provisioned workstation using "
                "'multiwriter tex-cache export --source <texmf_dir> --out tex_cache.tar.gz' "
                "and import it on this air-gapped machine."
            )
        if not recommendations:
            recommendations.append("All required TeX engines and CTAN packages are present locally for air-gap compilation.")

        return {
            "ready": bool(has_pdf_engine and not missing_packages),
            "engines": engines,
            "present_packages": present_packages,
            "missing_packages": missing_packages,
            "recommendations": recommendations,
        }

    def export_cache_bundle(
        self,
        source_dirs: Union[str, os.PathLike, Sequence[Union[str, os.PathLike]]],
        out_tar_gz: Union[str, os.PathLike],
    ) -> Dict[str, Any]:
        """
        Package one or more local TeX/Tectonic/CTAN cache directories into a portable
        `.tar.gz` archive containing an embedded `MANIFEST.json` with SHA-256 digests
        of every archived file. Blocks path traversal (`..`) and symlinks escaping root.
        """
        if isinstance(source_dirs, (str, os.PathLike)):
            raw_sources = [source_dirs]
        else:
            raw_sources = list(source_dirs or ())

        if not raw_sources:
            raise ValueError("At least one source directory is required to export a TeX cache bundle.")

        resolved_sources: List[Tuple[str, str]] = []
        used_slugs: set = set()
        for idx, raw_src in enumerate(raw_sources):
            src_str = os.fspath(raw_src)
            if not os.path.isdir(src_str):
                raise FileNotFoundError(f"TeX cache source directory does not exist: {src_str}")
            real_root = os.path.realpath(src_str)
            base_slug = _sanitize_slug(os.path.basename(real_root), f"cache_{idx}")
            slug = base_slug
            suffix = 1
            while slug in used_slugs or slug == MANIFEST_FILENAME:
                slug = f"{base_slug}_{suffix}"
                suffix += 1
            used_slugs.add(slug)
            resolved_sources.append((slug, real_root))

        out_abs = os.path.abspath(os.fspath(out_tar_gz))
        out_parent = os.path.dirname(out_abs) or "."
        os.makedirs(out_parent, exist_ok=True)

        manifest_files: Dict[str, Dict[str, Any]] = {}
        staged_entries: List[Tuple[str, str, int, str]] = []
        skipped_symlinks = 0
        total_bytes = 0

        for slug, real_root in resolved_sources:
            for dirpath, dirnames, filenames in os.walk(real_root, followlinks=False):
                # Do not traverse symlinked subdirectories
                safe_dirs: List[str] = []
                for dname in sorted(dirnames):
                    full_d = os.path.join(dirpath, dname)
                    if os.path.islink(full_d):
                        skipped_symlinks += 1
                        _logger.warning("Skipping symlinked directory during TeX cache export: %s", full_d)
                        continue
                    safe_dirs.append(dname)
                dirnames[:] = safe_dirs

                for fname in sorted(filenames):
                    full_f = os.path.join(dirpath, fname)
                    if os.path.islink(full_f):
                        skipped_symlinks += 1
                        _logger.warning("Skipping symlinked file during TeX cache export: %s", full_f)
                        continue
                    if not os.path.isfile(full_f):
                        continue
                    real_f = os.path.realpath(full_f)
                    if os.path.commonpath([real_root, real_f]) != real_root:
                        raise ValueError(f"Blocked file escaping source cache root: {full_f}")

                    rel_fs = os.path.relpath(real_f, real_root)
                    rel_posix = Path(rel_fs).as_posix()
                    arcname = f"{slug}/{rel_posix}"
                    ok_arc, norm_arc, err_msg = _is_safe_archive_relpath(arcname)
                    if not ok_arc:
                        raise ValueError(f"Blocked unsafe archive path {arcname!r}: {err_msg}")

                    digest = _sha256_file(real_f)
                    size = os.path.getsize(real_f)
                    manifest_files[norm_arc] = {"sha256": digest, "size": size}
                    staged_entries.append((real_f, norm_arc, size, digest))
                    total_bytes += size

        manifest = {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            "format": MANIFEST_FORMAT,
            "created_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "file_count": len(staged_entries),
            "total_bytes": total_bytes,
            "files": manifest_files,
        }
        manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")

        tmp_fd, tmp_path = tempfile.mkstemp(prefix=".mw_texcache_", suffix=".tar.gz", dir=out_parent)
        os.close(tmp_fd)
        try:
            with tarfile.open(tmp_path, mode="w:gz") as tf:
                m_info = tarfile.TarInfo(name=MANIFEST_FILENAME)
                m_info.size = len(manifest_bytes)
                m_info.mode = 0o644
                tf.addfile(m_info, io.BytesIO(manifest_bytes))

                for real_f, norm_arc, size, _digest in staged_entries:
                    f_info = tarfile.TarInfo(name=norm_arc)
                    f_info.size = size
                    f_info.mode = 0o644
                    with open(real_f, "rb") as src_fh:
                        tf.addfile(f_info, src_fh)

            os.replace(tmp_path, out_abs)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError as cleanup_exc:
                    _logger.debug("Temporary bundle cleanup failed for %s: %s", tmp_path, cleanup_exc)
            raise

        bundle_sha256 = _sha256_file(out_abs)
        return {
            "ok": True,
            "bundle_path": out_abs,
            "file_count": len(staged_entries),
            "total_bytes": total_bytes,
            "bundle_sha256": bundle_sha256,
            "skipped_symlinks": skipped_symlinks,
            "manifest": manifest,
        }

    def import_cache_bundle(
        self,
        bundle_tar_gz: Union[str, os.PathLike],
        target_dir: Union[str, os.PathLike],
        verify_sha256: bool = True,
    ) -> Dict[str, Any]:
        """
        Strictly validate EVERY archive member (rejecting path traversal, absolute
        paths, symlinks, hardlinks, special files, and SHA-256 mismatches) before
        extracting verified files cleanly into ``target_dir``.
        """
        bundle_path = os.path.abspath(os.fspath(bundle_tar_gz))
        if not os.path.isfile(bundle_path):
            raise FileNotFoundError(f"TeX cache bundle not found: {bundle_path}")

        target_abs = os.path.abspath(os.fspath(target_dir))
        real_target = os.path.realpath(target_abs)

        # Pass 1: Strict validation of every archive entry & SHA-256 verification BEFORE touching disk
        validated_files: List[Tuple[str, bytes]] = []
        manifest_data: Optional[Dict[str, Any]] = None
        seen_names: set = set()

        with tarfile.open(bundle_path, mode="r:gz") as tf:
            members = tf.getmembers()
            for member in members:
                if member.issym() or member.islnk():
                    raise ValueError(f"Security violation: symlink/hardlink rejected in TeX bundle: {member.name!r}")
                if not (member.isfile() or member.isdir()):
                    raise ValueError(f"Security violation: non-regular archive member rejected: {member.name!r}")

                ok_path, norm_name, err_msg = _is_safe_archive_relpath(member.name)
                if not ok_path:
                    raise ValueError(f"Security violation: {err_msg}")

                dest_candidate = os.path.realpath(os.path.join(real_target, *norm_name.split("/")))
                if os.path.commonpath([real_target, dest_candidate]) != real_target:
                    raise ValueError(f"Security violation: archive member escapes target_dir: {member.name!r}")

                if member.isdir():
                    continue

                if norm_name in seen_names:
                    raise ValueError(f"Security violation: duplicate archive member {norm_name!r}")
                seen_names.add(norm_name)

                extracted_stream = tf.extractfile(member)
                if extracted_stream is None:
                    raise ValueError(f"Unable to read archive member stream: {member.name!r}")
                payload = extracted_stream.read()

                if norm_name == MANIFEST_FILENAME:
                    try:
                        parsed = json.loads(payload.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise ValueError(f"Invalid MANIFEST.json in TeX cache bundle: {exc}") from exc
                    if not isinstance(parsed, dict) or not isinstance(parsed.get("files"), dict):
                        raise ValueError("Malformed MANIFEST.json: missing 'files' digest mapping.")
                    manifest_data = parsed
                else:
                    validated_files.append((norm_name, payload))

        if verify_sha256:
            if manifest_data is None:
                raise ValueError("Security violation: MANIFEST.json is missing from TeX cache bundle.")
            expected_map = manifest_data.get("files", {})
            actual_names = {name for name, _ in validated_files}
            expected_names = set(expected_map.keys())

            missing_from_archive = sorted(expected_names - actual_names)
            unexpected_in_archive = sorted(actual_names - expected_names)
            if missing_from_archive:
                raise ValueError(
                    f"Integrity violation: bundle is missing manifest file(s): {', '.join(missing_from_archive[:5])}"
                )
            if unexpected_in_archive:
                raise ValueError(
                    f"Integrity violation: bundle contains unlisted file(s): {', '.join(unexpected_in_archive[:5])}"
                )

            for norm_name, payload in validated_files:
                entry = expected_map.get(norm_name)
                if not isinstance(entry, dict) or not isinstance(entry.get("sha256"), str):
                    raise ValueError(f"Integrity violation: malformed manifest entry for {norm_name!r}")
                expected_hex = entry["sha256"].strip().lower()
                actual_hex = _sha256_bytes(payload)
                if not hmac.compare_digest(actual_hex, expected_hex):
                    raise ValueError(
                        f"SHA-256 mismatch for {norm_name!r}: expected {expected_hex}, got {actual_hex}"
                    )

        # Pass 2: Extract cleanly into target_dir (only reached after 100% validation passed!)
        os.makedirs(real_target, exist_ok=True)
        extracted_paths: List[str] = []
        total_bytes = 0
        for norm_name, payload in validated_files:
            dest_path = os.path.join(real_target, *norm_name.split("/"))
            dest_real = os.path.realpath(dest_path)
            if os.path.commonpath([real_target, dest_real]) != real_target:
                raise ValueError(f"Security violation: destination path escapes target_dir: {norm_name!r}")
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            with open(dest_path, "wb") as out_fh:
                out_fh.write(payload)
            extracted_paths.append(dest_path)
            total_bytes += len(payload)

        return {
            "ok": True,
            "target_dir": real_target,
            "extracted_count": len(extracted_paths),
            "extracted_files": extracted_paths,
            "verified_sha256": bool(verify_sha256),
            "total_bytes": total_bytes,
            "manifest": manifest_data,
        }


__all__ = [
    "TexCacheManager",
    "TEX_ENGINES",
    "PRIMARY_PDF_ENGINES",
    "CRITICAL_CTAN_PACKAGES",
    "MANIFEST_FILENAME",
]
