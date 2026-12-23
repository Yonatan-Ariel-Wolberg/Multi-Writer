"""
Multi-Writer — Lightweight Local Plugin SDK with Strict SHA-256 Trust Gate
======================================================================
Module:       multi_writer.core.plugin_sdk
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (dataclasses, hashlib, hmac, importlib.util, json,
              os, re, sys); multi_writer.core.{logging_utils,recovery,security}

Purpose:
    Provides a 100% offline, fail-closed local plugin discovery and execution
    SDK for Multi-Writer:
      - Discovers plugins cleanly from `~/.multi_writer/plugins/` and optional
        `<project>/.multiwriter_plugins/` without executing any code during
        discovery.
      - Validates `plugin.json` manifests (`id`, `name`, `version`, `license`,
        `capabilities` in `{"template", "chart", "exporter", "linter"}`, and
        `entrypoint`).
      - Enforces strict `os.path.realpath` containment so plugin manifests and
        entrypoints can never escape their plugin root via `..` or symlinks.
      - Enforces a **Strict Trust Gate**: project-local plugins (and untrusted
        plugins in general) are NEVER auto-executed unless explicitly approved
        via `trust_plugin(plugin_id, sha256)`; verifies the entrypoint file's
        SHA-256 against the user's trust allowlist in constant time right before
        `importlib` loading, rejecting any tampered plugin cleanly.
      - Exposes a capability-enforced `PluginRegistry` for registering custom
        `template`, `chart`, `exporter`, and `linter` extensions.

Key Invariants & Design Notes:
    - Zero cloud plugin marketplace, zero remote code download, zero `eval`/`exec`.
    - Zero silent `except ...: pass` handlers anywhere in this module.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib.util
import json
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .logging_utils import get_logger, log_suppressed
from .recovery import atomic_write, atomic_write_bytes
from .security import PathSecurity, SecurityError

_logger = get_logger("core.plugin_sdk")

VALID_CAPABILITIES: frozenset = frozenset({"template", "chart", "exporter", "linter"})
_PLUGIN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class PluginError(Exception):
    """Base exception for Multi-Writer plugin SDK failures."""


class PluginSecurityError(PluginError, ValueError):
    """Raised when a plugin violates path containment, manifest schema, or capability rules."""


class PluginTrustError(PluginError, PermissionError):
    """Raised when a plugin is untrusted or its file SHA-256 fails trust verification."""


@dataclass(frozen=True)
class PluginDescriptor:
    """Immutable metadata for a discovered local plugin (read-only; code not executed)."""

    id: str
    name: str
    version: str
    license: str
    capabilities: Tuple[str, ...]
    entrypoint: str
    entrypoint_func: str
    plugin_dir: str
    entrypoint_path: str
    scope: str  # "user" | "project"
    sha256: str
    trusted: bool = False
    tampered: bool = False
    description: str = ""
    bundle_sha256: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "license": self.license,
            "capabilities": list(self.capabilities),
            "entrypoint": self.entrypoint,
            "scope": self.scope,
            "sha256": self.sha256,
            "bundle_sha256": self.bundle_sha256,
            "trusted": self.trusted,
            "tampered": self.tampered,
            "description": self.description,
        }


class PluginRegistry:
    """
    Capability-scoped registration facade passed to a trusted plugin's `register(registry)` entrypoint.

    Security invariant: NEVER exposes a direct reference to `PluginManager` (`_manager` is absent),
    preventing plugins from bypassing `_require_capability()` or mutating trust stores.
    """

    __slots__ = (
        "_plugin_id",
        "_allowed",
        "_submit_registration",
        "registered_items",
    )

    def __init__(
        self,
        descriptor: PluginDescriptor,
        submit_registration: Callable[[str, str, Dict[str, Any]], None],
    ) -> None:
        self._plugin_id = descriptor.id
        self._allowed = frozenset(descriptor.capabilities)
        self._submit_registration = submit_registration
        self.registered_items: Dict[str, List[str]] = {
            "template": [],
            "chart": [],
            "exporter": [],
            "linter": [],
        }

    @property
    def plugin_id(self) -> str:
        return self._plugin_id

    def _require_capability(self, cap: str) -> None:
        if cap not in self._allowed:
            raise PluginSecurityError(
                f"Plugin {self._plugin_id!r} attempted to register {cap!r} "
                f"without declaring {cap!r} in plugin.json capabilities {sorted(self._allowed)}."
            )

    def register_template(self, template_id: str, template_spec: Dict[str, Any]) -> None:
        """Register a custom document/snippet template dictionary."""
        self._require_capability("template")
        tid = str(template_id or "").strip()
        if not tid:
            raise PluginSecurityError("Template ID must be non-empty.")
        if not isinstance(template_spec, dict):
            raise PluginSecurityError("Template specification must be a dictionary.")
        record = dict(template_spec)
        record.setdefault("id", tid)
        record["plugin_id"] = self._plugin_id
        self._submit_registration("template", tid, record)
        self.registered_items["template"].append(tid)

    def register_chart(
        self,
        chart_id: str,
        handler: Callable[..., Any],
        *,
        name: str = "",
        description: str = "",
    ) -> None:
        """Register a custom offline chart renderer callable."""
        self._require_capability("chart")
        cid = str(chart_id or "").strip()
        if not cid or not callable(handler):
            raise PluginSecurityError("Chart registration requires a non-empty ID and callable handler.")
        self._submit_registration(
            "chart",
            cid,
            {
                "id": cid,
                "name": name or cid,
                "description": description,
                "handler": handler,
                "plugin_id": self._plugin_id,
            },
        )
        self.registered_items["chart"].append(cid)

    def register_exporter(
        self,
        exporter_id: str,
        handler: Callable[..., Any],
        *,
        name: str = "",
        extension: str = "",
        description: str = "",
    ) -> None:
        """Register a custom offline document exporter callable."""
        self._require_capability("exporter")
        eid = str(exporter_id or "").strip()
        if not eid or not callable(handler):
            raise PluginSecurityError("Exporter registration requires a non-empty ID and callable handler.")
        self._submit_registration(
            "exporter",
            eid,
            {
                "id": eid,
                "name": name or eid,
                "extension": extension,
                "description": description,
                "handler": handler,
                "plugin_id": self._plugin_id,
            },
        )
        self.registered_items["exporter"].append(eid)

    def register_linter(
        self,
        linter_id: str,
        handler: Callable[[str], List[Dict[str, Any]]],
        *,
        name: str = "",
        description: str = "",
    ) -> None:
        """Register a custom read-only prose/manuscript linter callable."""
        self._require_capability("linter")
        lid = str(linter_id or "").strip()
        if not lid or not callable(handler):
            raise PluginSecurityError("Linter registration requires a non-empty ID and callable handler.")
        self._submit_registration(
            "linter",
            lid,
            {
                "id": lid,
                "name": name or lid,
                "description": description,
                "handler": handler,
                "plugin_id": self._plugin_id,
            },
        )
        self.registered_items["linter"].append(lid)


def compute_file_sha256(filepath: str) -> str:
    """Compute lowercase hexadecimal SHA-256 digest of a file."""
    hasher = hashlib.sha256()
    with open(filepath, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_plugin_bundle_sha256(plugin_dir: str) -> str:
    """
    Compute a deterministic Merkle-like SHA-256 over `plugin.json` and EVERY sibling `.py`
    module inside `plugin_dir` (sorted by canonical POSIX relative path).
    Rejects symlinks escaping `plugin_dir` so neither manifest edits nor sibling `.py`
    tampering can bypass the trust gate.
    """
    real_pdir = os.path.realpath(plugin_dir)
    if not os.path.isdir(real_pdir):
        raise PluginSecurityError(f"Plugin directory not found: {plugin_dir!r}")

    members: List[Tuple[str, str]] = []
    for root, dirs, files in os.walk(real_pdir, followlinks=False):
        dirs[:] = sorted(
            d for d in dirs
            if d not in ("__pycache__", ".git", ".pytest_cache")
            and not os.path.islink(os.path.join(root, d))
        )
        for fname in sorted(files):
            low = fname.lower()
            if fname != PluginManager.MANIFEST_FILENAME and not low.endswith(".py"):
                continue
            full_p = os.path.join(root, fname)
            if os.path.islink(full_p):
                raise PluginSecurityError(
                    f"Symlink file rejected inside plugin directory: {fname!r}"
                )
            rel_posix = os.path.relpath(full_p, real_pdir).replace("\\", "/")
            try:
                safe_p = PathSecurity.safe_join(real_pdir, rel_posix)
            except SecurityError as exc:
                raise PluginSecurityError(f"Plugin bundle file escapes root: {exc}") from exc
            members.append((rel_posix, safe_p))

    members.sort(key=lambda item: item[0])
    hasher = hashlib.sha256()
    hasher.update(b"MW-PLUGIN-BUNDLE-v1\x00")
    for rel_posix, full_p in members:
        with open(full_p, "rb") as fh:
            data = fh.read()
        hasher.update(rel_posix.encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(str(len(data)).encode("ascii"))
        hasher.update(b"\x00")
        hasher.update(data)
        hasher.update(b"\x00")
    return hasher.hexdigest()


class PluginManager:
    """
    Offline Local Plugin Manager with Strict SHA-256 Trust Gate & Path Containment.

    Discovery roots:
      - User plugins: `~/.multi_writer/plugins/` (overridable via `user_plugins_dir`)
      - Project plugins: `<project>/.multiwriter_plugins/` (when `project_dir` is set)
    """

    DEFAULT_USER_DIR = os.path.join("~", ".multi_writer", "plugins")
    DEFAULT_TRUST_STORE = os.path.join("~", ".multi_writer", "trusted_plugins.json")
    PROJECT_PLUGINS_SUBDIR = ".multiwriter_plugins"
    MANIFEST_FILENAME = "plugin.json"

    def __init__(
        self,
        *,
        user_plugins_dir: Optional[str] = None,
        project_dir: Optional[str] = None,
        trust_store_path: Optional[str] = None,
    ) -> None:
        self.user_plugins_dir: str = os.path.abspath(
            os.path.expanduser(user_plugins_dir or self.DEFAULT_USER_DIR)
        )
        self.project_dir: Optional[str] = (
            os.path.abspath(os.path.expanduser(project_dir)) if project_dir else None
        )
        self.project_plugins_dir: Optional[str] = (
            os.path.join(self.project_dir, self.PROJECT_PLUGINS_SUBDIR)
            if self.project_dir
            else None
        )
        if trust_store_path is not None:
            self.trust_store_path = os.path.abspath(os.path.expanduser(trust_store_path))
        elif user_plugins_dir is not None:
            self.trust_store_path = os.path.join(
                os.path.dirname(self.user_plugins_dir), "trusted_plugins.json"
            )
        else:
            self.trust_store_path = os.path.abspath(os.path.expanduser(self.DEFAULT_TRUST_STORE))

        self._trust_allowlist: Dict[str, str] = {}
        self._trust_bundle_allowlist: Dict[str, str] = {}
        self._discovered: Dict[str, PluginDescriptor] = {}
        self._loaded_modules: Dict[str, Any] = {}
        self._templates: Dict[str, Dict[str, Any]] = {}
        self._charts: Dict[str, Dict[str, Any]] = {}
        self._exporters: Dict[str, Dict[str, Any]] = {}
        self._linters: Dict[str, Dict[str, Any]] = {}
        self.last_discovery_errors: List[str] = []

        self._load_trust_store()

    # ------------------------------------------------------------------
    # Trust Allowlist Management (Fail-Closed SHA-256 Pinning)
    # ------------------------------------------------------------------

    def _load_trust_store(self) -> None:
        self._trust_allowlist.clear()
        self._trust_bundle_allowlist.clear()
        if not os.path.isfile(self.trust_store_path):
            return
        try:
            with open(self.trust_store_path, "r", encoding="utf-8-sig") as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                entries = raw.get("trusted_plugins", raw)
                if isinstance(entries, dict):
                    for pid, digest in entries.items():
                        pid_str = str(pid).strip()
                        dig_str = str(digest).strip().lower()
                        if _PLUGIN_ID_RE.fullmatch(pid_str) and _SHA256_RE.fullmatch(dig_str):
                            self._trust_allowlist[pid_str] = dig_str
                bundles = raw.get("trusted_bundles", {})
                if isinstance(bundles, dict):
                    for pid, bdig in bundles.items():
                        pid_str = str(pid).strip()
                        dig_str = str(bdig).strip().lower()
                        if _PLUGIN_ID_RE.fullmatch(pid_str) and _SHA256_RE.fullmatch(dig_str):
                            self._trust_bundle_allowlist[pid_str] = dig_str
        except Exception as exc:
            log_suppressed(_logger, f"Failed loading plugin trust store {self.trust_store_path!r}", exc)

    def _save_trust_store(self) -> None:
        payload = {
            "schema_version": 2,
            "trusted_plugins": dict(sorted(self._trust_allowlist.items())),
            "trusted_bundles": dict(sorted(self._trust_bundle_allowlist.items())),
        }
        atomic_write_bytes(
            self.trust_store_path,
            (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8"),
            mode=0o600,
        )

    def trust_plugin(
        self,
        plugin_id: str,
        sha256: str,
        *,
        bundle_sha256: Optional[str] = None,
    ) -> None:
        """
        Explicitly approve a plugin ID pinned to an exact 64-hex-char SHA-256 digest
        AND automatically pin the full plugin bundle hash (`plugin.json` + all sibling `.py` files).
        """
        pid = str(plugin_id or "").strip()
        digest = str(sha256 or "").strip().lower()
        if not _PLUGIN_ID_RE.fullmatch(pid):
            raise PluginSecurityError(f"Invalid plugin ID: {plugin_id!r}")
        if not _SHA256_RE.fullmatch(digest):
            raise PluginSecurityError(
                f"Invalid SHA-256 digest for plugin {pid!r}: expected 64 lowercase hex characters."
            )

        resolved_bundle: Optional[str] = None
        if bundle_sha256 is not None:
            b_clean = str(bundle_sha256).strip().lower()
            if not _SHA256_RE.fullmatch(b_clean):
                raise PluginSecurityError(f"Invalid bundle SHA-256 digest for plugin {pid!r}.")
            resolved_bundle = b_clean
        else:
            desc = self._discovered.get(pid)
            if desc is None:
                self.discover_plugins()
                desc = self._discovered.get(pid)
            if desc is not None and os.path.isdir(desc.plugin_dir):
                resolved_bundle = compute_plugin_bundle_sha256(desc.plugin_dir)

        self._trust_allowlist[pid] = digest
        if resolved_bundle:
            self._trust_bundle_allowlist[pid] = resolved_bundle
        self._save_trust_store()

    def revoke_trust(self, plugin_id: str) -> bool:
        """Remove `plugin_id` from the trust allowlist and unload any active registrations."""
        pid = str(plugin_id or "").strip()
        existed = (pid in self._trust_allowlist) or (pid in self._trust_bundle_allowlist)
        if pid in self._trust_allowlist:
            del self._trust_allowlist[pid]
        if pid in self._trust_bundle_allowlist:
            del self._trust_bundle_allowlist[pid]
        if existed:
            self._save_trust_store()
        self.unload_plugin(pid)
        return existed

    def get_trusted_sha256(self, plugin_id: str) -> Optional[str]:
        return self._trust_allowlist.get(str(plugin_id or "").strip())

    def is_trusted(self, plugin_id: str, sha256: str) -> bool:
        """Return True iff `plugin_id` is in the trust allowlist with a constant-time matching SHA-256."""
        expected = self._trust_allowlist.get(str(plugin_id or "").strip())
        if not expected:
            return False
        return hmac.compare_digest(expected, str(sha256 or "").strip().lower())

    # ------------------------------------------------------------------
    # Read-Only Discovery & Manifest Parsing (Zero Code Execution)
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_entrypoint_spec(raw_entry: str) -> Tuple[str, str]:
        entry = str(raw_entry or "").strip()
        if not entry:
            raise PluginSecurityError("Plugin manifest missing non-empty 'entrypoint'.")
        if ":" in entry:
            rel_file, func_name = entry.split(":", 1)
            func_name = func_name.strip() or "register"
        else:
            rel_file, func_name = entry, "register"
        rel_file = rel_file.strip()
        if not rel_file.lower().endswith(".py"):
            raise PluginSecurityError(f"Plugin entrypoint must be a .py file, got {rel_file!r}.")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", func_name):
            raise PluginSecurityError(f"Invalid plugin entrypoint function name: {func_name!r}.")
        return rel_file, func_name

    def _inspect_plugin_dir(
        self,
        root_dir: str,
        plugin_dir: str,
        scope: str,
    ) -> PluginDescriptor:
        real_root = os.path.realpath(root_dir)
        real_pdir = os.path.realpath(plugin_dir)
        try:
            common = os.path.commonpath([real_root, real_pdir])
        except ValueError as exc:
            raise PluginSecurityError(f"Cross-drive plugin escape detected: {plugin_dir!r}") from exc
        if common != real_root or real_pdir == real_root:
            raise PluginSecurityError(
                f"Plugin directory {plugin_dir!r} escapes root {root_dir!r}."
            )

        manifest_path = PathSecurity.safe_join(real_pdir, self.MANIFEST_FILENAME)
        if not os.path.isfile(manifest_path):
            raise PluginSecurityError(f"Missing {self.MANIFEST_FILENAME} in {real_pdir!r}.")

        try:
            with open(manifest_path, "r", encoding="utf-8") as fh:
                manifest = json.load(fh)
        except Exception as exc:
            raise PluginSecurityError(f"Invalid JSON in {manifest_path!r}: {exc}") from exc

        if not isinstance(manifest, dict):
            raise PluginSecurityError(f"Plugin manifest must be a JSON object: {manifest_path!r}")

        pid = str(manifest.get("id") or "").strip()
        name = str(manifest.get("name") or "").strip()
        version = str(manifest.get("version") or "").strip()
        lic = str(manifest.get("license") or "").strip()
        raw_caps = manifest.get("capabilities")
        raw_entry = str(manifest.get("entrypoint") or "").strip()
        description = str(manifest.get("description") or "").strip()

        if not _PLUGIN_ID_RE.fullmatch(pid):
            raise PluginSecurityError(f"Invalid or missing plugin id in {manifest_path!r}: {pid!r}")
        if not name or not version or not lic:
            raise PluginSecurityError(
                f"Plugin {pid!r} manifest must declare non-empty 'name', 'version', and 'license'."
            )
        if not isinstance(raw_caps, list) or not raw_caps:
            raise PluginSecurityError(
                f"Plugin {pid!r} manifest must declare a non-empty 'capabilities' list."
            )
        caps: List[str] = []
        for c in raw_caps:
            cs = str(c).strip().lower()
            if cs not in VALID_CAPABILITIES:
                raise PluginSecurityError(
                    f"Plugin {pid!r} declared unsupported capability {c!r}; "
                    f"allowed: {sorted(VALID_CAPABILITIES)}."
                )
            if cs not in caps:
                caps.append(cs)

        rel_file, func_name = self._parse_entrypoint_spec(raw_entry)
        try:
            entrypoint_path = PathSecurity.safe_join(real_pdir, rel_file)
        except SecurityError as exc:
            raise PluginSecurityError(
                f"Plugin {pid!r} entrypoint {rel_file!r} escapes plugin directory: {exc}"
            ) from exc

        if not os.path.isfile(entrypoint_path):
            raise PluginSecurityError(
                f"Plugin {pid!r} entrypoint file not found: {rel_file!r}"
            )

        sha256_hex = compute_file_sha256(entrypoint_path)
        bundle_sha256 = compute_plugin_bundle_sha256(real_pdir)
        pinned = self._trust_allowlist.get(pid)
        pinned_bundle = self._trust_bundle_allowlist.get(pid)
        entry_or_bundle_ok = bool(
            pinned
            and (
                hmac.compare_digest(pinned, sha256_hex)
                or hmac.compare_digest(pinned, bundle_sha256)
            )
        )
        bundle_ok = True if not pinned_bundle else hmac.compare_digest(pinned_bundle, bundle_sha256)
        trusted = bool(entry_or_bundle_ok and bundle_ok)
        tampered = bool((pinned or pinned_bundle) and not trusted)

        return PluginDescriptor(
            id=pid,
            name=name,
            version=version,
            license=lic,
            capabilities=tuple(caps),
            entrypoint=raw_entry,
            entrypoint_func=func_name,
            plugin_dir=real_pdir,
            entrypoint_path=entrypoint_path,
            scope=scope,
            sha256=sha256_hex,
            bundle_sha256=bundle_sha256,
            trusted=trusted,
            tampered=tampered,
            description=description,
        )

    def discover_plugins(self) -> List[PluginDescriptor]:
        """
        Discover plugins in user and optional project plugin directories (strictly read-only).

        ZERO plugin code is imported or executed during discovery.
        """
        self._load_trust_store()
        self._discovered.clear()
        self.last_discovery_errors.clear()

        roots: List[Tuple[str, str]] = [("user", self.user_plugins_dir)]
        if self.project_plugins_dir:
            roots.append(("project", self.project_plugins_dir))

        found: List[PluginDescriptor] = []
        for scope, root_dir in roots:
            if not root_dir or not os.path.isdir(root_dir):
                continue
            try:
                entries = sorted(os.listdir(root_dir))
            except OSError as exc:
                log_suppressed(_logger, f"Could not list plugins directory {root_dir!r}", exc)
                continue

            for entry in entries:
                candidate_dir = os.path.join(root_dir, entry)
                if not os.path.isdir(candidate_dir):
                    continue
                try:
                    desc = self._inspect_plugin_dir(root_dir, candidate_dir, scope)
                    if desc.id in self._discovered and scope == "project" and self._discovered[desc.id].scope == "user":
                        msg = f"[project] Blocked project plugin {desc.id!r} attempting to shadow user plugin."
                        self.last_discovery_errors.append(msg)
                        log_suppressed(_logger, msg, PluginSecurityError(msg))
                        continue
                    self._discovered[desc.id] = desc
                    found.append(desc)
                except (PluginSecurityError, SecurityError) as exc:
                    msg = f"[{scope}] Skipping invalid plugin {entry!r}: {exc}"
                    self.last_discovery_errors.append(msg)
                    log_suppressed(_logger, msg, exc)

        return found

    # ------------------------------------------------------------------
    # Trust-Gated Loading & Extension Accessors
    # ------------------------------------------------------------------

    def load_plugin(self, plugin_id: str) -> Dict[str, Any]:
        """
        Load and register a discovered plugin AFTER enforcing strict containment and SHA-256 trust.

        Raises:
          - `KeyError` if `plugin_id` was not discovered.
          - `PluginTrustError` (subclass of `PermissionError`) if plugin is untrusted
            or its entrypoint SHA-256 has changed since approval.
          - `PluginSecurityError` (subclass of `ValueError`) if containment or entrypoint fails.
        """
        if plugin_id not in self._discovered:
            self.discover_plugins()
        if plugin_id not in self._discovered:
            raise KeyError(f"Plugin {plugin_id!r} not found in discovered plugins.")

        desc = self._discovered[plugin_id]

        # Re-inspect manifest & bundle live right before load to catch plugin.json or sibling .py tampering!
        self._load_trust_store()
        try:
            fresh_desc = self._inspect_plugin_dir(os.path.dirname(desc.plugin_dir), desc.plugin_dir, desc.scope)
        except PluginSecurityError:
            raise

        # Re-verify containment right before load
        try:
            real_entry = PathSecurity.safe_join(
                fresh_desc.plugin_dir,
                os.path.relpath(fresh_desc.entrypoint_path, fresh_desc.plugin_dir),
            )
        except SecurityError as exc:
            raise PluginSecurityError(
                f"Plugin {plugin_id!r} failed realpath containment check: {exc}"
            ) from exc

        if not os.path.isfile(real_entry):
            raise PluginSecurityError(f"Plugin {plugin_id!r} entrypoint disappeared: {real_entry!r}")

        # Re-compute BOTH live entrypoint SHA-256 and full bundle SHA-256 (plugin.json + sibling .py)
        live_sha256 = compute_file_sha256(real_entry)
        live_bundle_sha256 = compute_plugin_bundle_sha256(fresh_desc.plugin_dir)
        pinned = self._trust_allowlist.get(plugin_id)
        pinned_bundle = self._trust_bundle_allowlist.get(plugin_id)
        if pinned is None:
            raise PluginTrustError(
                f"Blocked untrusted {fresh_desc.scope} plugin {plugin_id!r}. "
                f"Explicitly approve via trust_plugin({plugin_id!r}, {live_sha256!r}) before loading."
            )
        if not (
            hmac.compare_digest(pinned, live_sha256)
            or hmac.compare_digest(pinned, live_bundle_sha256)
        ):
            raise PluginTrustError(
                f"Blocked tampered plugin {plugin_id!r}: entrypoint SHA-256 mismatch "
                f"(trusted={pinned[:12]}..., actual={live_sha256[:12]}...)."
            )
        if pinned_bundle is not None and not hmac.compare_digest(pinned_bundle, live_bundle_sha256):
            raise PluginTrustError(
                f"Blocked tampered plugin {plugin_id!r}: plugin.json or sibling .py bundle SHA-256 mismatch "
                f"(trusted={pinned_bundle[:12]}..., actual={live_bundle_sha256[:12]}...)."
            )

        # Clean up any previous registrations for this plugin before reloading
        self.unload_plugin(plugin_id)

        safe_slug = re.sub(r"[^A-Za-z0-9_]+", "_", plugin_id)
        mod_name = f"multi_writer_plugin_{safe_slug}_{live_bundle_sha256[:12]}"
        spec = importlib.util.spec_from_file_location(mod_name, real_entry)
        if spec is None or spec.loader is None:
            raise PluginSecurityError(f"Could not construct module spec for plugin {plugin_id!r}.")

        # Private closure-scoped registrar prevents plugins from accessing PluginManager via reg._manager
        allowed_caps = frozenset(fresh_desc.capabilities)
        stores = {
            "template": self._templates,
            "chart": self._charts,
            "exporter": self._exporters,
            "linter": self._linters,
        }

        def _submit_registration(kind: str, item_id: str, record: Dict[str, Any]) -> None:
            if kind not in allowed_caps or kind not in stores:
                raise PluginSecurityError(
                    f"Plugin {plugin_id!r} attempted unauthorized {kind!r} registration."
                )
            store = stores[kind]
            existing = store.get(item_id)
            if existing is not None and existing.get("plugin_id") not in (None, plugin_id):
                raise PluginSecurityError(
                    f"Plugin {plugin_id!r} cannot overwrite {kind!r} ID {item_id!r} owned by {existing.get('plugin_id')!r}."
                )
            store[item_id] = record

        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        try:
            spec.loader.exec_module(module)
            reg_fn = getattr(module, fresh_desc.entrypoint_func, None)
            if not callable(reg_fn):
                raise PluginSecurityError(
                    f"Plugin {plugin_id!r} entrypoint {fresh_desc.entrypoint!r} does not expose callable "
                    f"{fresh_desc.entrypoint_func!r}."
                )
            registry = PluginRegistry(fresh_desc, _submit_registration)
            reg_fn(registry)
        except Exception:
            sys.modules.pop(mod_name, None)
            self.unload_plugin(plugin_id)
            raise

        self._loaded_modules[plugin_id] = (mod_name, module)
        return {
            "ok": True,
            "id": plugin_id,
            "name": fresh_desc.name,
            "version": fresh_desc.version,
            "scope": fresh_desc.scope,
            "sha256": live_sha256,
            "bundle_sha256": live_bundle_sha256,
            "registered": dict(registry.registered_items),
        }

    def load_all_trusted(self) -> Dict[str, Any]:
        """Discover plugins and load ONLY explicitly SHA-256-trusted plugins; skip all others safely."""
        discovered = self.discover_plugins()
        loaded: List[str] = []
        blocked: List[Dict[str, str]] = []
        for desc in discovered:
            if not desc.trusted:
                reason = "tampered_sha256" if desc.tampered else "untrusted"
                blocked.append({"id": desc.id, "scope": desc.scope, "reason": reason})
                continue
            try:
                self.load_plugin(desc.id)
                loaded.append(desc.id)
            except Exception as exc:
                blocked.append({"id": desc.id, "scope": desc.scope, "reason": str(exc)})
                log_suppressed(_logger, f"Failed loading trusted plugin {desc.id!r}", exc)
        return {"loaded": loaded, "blocked": blocked, "discovered_count": len(discovered)}

    def unload_plugin(self, plugin_id: str) -> None:
        """Unload a plugin module and remove all templates/charts/exporters/linters it registered."""
        loaded = self._loaded_modules.pop(plugin_id, None)
        if loaded is not None:
            mod_name, _mod = loaded
            sys.modules.pop(mod_name, None)

        for store in (self._templates, self._charts, self._exporters, self._linters):
            to_remove = [k for k, v in store.items() if v.get("plugin_id") == plugin_id]
            for k in to_remove:
                del store[k]

    @property
    def templates(self) -> Dict[str, Dict[str, Any]]:
        return dict(self._templates)

    @property
    def charts(self) -> Dict[str, Dict[str, Any]]:
        return dict(self._charts)

    @property
    def exporters(self) -> Dict[str, Dict[str, Any]]:
        return dict(self._exporters)

    @property
    def linters(self) -> Dict[str, Dict[str, Any]]:
        return dict(self._linters)

    @property
    def loaded_plugin_ids(self) -> List[str]:
        return sorted(self._loaded_modules.keys())

    def run_linter(self, linter_id: str, text: str) -> List[Dict[str, Any]]:
        """Execute a registered plugin linter on `text`."""
        if linter_id not in self._linters:
            raise KeyError(f"Plugin linter {linter_id!r} is not registered.")
        return list(self._linters[linter_id]["handler"](text))

    def run_exporter(self, exporter_id: str, *args: Any, **kwargs: Any) -> Any:
        """Execute a registered plugin exporter."""
        if exporter_id not in self._exporters:
            raise KeyError(f"Plugin exporter {exporter_id!r} is not registered.")
        return self._exporters[exporter_id]["handler"](*args, **kwargs)

    def run_chart(self, chart_id: str, *args: Any, **kwargs: Any) -> Any:
        """Execute a registered plugin chart generator."""
        if chart_id not in self._charts:
            raise KeyError(f"Plugin chart {chart_id!r} is not registered.")
        return self._charts[chart_id]["handler"](*args, **kwargs)


__all__ = [
    "VALID_CAPABILITIES",
    "PluginError",
    "PluginSecurityError",
    "PluginTrustError",
    "PluginDescriptor",
    "PluginRegistry",
    "PluginManager",
    "compute_file_sha256",
    "compute_plugin_bundle_sha256",
]
