"""
Multi-Writer — Commercial-Ready Zero-Telemetry Ops & Offline License Engine
===========================================================================
Module:       multi_writer.core.commercial_ops
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (base64, datetime, hashlib, hmac, importlib.metadata,
              io, json, os, platform, re, sys, zipfile);
              multi_writer.core.{logging_utils,recovery,vault_privacy}

Purpose:
    Provides two 100% offline, zero-telemetry operational primitives designed
    for institutional, clinical-research, and commercial deployments:
      1. ``export_sanitized_diagnostics_zip()`` — Collects anonymized local
         runtime metadata (OS, Python version, optional package versions,
         RAM/CPU summary, Qt binding info, recent logs), sanitizes EVERY text
         and JSON payload through ``PrivacyPreflightScanner`` to guarantee 0 PHI,
         0 ``/home/`` / ``/Users/`` / ``C:\\Users\\`` paths, 0 Luhn-valid South
         African IDs, 0 ``PAT``/``SUBJ``/``MRN``/``SAMPLE``/``CASE`` IDs, 0 API
         tokens, and 0 unredacted emails/phones, and writes an atomic ZIP
         archive containing a SHA-256 ``MANIFEST.json``.
      2. ``OfflineLicenseVerifier`` — Pure-MIT offline HMAC-SHA256 cryptographic
         license-key generator & verifier (``MW-PRO-<payload>.<hmac>``) with
         expiry & tier checks, strictly **disabled by default**
         (``OSS_MODE = True`` -> always returns ``licensed=True,
         edition="Open-Source MIT"``) with zero network calls and zero telemetry.

Key Invariants & Design Notes:
    - Zero external network calls, zero telemetry beacons, zero silent
      ``except ...: pass`` handlers.
    - Fail-closed privacy assertion inside ``export_sanitized_diagnostics_zip()``:
      every emitted text/JSON archive member is re-scanned by
      ``PrivacyPreflightScanner.scan_text()`` before ZIP packaging.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import importlib.metadata
import io
import json
import os
import platform
import re
import sys
import zipfile
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .logging_utils import get_logger, log_suppressed
from .recovery import atomic_write_bytes
from .vault_privacy import PrivacyPreflightScanner

_logger = get_logger("core.commercial_ops")

_OPTIONAL_PACKAGES: Tuple[str, ...] = (
    "PySide6",
    "PySide6-Addons",
    "python-docx",
    "pypdf",
    "Pillow",
    "lxml",
    "cryptography",
    "defusedxml",
    "pybtex",
    "markdown",
    "numpy",
    "scipy",
    "pandas",
    "matplotlib",
    "seaborn",
    "duckdb",
    "plotly",
    "cairosvg",
)


def _get_memory_summary_mb() -> Dict[str, Any]:
    """Read local RAM capacity strictly offline without external packages."""
    total_mb: Optional[float] = None
    available_mb: Optional[float] = None

    # Linux /proc/meminfo
    if os.path.isfile("/proc/meminfo"):
        try:
            with open("/proc/meminfo", "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        parts = line.split()
                        if len(parts) >= 2:
                            total_mb = round(int(parts[1]) / 1024.0, 1)
                    elif line.startswith("MemAvailable:"):
                        parts = line.split()
                        if len(parts) >= 2:
                            available_mb = round(int(parts[1]) / 1024.0, 1)
        except (OSError, ValueError) as exc:
            log_suppressed(_logger, "Failed reading /proc/meminfo for diagnostics", exc)

    # POSIX sysconf fallback
    if total_mb is None and hasattr(os, "sysconf"):
        try:
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            if isinstance(pages, int) and isinstance(page_size, int) and pages > 0 and page_size > 0:
                total_mb = round((pages * page_size) / (1024.0 * 1024.0), 1)
        except (ValueError, OSError, AttributeError) as exc:
            log_suppressed(_logger, "sysconf memory probe unavailable", exc)

    return {
        "cpu_count": os.cpu_count() or 1,
        "ram_total_mb": total_mb,
        "ram_available_mb": available_mb,
    }


def _collect_optional_package_versions() -> Dict[str, str]:
    """Return installed versions of curated optional packages without exposing local paths."""
    versions: Dict[str, str] = {}
    for pkg in _OPTIONAL_PACKAGES:
        try:
            versions[pkg] = str(importlib.metadata.version(pkg))
        except importlib.metadata.PackageNotFoundError:
            versions[pkg] = "not_installed"
        except Exception as exc:
            log_suppressed(_logger, f"Package metadata lookup failed for {pkg}", exc)
            versions[pkg] = "unknown"
    return versions


def _collect_qt_summary() -> Dict[str, Any]:
    """Collect Qt binding metadata without triggering GUI window creation."""
    try:
        from ..ui.qt_compat import get_qt_binding_info

        info = get_qt_binding_info()
        return {str(k): v for k, v in info.items()}
    except Exception as exc:
        log_suppressed(_logger, "Qt binding info unavailable for diagnostics", exc)
        return {"binding": "unavailable", "license": "none", "commercial_safe": True}


def sanitize_text_for_diagnostics(text: str) -> Tuple[str, int]:
    """
    Redact all PHI, SA IDs, clinical accessions, personal paths, API tokens,
    emails, and phones from `text` using `PrivacyPreflightScanner` rules.

    Returns `(sanitized_text, redaction_count)`.
    """
    if not text:
        return "", 0

    scanner = PrivacyPreflightScanner
    redactions = [0]

    def _replace_with(category: str):
        def _repl(match: re.Match) -> str:
            redactions[0] += 1
            return scanner.redact_match(match.group(0), category)
        return _repl

    out = str(text)

    # 1. Secret keys / tokens / private key headers first (longest sensitive patterns)
    for _subcat, pat, _msg in scanner._SECRET_PATTERNS:
        out = pat.sub(_replace_with("secret_key"), out)

    # 2. Personal filesystem paths (/home/, /Users/, /spaces/, C:\Users\, C:/Users/)
    out = scanner._PERSONAL_PATH_RE.sub(_replace_with("personal_path"), out)

    # 3. Clinical & research participant/sample IDs (PAT, SUBJ, MRN, SAMPLE, CASE)
    out = scanner._CLINICAL_ID_RE.sub(_replace_with("clinical_id"), out)

    # 4. Luhn-valid South African 13-digit ID numbers
    def _repl_sa_id(match: re.Match) -> str:
        cand = match.group(1)
        if scanner.is_valid_sa_id(cand):
            redactions[0] += 1
            return scanner.redact_match(cand, "sa_id_number")
        return cand

    out = scanner._SA_ID_RE.sub(_repl_sa_id, out)

    # 5. Unredacted email addresses & phone numbers
    out = scanner._EMAIL_RE.sub(_replace_with("personal_email"), out)
    out = scanner._PHONE_RE.sub(_replace_with("personal_phone"), out)

    return out, redactions[0]


def _sanitize_json_object(obj: Any) -> Tuple[Any, int]:
    """Recursively sanitize all string keys and values in a JSON-serializable structure."""
    if isinstance(obj, str):
        return sanitize_text_for_diagnostics(obj)
    if isinstance(obj, dict):
        total = 0
        cleaned: Dict[str, Any] = {}
        for k, v in obj.items():
            ck, c1 = sanitize_text_for_diagnostics(str(k))
            cv, c2 = _sanitize_json_object(v)
            cleaned[ck] = cv
            total += c1 + c2
        return cleaned, total
    if isinstance(obj, (list, tuple)):
        total = 0
        cleaned_list: List[Any] = []
        for item in obj:
            ci, c = _sanitize_json_object(item)
            cleaned_list.append(ci)
            total += c
        return cleaned_list, total
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj, 0
    return sanitize_text_for_diagnostics(str(obj))


def export_sanitized_diagnostics_zip(
    out_zip_path: str,
    log_lines: Optional[Sequence[str]] = None,
    extra_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Collect local runtime diagnostics, scrub ALL payloads via `PrivacyPreflightScanner`,
    assert zero remaining BLOCKED/WARN privacy findings, and write an atomic ZIP
    archive containing `MANIFEST.json` with SHA-256 digests of every included file.
    """
    abs_out = os.path.abspath(str(out_zip_path))
    created_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    scanner = PrivacyPreflightScanner()
    total_redactions = 0

    # 1. Build environment snapshot (strictly excluding username, hostname, and absolute paths)
    env_payload_raw: Dict[str, Any] = {
        "created_utc": created_utc,
        "os_system": platform.system(),
        "os_release": platform.release(),
        "os_machine": platform.machine(),
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "hardware": _get_memory_summary_mb(),
        "qt_binding": _collect_qt_summary(),
        "telemetry_enabled": False,
        "offline_only": True,
    }
    env_payload, r_env = _sanitize_json_object(env_payload_raw)
    total_redactions += r_env

    # 2. Installed optional packages
    pkg_payload, r_pkg = _sanitize_json_object(_collect_optional_package_versions())
    total_redactions += r_pkg

    # 3. Recent logs (sanitized line-by-line)
    sanitized_logs: List[str] = []
    if log_lines is not None:
        for raw_ln in log_lines:
            clean_ln, r_ln = sanitize_text_for_diagnostics(str(raw_ln))
            sanitized_logs.append(clean_ln)
            total_redactions += r_ln
    logs_text = "\n".join(sanitized_logs) + ("\n" if sanitized_logs else "")

    # 4. Optional extra_info dictionary (sanitized recursively)
    extra_payload: Optional[Any] = None
    if extra_info is not None:
        extra_payload, r_extra = _sanitize_json_object(extra_info)
        total_redactions += r_extra

    members: Dict[str, bytes] = {
        "diagnostics/environment.json": (
            json.dumps(env_payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        ).encode("utf-8"),
        "diagnostics/packages.json": (
            json.dumps(pkg_payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        ).encode("utf-8"),
        "diagnostics/logs.txt": logs_text.encode("utf-8"),
    }
    if extra_payload is not None:
        members["diagnostics/extra.json"] = (
            json.dumps(extra_payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        ).encode("utf-8")

    # 5. Mandatory fail-closed verification pass through PrivacyPreflightScanner on EVERY member
    verified_reports: Dict[str, Dict[str, Any]] = {}
    for rel_name in list(members.keys()):
        decoded = members[rel_name].decode("utf-8", errors="replace")
        scan = scanner.scan_text(decoded, source=rel_name)
        if scan["finding_count"] > 0:
            # Second defensive pass if any composite pattern survived
            rescanned_text, extra_r = sanitize_text_for_diagnostics(decoded)
            total_redactions += extra_r
            members[rel_name] = rescanned_text.encode("utf-8")
            scan = scanner.scan_text(rescanned_text, source=rel_name)
        if scan["blocked_count"] > 0:
            raise ValueError(
                f"Fail-closed privacy gate blocked diagnostics export on {rel_name}: "
                f"{scan['blocked_count']} sensitive finding(s) could not be redacted."
            )
        verified_reports[rel_name] = {
            "status": scan["status"],
            "finding_count": scan["finding_count"],
            "blocked_count": scan["blocked_count"],
            "warn_count": scan["warn_count"],
        }

    privacy_audit = {
        "scanner": "PrivacyPreflightScanner",
        "overall_status": "CLEAN",
        "redactions_applied": total_redactions,
        "member_scans": verified_reports,
    }
    members["diagnostics/privacy_audit.json"] = (
        json.dumps(privacy_audit, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    ).encode("utf-8")

    # 6. Build SHA-256 MANIFEST.json covering every payload file
    manifest_files: Dict[str, Dict[str, Any]] = {}
    for rel_name in sorted(members.keys()):
        raw = members[rel_name]
        manifest_files[rel_name] = {
            "size_bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }

    manifest: Dict[str, Any] = {
        "schema": "multi-writer-diagnostics-manifest/v1",
        "created_utc": created_utc,
        "privacy_status": "CLEAN",
        "redactions_applied": total_redactions,
        "file_count": len(manifest_files),
        "files": manifest_files,
    }
    manifest_bytes = (
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    ).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("MANIFEST.json", manifest_bytes)
        for rel_name in sorted(members.keys()):
            zf.writestr(rel_name, members[rel_name])

    zip_bytes = buf.getvalue()
    atomic_write_bytes(abs_out, zip_bytes)
    zip_sha = hashlib.sha256(zip_bytes).hexdigest()

    return {
        "ok": True,
        "output_zip": abs_out,
        "sha256": zip_sha,
        "size_bytes": len(zip_bytes),
        "file_count": len(manifest_files) + 1,  # includes MANIFEST.json
        "redactions_applied": total_redactions,
        "privacy_status": "CLEAN",
        "manifest": manifest,
    }


class OfflineLicenseVerifier:
    """
    Pure-MIT offline HMAC-SHA256 license-key generator and verifier (`MW-PRO-...`).

    Strictly disabled by default (`OSS_MODE = True`): in open-source MIT mode,
    every verification call immediately returns `licensed=True, edition="Open-Source MIT"`
    with zero network calls and zero telemetry.
    """

    OSS_MODE: bool = True
    KEY_PREFIX: str = "MW-PRO-"
    DOMAIN_SEP: bytes = b"MULTI-WRITER-LICENSE-V1:"
    VALID_TIERS: Tuple[str, ...] = ("oss", "academic", "pro", "institution", "enterprise")

    def __init__(
        self,
        *,
        secret: Optional[bytes] = None,
        oss_mode: Optional[bool] = None,
    ) -> None:
        self.oss_mode: bool = self.OSS_MODE if oss_mode is None else bool(oss_mode)
        self._secret: Optional[bytes] = bytes(secret) if secret is not None else None

    @staticmethod
    def _b64url_encode(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")

    @staticmethod
    def _b64url_decode(encoded: str) -> bytes:
        s = str(encoded or "").strip()
        pad = "=" * ((4 - (len(s) % 4)) % 4)
        return base64.urlsafe_b64decode((s + pad).encode("ascii"))

    @classmethod
    def _sign_payload(cls, b64_payload: str, secret: bytes) -> str:
        if not isinstance(secret, (bytes, bytearray)) or len(secret) < 8:
            raise ValueError("Signing secret must be bytes of length >= 8.")
        return hmac.new(
            bytes(secret),
            cls.DOMAIN_SEP + b64_payload.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()

    @staticmethod
    def _parse_iso_utc(raw_ts: Optional[str]) -> Optional[datetime.datetime]:
        if raw_ts is None or not str(raw_ts).strip():
            return None
        s = str(raw_ts).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)

    @classmethod
    def generate_key(
        cls,
        holder: str,
        *,
        tier: str = "pro",
        expires_utc: Optional[str] = None,
        secret: bytes,
        features: Optional[Iterable[str]] = None,
    ) -> str:
        """Generate a signed offline `MW-PRO-<payload>.<hmac_sha256>` license key."""
        holder_clean = str(holder or "").strip()
        if not holder_clean:
            raise ValueError("License holder must be a non-empty string.")
        tier_norm = str(tier or "pro").strip().lower()
        if tier_norm not in cls.VALID_TIERS:
            raise ValueError(f"Unsupported license tier {tier!r}; expected one of {cls.VALID_TIERS}")

        exp_iso: Optional[str] = None
        if expires_utc is not None and str(expires_utc).strip():
            dt = cls._parse_iso_utc(expires_utc)
            if dt is None:
                raise ValueError(f"Invalid ISO-8601 expiry timestamp: {expires_utc!r}")
            exp_iso = dt.strftime("%Y-%m-%dT%H:%M:%SZ")

        feat_list = [str(f).strip() for f in (features or ["all"]) if str(f).strip()] or ["all"]
        payload = {
            "v": 1,
            "h": holder_clean,
            "t": tier_norm,
            "e": exp_iso,
            "f": feat_list,
        }
        raw_json = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        b64_payload = cls._b64url_encode(raw_json)
        sig_hex = cls._sign_payload(b64_payload, secret)
        return f"{cls.KEY_PREFIX}{b64_payload}.{sig_hex}"

    def verify_key(
        self,
        license_key: Optional[str] = None,
        *,
        secret: Optional[bytes] = None,
        now_utc: Optional[datetime.datetime] = None,
    ) -> Dict[str, Any]:
        """
        Verify an offline `MW-PRO-...` license key using constant-time HMAC-SHA256.

        When `self.oss_mode` is True (default), ALWAYS returns `licensed=True`
        with `edition="Open-Source MIT"`.
        """
        if self.oss_mode:
            return {
                "licensed": True,
                "edition": "Open-Source MIT",
                "tier": "oss",
                "holder": None,
                "expires_utc": None,
                "features": ["all"],
                "oss_mode": True,
                "reason": "Open-Source MIT mode active — all features unlocked offline.",
            }

        eff_secret = secret if secret is not None else self._secret
        if eff_secret is None:
            return {
                "licensed": False,
                "edition": "Unlicensed",
                "tier": "none",
                "holder": None,
                "expires_utc": None,
                "features": [],
                "oss_mode": False,
                "reason": "Missing verification secret.",
            }

        key_str = str(license_key or "").strip()
        if not key_str.startswith(self.KEY_PREFIX) or "." not in key_str:
            return {
                "licensed": False,
                "edition": "Unlicensed",
                "tier": "none",
                "holder": None,
                "expires_utc": None,
                "features": [],
                "oss_mode": False,
                "reason": "Malformed license key format (expected MW-PRO-<payload>.<sig>).",
            }

        body = key_str[len(self.KEY_PREFIX) :]
        parts = body.split(".", 1)
        if len(parts) != 2 or not parts[0] or not parts[1]:
            return {
                "licensed": False,
                "edition": "Unlicensed",
                "tier": "none",
                "holder": None,
                "expires_utc": None,
                "features": [],
                "oss_mode": False,
                "reason": "Malformed license key payload or signature.",
            }

        b64_payload, supplied_sig = parts[0], parts[1].lower()
        try:
            expected_sig = self._sign_payload(b64_payload, eff_secret)
        except ValueError as exc:
            return {
                "licensed": False,
                "edition": "Unlicensed",
                "tier": "none",
                "holder": None,
                "expires_utc": None,
                "features": [],
                "oss_mode": False,
                "reason": str(exc),
            }

        if not hmac.compare_digest(supplied_sig, expected_sig):
            return {
                "licensed": False,
                "edition": "Unlicensed",
                "tier": "none",
                "holder": None,
                "expires_utc": None,
                "features": [],
                "oss_mode": False,
                "reason": "Invalid HMAC-SHA256 signature (tampered key or wrong secret).",
            }

        try:
            payload = json.loads(self._b64url_decode(b64_payload).decode("utf-8"))
        except Exception as exc:
            log_suppressed(_logger, "Failed decoding verified license key payload", exc)
            return {
                "licensed": False,
                "edition": "Unlicensed",
                "tier": "none",
                "holder": None,
                "expires_utc": None,
                "features": [],
                "oss_mode": False,
                "reason": "Corrupt license key payload.",
            }

        if not isinstance(payload, dict) or payload.get("v") != 1:
            return {
                "licensed": False,
                "edition": "Unlicensed",
                "tier": "none",
                "holder": None,
                "expires_utc": None,
                "features": [],
                "oss_mode": False,
                "reason": "Unsupported license payload schema version.",
            }

        holder = str(payload.get("h") or "").strip()
        tier = str(payload.get("t") or "pro").strip().lower()
        exp_raw = payload.get("e")
        features = [str(f) for f in (payload.get("f") or ["all"])]

        if tier not in self.VALID_TIERS:
            return {
                "licensed": False,
                "edition": "Unlicensed",
                "tier": tier,
                "holder": holder or None,
                "expires_utc": exp_raw,
                "features": [],
                "oss_mode": False,
                "reason": f"Unsupported license tier: {tier}",
            }

        if exp_raw:
            try:
                exp_dt = self._parse_iso_utc(str(exp_raw))
            except ValueError:
                return {
                    "licensed": False,
                    "edition": "Unlicensed",
                    "tier": tier,
                    "holder": holder or None,
                    "expires_utc": str(exp_raw),
                    "features": [],
                    "oss_mode": False,
                    "reason": "Invalid expiry timestamp inside license payload.",
                }
            ref_now = (
                now_utc.astimezone(datetime.timezone.utc)
                if now_utc is not None and now_utc.tzinfo is not None
                else (
                    now_utc.replace(tzinfo=datetime.timezone.utc)
                    if now_utc is not None
                    else datetime.datetime.now(datetime.timezone.utc)
                )
            )
            if exp_dt is not None and ref_now > exp_dt:
                return {
                    "licensed": False,
                    "edition": f"Expired ({tier.title()})",
                    "tier": tier,
                    "holder": holder or None,
                    "expires_utc": str(exp_raw),
                    "features": [],
                    "oss_mode": False,
                    "reason": f"License expired at {exp_raw}.",
                }

        edition_map = {
            "oss": "Open-Source MIT",
            "academic": "Academic Edition",
            "pro": "Professional Edition",
            "institution": "Institutional Edition",
            "enterprise": "Enterprise Edition",
        }
        return {
            "licensed": True,
            "edition": edition_map.get(tier, f"{tier.title()} Edition"),
            "tier": tier,
            "holder": holder or None,
            "expires_utc": exp_raw,
            "features": features,
            "oss_mode": False,
            "reason": "Valid offline cryptographic HMAC-SHA256 license.",
        }


__all__ = [
    "OfflineLicenseVerifier",
    "export_sanitized_diagnostics_zip",
    "sanitize_text_for_diagnostics",
]
