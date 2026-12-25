#!/usr/bin/env python3
"""
Multi-Writer — SentinelScan & HealthBeacon: Zero-GPL CycloneDX 1.5 SBOM Auditor
==============================================================================
Module:       scripts/audit_zero_gpl_sbom.py
Layer:        Packaging & CI Security — SentinelScan / HealthBeacon
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python 3.9+ stdlib only (argparse, ast, datetime, glob, json,
              os, pathlib, re, sys, uuid, importlib.metadata)

Purpose:
    Audits `pyproject.toml`, `requirements*.txt`, and Python AST imports across
    `multi_writer/` and `multiwriter/` to emit a CycloneDX 1.5 JSON SBOM
    (`--out <path>`) and enforce a strict Zero-Strong-Copyleft gate (`--check`)
    verifying zero GPL/AGPL dependencies across shipping manifests and imports.

Security & Rootless Invariants:
    - 100% read-only static AST analysis (zero code execution, zero network
      calls, zero privileged operations); fails closed with exit code 1 on any
      strong-copyleft license violation.

Key Exports:
    - `audit_repository`, `main`
"""

from __future__ import annotations

import argparse
import ast
import datetime
import glob
import importlib.metadata
import json
import os
import pathlib
import re
import sys
import uuid
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

# Known Python 3.9+ standard library top-level module names (fallback when sys.stdlib_module_names is absent)
_FALLBACK_STDLIB: Set[str] = {
    "__future__", "_thread", "abc", "aifc", "argparse", "array", "ast", "asynchat",
    "asyncio", "asyncore", "atexit", "audioop", "base64", "bdb", "binascii",
    "binhex", "bisect", "builtins", "bz2", "calendar", "cgi", "cgitb", "chunk",
    "cmath", "cmd", "code", "codecs", "codeop", "collections", "colorsys",
    "compileall", "concurrent", "configparser", "contextlib", "contextvars",
    "copy", "copyreg", "cProfile", "crypt", "csv", "ctypes", "curses",
    "dataclasses", "datetime", "dbm", "decimal", "difflib", "dis", "distutils",
    "doctest", "email", "encodings", "ensurepip", "enum", "errno", "faulthandler",
    "fcntl", "filecmp", "fileinput", "fnmatch", "formatter", "fractions",
    "ftplib", "functools", "gc", "getopt", "getpass", "gettext", "glob",
    "graphlib", "grp", "gzip", "hashlib", "heapq", "hmac", "html", "http",
    "imaplib", "imghdr", "imp", "importlib", "inspect", "io", "ipaddress",
    "itertools", "json", "keyword", "lib2to3", "linecache", "locale", "logging",
    "lzma", "mailbox", "mailcap", "marshal", "math", "mimetypes", "mmap",
    "modulefinder", "msilib", "msvcrt", "multiprocessing", "netrc", "nis",
    "nntplib", "numbers", "operator", "optparse", "os", "ossaudiodev", "parser",
    "pathlib", "pdb", "pickle", "pickletools", "pipes", "pkgutil", "platform",
    "plistlib", "poplib", "posix", "posixpath", "pprint", "profile", "pstats",
    "pty", "pwd", "py_compile", "pyclbr", "pydoc", "queue", "quopri", "random",
    "re", "readline", "reprlib", "resource", "rlcompleter", "runpy", "sched",
    "secrets", "select", "selectors", "shelve", "shlex", "shutil", "signal",
    "site", "smtpd", "smtplib", "sndhdr", "socket", "socketserver", "spwd",
    "sqlite3", "ssl", "stat", "statistics", "string", "stringprep", "struct",
    "subprocess", "sunau", "symbol", "symtable", "sys", "sysconfig", "syslog",
    "tabnanny", "tarfile", "telnetlib", "tempfile", "termios", "test", "textwrap",
    "threading", "time", "timeit", "tkinter", "token", "tokenize", "tomllib",
    "trace", "traceback", "tracemalloc", "tty", "turtle", "turtledemo", "types",
    "typing", "unicodedata", "unittest", "urllib", "uu", "uuid", "venv",
    "warnings", "wave", "weakref", "webbrowser", "winreg", "winsound", "wsgiref",
    "xdrlib", "xml", "xmlrpc", "zipapp", "zipfile", "zipimport", "zlib",
    "zoneinfo", "ntpath", "genericpath",
}

_STDLIB_MODULES: Set[str] = set(getattr(sys, "stdlib_module_names", ())) | _FALLBACK_STDLIB
_INTERNAL_PACKAGES: Set[str] = {"multi_writer", "multiwriter"}

# Map top-level Python import names -> canonical PyPI distribution names
_IMPORT_TO_DIST: Dict[str, str] = {
    "PIL": "Pillow",
    "docx": "python-docx",
    "yaml": "PyYAML",
    "bs4": "beautifulsoup4",
    "cv2": "opencv-python",
    "sklearn": "scikit-learn",
    "google": "google-genai",
    "fitz": "PyMuPDF",
    "language_tool_python": "language-tool-python",
    "Levenshtein": "python-Levenshtein",
    "cairosvg": "CairoSVG",
    "pyside6": "PySide6",
    "PySide6": "PySide6",
    "PyQt6": "PyQt6",
    "PyQt5": "PyQt5",
}

# Verified SPDX licenses for Multi-Writer's commercial-safe ecosystem
_KNOWN_LICENSES: Dict[str, str] = {
    "python-docx": "MIT",
    "pypdf": "BSD-3-Clause",
    "pillow": "MIT-CMU",
    "lxml": "BSD-3-Clause",
    "pyside6": "LGPL-3.0-only",
    "pyside6-addons": "LGPL-3.0-only",
    "shiboken6": "LGPL-3.0-only",
    "cryptography": "Apache-2.0 OR BSD-3-Clause",
    "defusedxml": "PSF-2.0",
    "pybtex": "MIT",
    "markdown": "BSD-3-Clause",
    "numpy": "BSD-3-Clause",
    "scipy": "BSD-3-Clause",
    "pandas": "BSD-3-Clause",
    "matplotlib": "PSF-2.0",
    "seaborn": "BSD-3-Clause",
    "duckdb": "MIT",
    "plotly": "MIT",
    "pyarrow": "Apache-2.0",
    "cairosvg": "LGPL-3.0-or-later",
    "spacy": "MIT",
    "keyring": "MIT",
    "google-genai": "Apache-2.0",
    "pytest": "MIT",
    "pytest-cov": "MIT",
    "ruff": "MIT",
    "bandit": "Apache-2.0",
    "pyyaml": "MIT",
    "faster-whisper": "MIT",
    "language-tool-python": "LGPL-2.1-or-later",
    # Explicitly classified forbidden strong-copyleft packages
    "pyqt6": "GPL-3.0-only",
    "pyqt6-qt6": "GPL-3.0-only",
    "pyqt6-sip": "GPL-3.0-only",
    "pyqt6-webengine": "GPL-3.0-only",
    "pyqt6-webengine-qt6": "GPL-3.0-only",
    "pyqt5": "GPL-3.0-only",
    "pyqt5-qt5": "GPL-3.0-only",
    "pyqt5-sip": "GPL-3.0-only",
    "pyqt5-webengine": "GPL-3.0-only",
    "pymupdf": "AGPL-3.0-only",
    "fitz": "AGPL-3.0-only",
    "mysqlclient": "GPL-2.0-only",
    "rpy2": "GPL-2.0-or-later",
    "scapy": "GPL-2.0-only",
    "unidecode": "GPL-2.0-or-later",
    "gnureadline": "GPL-3.0-only",
    "python-levenshtein": "GPL-2.0-or-later",
    "levenshtein": "GPL-2.0-or-later",
    "fuzzywuzzy": "GPL-2.0-only",
    "pygsl": "GPL-2.0-only",
}

# Strictly forbidden strong-copyleft / PyQt packages (normalized lowercase)
FORBIDDEN_PACKAGES: Set[str] = {
    "pyqt6",
    "pyqt6-qt6",
    "pyqt6-sip",
    "pyqt6-webengine",
    "pyqt6-webengine-qt6",
    "pyqt5",
    "pyqt5-qt5",
    "pyqt5-sip",
    "pyqt5-webengine",
    "pymupdf",
    "fitz",
    "mysqlclient",
    "rpy2",
    "scapy",
    "unidecode",
    "gnureadline",
    "python-levenshtein",
    "levenshtein",
    "fuzzywuzzy",
    "pygsl",
}

# Legacy developer-only optional extras documented as excluded from releases
_EXCLUDED_LEGACY_EXTRAS: Set[str] = {"pyqt6"}

_STRONG_COPYLEFT_RE = re.compile(r"(?<![A-Za-z])(?:A?GPL)(?:-[0-9.]+|\s*v?[0-9.]|\b)", re.IGNORECASE)
_REQ_SPEC_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?\s*([<>=!~].*?)?(?:\s*;.*)?$")


def _normalize_pkg_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", str(name or "").strip()).lower()


def _parse_req_line(line: str) -> Optional[Tuple[str, str]]:
    """Parse a PEP 508 requirement line into `(package_name, version_spec)`."""
    stripped = line.split("#", 1)[0].strip()
    if not stripped or stripped.startswith(("-", "--")):
        return None
    m = _REQ_SPEC_RE.match(stripped)
    if not m:
        return None
    pkg = m.group(1).strip()
    ver = (m.group(2) or "").strip()
    return pkg, ver


def _parse_pyproject_toml(pyproject_path: pathlib.Path) -> Dict[str, Any]:
    """Parse `pyproject.toml` using `tomllib` (3.11+) or a pure-stdlib fallback (3.9/3.10)."""
    text = pyproject_path.read_text(encoding="utf-8")
    try:
        import tomllib  # type: ignore

        return tomllib.loads(text)
    except ImportError:
        # Python 3.9/3.10 fallback parser below
        tomllib = None  # noqa: F841

    # Pure-stdlib TOML parser covering [project] scalars and string arrays cleanly
    data: Dict[str, Any] = {"project": {"dependencies": [], "optional-dependencies": {}}}
    section = ""
    current_array_key: Optional[str] = None
    current_array_target: Optional[List[str]] = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        # Remove trailing comments outside quotes
        in_q = False
        q_char = ""
        cleaned_chars: List[str] = []
        for ch in line:
            if ch in ('"', "'") and not in_q:
                in_q = True
                q_char = ch
            elif in_q and ch == q_char:
                in_q = False
            elif not in_q and ch == "#":
                break
            cleaned_chars.append(ch)
        line = "".join(cleaned_chars).strip()
        if not line:
            continue

        if current_array_target is not None:
            for m_str in re.finditer(r'"([^"]+)"|\'([^\']+)\'', line):
                current_array_target.append(m_str.group(1) or m_str.group(2))
            if "]" in line:
                current_array_key = None
                current_array_target = None
            continue

        m_sec = re.match(r"^\[([^\]]+)\]$", line)
        if m_sec:
            section = m_sec.group(1).strip()
            continue

        m_kv = re.match(r"^([A-Za-z0-9_\-]+)\s*=\s*(.+)$", line)
        if not m_kv:
            continue
        key, val = m_kv.group(1).strip(), m_kv.group(2).strip()

        if section == "project":
            if key in ("name", "version", "description"):
                m_s = re.match(r'^"([^"]*)"|^\'([^\']*)\'', val)
                if m_s:
                    data["project"][key] = m_s.group(1) if m_s.group(1) is not None else m_s.group(2)
            elif key == "license":
                m_l = re.search(r'text\s*=\s*"([^"]+)"', val)
                if m_l:
                    data["project"]["license"] = {"text": m_l.group(1)}
            elif key == "dependencies" and val.startswith("["):
                arr: List[str] = []
                for m_str in re.finditer(r'"([^"]+)"|\'([^\']+)\'', val):
                    arr.append(m_str.group(1) or m_str.group(2))
                data["project"]["dependencies"] = arr
                if "]" not in val:
                    current_array_key = key
                    current_array_target = arr
        elif section == "project.optional-dependencies" and val.startswith("["):
            arr = []
            for m_str in re.finditer(r'"([^"]+)"|\'([^\']+)\'', val):
                arr.append(m_str.group(1) or m_str.group(2))
            data["project"]["optional-dependencies"][key] = arr
            if "]" not in val:
                current_array_key = key
                current_array_target = arr

    return data


def _resolve_license_spdx(pkg_name: str) -> str:
    """Resolve SPDX license string from curated registry or installed importlib.metadata."""
    norm = _normalize_pkg_name(pkg_name)
    if norm in _KNOWN_LICENSES:
        return _KNOWN_LICENSES[norm]
    try:
        meta = importlib.metadata.metadata(pkg_name)
        lic = str(meta.get("License") or "").strip()
        if lic and lic.upper() != "UNKNOWN" and len(lic) <= 64:
            return lic
        classifiers = meta.get_all("Classifier") or []
        for cls_line in classifiers:
            if cls_line.startswith("License ::"):
                if "GNU General Public License" in cls_line and "Lesser" not in cls_line:
                    return "GPL-3.0-only"
                if "GNU Affero General Public License" in cls_line:
                    return "AGPL-3.0-only"
                if "Lesser General Public License" in cls_line:
                    return "LGPL-3.0-only"
                if "MIT License" in cls_line:
                    return "MIT"
                if "Apache Software License" in cls_line:
                    return "Apache-2.0"
                if "BSD License" in cls_line:
                    return "BSD-3-Clause"
                if "Python Software Foundation" in cls_line:
                    return "PSF-2.0"
    except Exception:
        return "UNKNOWN"
    return "UNKNOWN"


def _is_forbidden_license(spdx: str) -> bool:
    """Return True if SPDX expression includes strong-copyleft GPL/AGPL (LGPL is permitted)."""
    s = str(spdx or "")
    # Mask out LGPL tokens before testing for GPL/AGPL
    without_lgpl = re.sub(r"LGPL(?:-[0-9.]+)?(?:-only|-or-later)?", "", s, flags=re.IGNORECASE)
    return bool(_STRONG_COPYLEFT_RE.search(without_lgpl))


def _scan_ast_imports(repo_root: pathlib.Path) -> List[Dict[str, str]]:
    """AST-scan all Python files under `multi_writer/` and `multiwriter/` for external imports."""
    found: List[Dict[str, str]] = []
    for pkg_dir_name in ("multi_writer", "multiwriter"):
        pkg_dir = repo_root / pkg_dir_name
        if not pkg_dir.is_dir():
            continue
        for py_path in sorted(pkg_dir.rglob("*.py")):
            rel = str(py_path.relative_to(repo_root)).replace("\\", "/")
            try:
                tree = ast.parse(py_path.read_text(encoding="utf-8", errors="replace"), filename=rel)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".", 1)[0]
                        if top and top not in _STDLIB_MODULES and top not in _INTERNAL_PACKAGES:
                            found.append({"module": top, "file": rel, "line": str(node.lineno)})
                elif isinstance(node, ast.ImportFrom):
                    if node.level == 0 and node.module:
                        top = node.module.split(".", 1)[0]
                        if top and top not in _STDLIB_MODULES and top not in _INTERNAL_PACKAGES:
                            found.append({"module": top, "file": rel, "line": str(node.lineno)})
    return found


def audit_repository(repo_root: pathlib.Path) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    """
    Audit `repo_root` and return `(cyclonedx_1_5_sbom_dict, violations_list)`.
    """
    repo_root = repo_root.resolve()
    proj_name = "multi-writer"
    proj_version = "1.4.0"
    proj_license = "MIT"

    # Track components keyed by normalized package name
    components_map: Dict[str, Dict[str, Any]] = {}
    violations: List[Dict[str, str]] = []
    excluded_legacy_extras: List[str] = []

    def _register(
        raw_name: str,
        *,
        version_spec: str = "",
        scope: str = "required",
        source: str,
    ) -> None:
        canonical = _IMPORT_TO_DIST.get(raw_name, raw_name)
        norm = _normalize_pkg_name(canonical)
        spdx = _resolve_license_spdx(canonical)
        entry = components_map.get(norm)
        if entry is None:
            entry = {
                "name": canonical,
                "norm": norm,
                "version": version_spec or "unspecified",
                "scope": scope,
                "license": spdx,
                "sources": [source],
            }
            components_map[norm] = entry
        else:
            if source not in entry["sources"]:
                entry["sources"].append(source)
            if scope == "required":
                entry["scope"] = "required"
            if version_spec and entry["version"] == "unspecified":
                entry["version"] = version_spec

        # Enforce Zero-GPL / Zero-AGPL / Zero-PyQt6 policy
        if norm in FORBIDDEN_PACKAGES or _is_forbidden_license(spdx):
            violations.append(
                {
                    "package": canonical,
                    "license": spdx,
                    "source": source,
                    "reason": (
                        f"Forbidden strong-copyleft / PyQt package '{canonical}' "
                        f"(license={spdx}) detected in {source}."
                    ),
                }
            )

    # 1. Parse pyproject.toml
    pyproject_path = repo_root / "pyproject.toml"
    if pyproject_path.is_file():
        pyp = _parse_pyproject_toml(pyproject_path)
        proj = pyp.get("project") if isinstance(pyp.get("project"), dict) else {}
        proj_name = str(proj.get("name") or proj_name)
        proj_version = str(proj.get("version") or proj_version)
        lic_obj = proj.get("license")
        if isinstance(lic_obj, dict) and lic_obj.get("text"):
            proj_license = str(lic_obj["text"])
        elif isinstance(lic_obj, str):
            proj_license = lic_obj

        for dep in proj.get("dependencies") or []:
            parsed = _parse_req_line(str(dep))
            if parsed:
                _register(parsed[0], version_spec=parsed[1], scope="required", source="pyproject.toml:dependencies")

        opt_deps = proj.get("optional-dependencies") or {}
        if isinstance(opt_deps, dict):
            for extra_name, dep_list in sorted(opt_deps.items()):
                if str(extra_name).strip().lower() in _EXCLUDED_LEGACY_EXTRAS:
                    excluded_legacy_extras.append(str(extra_name))
                    continue
                for dep in dep_list or []:
                    parsed = _parse_req_line(str(dep))
                    if parsed:
                        _register(
                            parsed[0],
                            version_spec=parsed[1],
                            scope="optional",
                            source=f"pyproject.toml:optional-dependencies.{extra_name}",
                        )

    # 2. Parse requirements*.txt in repo root
    for req_file in sorted(glob.glob(str(repo_root / "requirements*.txt"))):
        req_path = pathlib.Path(req_file)
        rel_req = req_path.name
        for raw_ln in req_path.read_text(encoding="utf-8", errors="replace").splitlines():
            parsed = _parse_req_line(raw_ln)
            if parsed:
                _register(parsed[0], version_spec=parsed[1], scope="required", source=rel_req)

    # 3. AST-scan Python imports across multi_writer/ & multiwriter/
    ast_imports = _scan_ast_imports(repo_root)
    for imp in ast_imports:
        _register(
            imp["module"],
            version_spec="",
            scope="optional",
            source=f"ast-import:{imp['file']}:{imp['line']}",
        )

    # 4. Assemble CycloneDX 1.5 JSON SBOM
    root_bom_ref = f"pkg:pypi/{_normalize_pkg_name(proj_name)}@{proj_version}"
    cdx_components: List[Dict[str, Any]] = []
    dep_refs: List[str] = []

    for norm_key in sorted(components_map.keys()):
        comp = components_map[norm_key]
        bom_ref = f"pkg:pypi/{norm_key}"
        dep_refs.append(bom_ref)
        lic_id = comp["license"]
        lic_entry: Dict[str, Any] = (
            {"license": {"id": lic_id}}
            if " OR " not in lic_id and lic_id != "UNKNOWN"
            else (
                {"expression": lic_id}
                if " OR " in lic_id
                else {"license": {"name": "UNKNOWN"}}
            )
        )
        cdx_components.append(
            {
                "type": "library",
                "bom-ref": bom_ref,
                "name": comp["name"],
                "version": comp["version"],
                "scope": comp["scope"],
                "purl": bom_ref,
                "licenses": [lic_entry],
                "properties": [
                    {"name": "multi-writer:sources", "value": ", ".join(comp["sources"][:10])},
                ],
            }
        )

    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sbom: Dict[str, Any] = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": timestamp,
            "tools": [
                {
                    "vendor": "Multi-Writer",
                    "name": "audit_zero_gpl_sbom.py",
                    "version": "1.0.0",
                }
            ],
            "component": {
                "type": "application",
                "bom-ref": root_bom_ref,
                "name": proj_name,
                "version": proj_version,
                "purl": root_bom_ref,
                "licenses": [{"license": {"id": proj_license}}],
            },
            "properties": [
                {"name": "multi-writer:policy", "value": "zero-gpl-agpl-pyqt6"},
                {"name": "multi-writer:violation_count", "value": str(len(violations))},
                {
                    "name": "multi-writer:excluded_legacy_extras",
                    "value": ",".join(excluded_legacy_extras) or "none",
                },
            ],
        },
        "components": cdx_components,
        "dependencies": [
            {
                "ref": root_bom_ref,
                "dependsOn": dep_refs,
            }
        ],
    }

    return sbom, violations


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Multi-Writer Zero-GPL/AGPL/PyQt6 Audit & CycloneDX 1.5 SBOM Generator"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Enforce zero forbidden GPL/AGPL/PyQt6 packages (exit 1 on any violation).",
    )
    parser.add_argument(
        "--out",
        type=str,
        default="",
        help="Write CycloneDX 1.5 JSON SBOM to the specified file path.",
    )
    parser.add_argument(
        "--repo-root",
        type=str,
        default="",
        help="Repository root directory to audit (defaults to parent of scripts/).",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress non-error informational output.",
    )
    args = parser.parse_args(argv)

    repo_root = (
        pathlib.Path(args.repo_root).resolve()
        if args.repo_root
        else pathlib.Path(__file__).resolve().parent.parent
    )

    sbom, violations = audit_repository(repo_root)

    if args.out:
        out_path = pathlib.Path(args.out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(sbom, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if not args.quiet:
            print(f"[SBOM] Wrote CycloneDX 1.5 SBOM ({len(sbom['components'])} components) -> {out_path}")

    if violations:
        print(
            f"[FAIL] Zero-GPL/PyQt6 SBOM audit detected {len(violations)} violation(s):",
            file=sys.stderr,
        )
        for v in violations:
            print(f"  - {v['reason']}", file=sys.stderr)
        return 1

    if not args.quiet:
        print(
            f"[PASS] Zero-GPL/AGPL/PyQt6 audit clean: {len(sbom['components'])} components "
            f"inventoried in CycloneDX {sbom['specVersion']} SBOM (0 violations)."
        )

    if not args.out and not args.check and not args.quiet:
        print(json.dumps(sbom, indent=2, ensure_ascii=False))

    return 0


if __name__ == "__main__":
    sys.exit(main())
