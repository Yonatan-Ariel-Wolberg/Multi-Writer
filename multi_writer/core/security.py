"""
Multi-Writer — SentinelScan & KeystoneLock: Sanitization, Path Containment & Vault
==============================================================================
Module:       multi_writer.core.security
Layer:        Core — SentinelScan / KeystoneLock Security Primitives
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only; optional `cryptography` for AES-256-GCM

Purpose:
    Centralizes Multi-Writer's defensive security boundaries: strict allowlist
    HTML sanitization (`HTMLSanitizer`), symlink-aware path containment &
    filename sanitization (`PathSecurity`), strict air-gap policy enforcement
    (`StrictAirGapPolicy`), offline `.mwvault` encryption (`VaultEncryption`),
    SHA-256 integrity auditing (`IntegrityAuditor`), and offline phishing/
    homograph link scanning (`scan_phishing_and_scam_links`).

Security & Rootless Invariants:
    - DOM-token HTML sanitization drops active-content subtrees, decodes HTML
      entities prior to URL scheme checks, and sets `rel="noopener noreferrer"`.
    - `PathSecurity.safe_join()` resolves symlinks (`realpath`) and verifies
      containment via `commonpath()` against traversal, cross-drive escapes,
      NUL bytes, BiDi overrides, and Windows reserved device names.
    - `VaultEncryption` enforces 600k PBKDF2-HMAC-SHA256, header AAD / EtM
      constant-time verification, `0o600` atomic writes, and Zip-Bomb limits.

Key Exports:
    - `SecurityError`, `AirGapBlockedError`, `StrictAirGapPolicy`,
      `HTMLSanitizer`, `PathSecurity`, `VaultEncryption`, `IntegrityAuditor`,
      `scan_phishing_and_scam_links`
"""

import os
import re
import io
import html
import hashlib
import hmac
import ipaddress
import shutil
import tempfile
import threading
import unicodedata
import urllib.parse
import zipfile
from html.parser import HTMLParser
from typing import Optional, Dict, Any, List, Tuple

from .logging_utils import get_logger, log_suppressed
from .recovery import atomic_write_bytes

_logger = get_logger("core.security")


class SecurityError(Exception):
    """Raised when a security violation (e.g. path traversal, script injection, or tampering) is detected."""
    pass


class AirGapBlockedError(PermissionError):
    """Raised when an outbound network operation is blocked by StrictAirGapPolicy."""
    pass


class StrictAirGapPolicy:
    """
    Process-wide fail-closed Strict Air-Gap Lock.

    Default state is ``locked=True`` so external HTTPS metadata lookups
    (CrossRef, Europe PMC, arXiv, Open Library) cannot fire accidentally
    unless the user explicitly unlocks online reference lookups.
    Local loopback (127.0.0.1 / ::1 for offline Ollama) is never affected.
    """

    _locked: bool = True
    _lock = threading.RLock()

    @classmethod
    def is_enabled(cls) -> bool:
        with cls._lock:
            return bool(cls._locked)

    @classmethod
    def set_enabled(cls, locked: bool) -> bool:
        with cls._lock:
            cls._locked = bool(locked)
            return cls._locked

    @classmethod
    def assert_network_allowed(cls, operation: str = "external network request") -> None:
        with cls._lock:
            if cls._locked:
                raise AirGapBlockedError(
                    f"Blocked {operation}: Strict Air-Gap Lock is enabled. "
                    "Disable 'Strict Air-Gap Lock' in File → Security (or call "
                    "StrictAirGapPolicy.set_enabled(False)) to allow opt-in external lookups."
                )


class _StrictHTMLSanitizerParser(HTMLParser):
    """True HTMLParser-based strict allowlist sanitizer."""

    # Safe prose/table/structure tags only (no svg, style, script, math, iframe, object, embed, base, form, input, meta, link)
    ALLOWED_TAGS = frozenset({
        'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'br', 'hr',
        'strong', 'b', 'em', 'i', 'u', 's', 'del', 'strike',
        'sub', 'sup', 'small', 'mark', 'abbr',
        'code', 'pre', 'blockquote', 'table', 'thead', 'tbody', 'tfoot',
        'tr', 'th', 'td', 'caption',
        'ul', 'ol', 'li', 'dl', 'dt', 'dd',
        'span', 'div', 'a', 'img', 'figure', 'figcaption',
    })

    # Container tags whose entire inner subtree (including text) must be dropped
    DROP_CONTENT_TAGS = frozenset({
        'script', 'style', 'svg', 'math', 'iframe', 'object',
        'applet', 'noscript', 'template', 'textarea', 'title', 'head',
    })

    VOID_TAGS = frozenset({'br', 'hr', 'img'})

    GLOBAL_ALLOWED_ATTRS = frozenset({'class', 'id', 'title', 'lang', 'dir', 'role'})
    TAG_ALLOWED_ATTRS: Dict[str, frozenset] = {
        'a': frozenset({'href', 'target', 'rel'}),
        'img': frozenset({'src', 'alt', 'width', 'height'}),
        'th': frozenset({'colspan', 'rowspan', 'scope', 'align', 'valign'}),
        'td': frozenset({'colspan', 'rowspan', 'headers', 'align', 'valign'}),
        'table': frozenset({'summary'}),
        'ol': frozenset({'start', 'type'}),
    }

    SAFE_URL_SCHEMES = frozenset({'http', 'https', 'mailto'})

    # Internal LivePreview placeholder comments preserved across sanitization
    _INTERNAL_PLACEHOLDER_RE = re.compile(r'^(?:MERMAID_BLOCK_\d+|MW_MATH_(?:BLOCK|INLINE)_\d+)$')
    _CTRL_AND_SPACE_RE = re.compile(r'[\x00-\x20\x7f]+')

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._out: List[str] = []
        self._drop_stack: List[str] = []
        self._open_tags: List[str] = []

    @classmethod
    def is_safe_url(cls, raw_url: str) -> bool:
        """
        Decodes HTML entities iteratively and validates URL schemes.
        Allows ONLY http:, https:, mailto:, fragment (#...), or relative paths.
        Blocks javascript:, vbscript:, data:, file:, protocol-relative //, etc.
        """
        if raw_url is None:
            return False

        decoded = str(raw_url)
        # Iteratively unescape (bounded to 5 rounds) to defeat nested-entity smuggling like &amp;#x6a;avascript:
        for _ in range(5):
            unescaped = html.unescape(decoded)
            if unescaped == decoded:
                break
            decoded = unescaped

        # Strip ASCII control characters, tabs, newlines, and spaces used to smuggle schemes
        compact = cls._CTRL_AND_SPACE_RE.sub('', decoded).strip()
        if not compact:
            return False

        # Reject backslashes (blocks Windows UNC \\attacker\share and mixed-slash /\evil or \/evil)
        if "\\" in compact or "\\" in decoded:
            return False

        # Fragment-only URLs are safe
        if compact.startswith('#'):
            return True

        # Reject protocol-relative external URLs (//evil.example)
        if compact.startswith('//'):
            return False

        # Inspect text before first path/query/fragment delimiter for a URL scheme
        prefix = re.split(r'[/?#]', compact, maxsplit=1)[0]
        if ':' in prefix:
            scheme = prefix.split(':', 1)[0].lower()
            return scheme in cls.SAFE_URL_SCHEMES

        # No colon before path delimiter -> relative path (e.g. images/a.png, ./doc.html, /local/a.png)
        return True

    def _filter_attrs(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> List[Tuple[str, str]]:
        allowed = self.GLOBAL_ALLOWED_ATTRS | self.TAG_ALLOWED_ATTRS.get(tag, frozenset())
        cleaned: List[Tuple[str, str]] = []
        seen_names = set()
        has_target_blank = False
        has_rel = False

        for raw_name, raw_val in attrs:
            if not raw_name:
                continue
            name = raw_name.strip().lower()
            # Never permit event handlers (on*) or non-allowlisted attributes
            if name.startswith('on') or name not in allowed or name in seen_names:
                continue

            val = "" if raw_val is None else str(raw_val)

            if name in ('href', 'src'):
                if not self.is_safe_url(val):
                    continue
                val = val.strip()

            if tag == 'a' and name == 'target':
                if val.strip().lower() not in ('_blank', '_self'):
                    continue
                val = val.strip().lower()
                if val == '_blank':
                    has_target_blank = True

            if tag == 'a' and name == 'rel':
                has_rel = True

            seen_names.add(name)
            cleaned.append((name, val))

        # Unconditionally harden target="_blank" links against reverse tabnabbing
        # (strips hostile rel="opener" and always merges noopener + noreferrer)
        if tag == 'a' and has_target_blank:
            safe_rel_allow = frozenset({
                "noopener", "noreferrer", "nofollow", "ugc", "external", "author", "bookmark", "help", "license",
            })
            merged_tokens: List[str] = []
            if has_rel:
                new_cleaned: List[Tuple[str, str]] = []
                for k, v in cleaned:
                    if k == 'rel':
                        for tok in v.lower().split():
                            if tok in safe_rel_allow and tok != "opener" and tok not in merged_tokens:
                                merged_tokens.append(tok)
                    else:
                        new_cleaned.append((k, v))
                cleaned = new_cleaned
            for req_tok in ("noopener", "noreferrer"):
                if req_tok not in merged_tokens:
                    merged_tokens.append(req_tok)
            cleaned.append(('rel', ' '.join(merged_tokens)))

        return cleaned

    def _emit_start_tag(self, tag: str, attrs: List[Tuple[str, Optional[str]]], self_closing: bool = False) -> None:
        safe_attrs = self._filter_attrs(tag, attrs)
        attr_str = "".join(
            f' {name}="{html.escape(val, quote=True)}"'
            for name, val in safe_attrs
        )
        if self_closing or tag in self.VOID_TAGS:
            self._out.append(f"<{tag}{attr_str} />")
        else:
            self._out.append(f"<{tag}{attr_str}>")

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if self._drop_stack:
            if t in self.DROP_CONTENT_TAGS:
                self._drop_stack.append(t)
            return

        if t in self.DROP_CONTENT_TAGS:
            self._drop_stack.append(t)
            return

        if t not in self.ALLOWED_TAGS:
            return

        self._emit_start_tag(t, attrs, self_closing=False)
        if t not in self.VOID_TAGS:
            self._open_tags.append(t)

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if self._drop_stack:
            return
        if t in self.DROP_CONTENT_TAGS or t not in self.ALLOWED_TAGS:
            return
        self._emit_start_tag(t, attrs, self_closing=True)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._drop_stack:
            if t in self._drop_stack:
                # Pop back to the matching dropped container tag
                while self._drop_stack:
                    popped = self._drop_stack.pop()
                    if popped == t:
                        break
            return

        if t not in self.ALLOWED_TAGS or t in self.VOID_TAGS:
            return

        if t in self._open_tags:
            while self._open_tags:
                popped = self._open_tags.pop()
                self._out.append(f"</{popped}>")
                if popped == t:
                    break

    def handle_data(self, data: str) -> None:
        if self._drop_stack:
            return
        self._out.append(html.escape(data, quote=False))

    def handle_comment(self, data: str) -> None:
        if self._drop_stack:
            return
        stripped = data.strip()
        # Allow ONLY internal LivePreview placeholders; strip arbitrary/conditional HTML comments
        if self._INTERNAL_PLACEHOLDER_RE.fullmatch(stripped):
            self._out.append(f"<!--{stripped}-->")

    def handle_pi(self, data: str) -> None:
        return

    def handle_decl(self, decl: str) -> None:
        return

    def unknown_decl(self, data: str) -> None:
        return

    def get_sanitized_html(self) -> str:
        # Close any remaining unclosed allowed tags to guarantee balanced HTML
        while self._open_tags:
            popped = self._open_tags.pop()
            self._out.append(f"</{popped}>")
        return "".join(self._out)


class HTMLSanitizer:
    """Sanitizes HTML content using an HTMLParser strict allowlist to prevent XSS and script injection."""

    ALLOWED_TAGS = set(_StrictHTMLSanitizerParser.ALLOWED_TAGS)
    DANGEROUS_ATTRS = re.compile(
        r'\b(on\w+|formaction|action|srcdoc|xlink:href|href\s*=\s*["\']?\s*(?:javascript|vbscript|data):)',
        re.IGNORECASE,
    )

    @classmethod
    def sanitize(cls, html_content: str) -> str:
        if not html_content:
            return ""
        parser = _StrictHTMLSanitizerParser()
        parser.feed(html_content)
        parser.close()
        return parser.get_sanitized_html()


class PathSecurity:
    """Enforces strict symlink-aware path containment to prevent path traversal attacks."""

    _WINDOWS_RESERVED_NAMES = frozenset({
        "CON", "PRN", "AUX", "NUL",
        "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
        "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
    })

    @staticmethod
    def safe_join(base_dir: str, *paths: str) -> str:
        """
        Safely joins paths, resolving symlinks via os.path.realpath() before verifying
        that the resolved target remains strictly inside the resolved base_dir.
        """
        # Reject embedded NUL bytes before OS path calls to prevent C-API string truncation.
        for part in paths:
            if "\x00" in str(part):
                raise SecurityError("NUL byte detected in path component.")

        # Resolve symlinks on BOTH base and target prior to containment check so an
        # in-tree symlink pointing outside base_dir cannot bypass lexical prefix checks.
        real_base = os.path.realpath(base_dir)
        joined = os.path.join(real_base, *paths)
        real_target = os.path.realpath(joined)

        # commonpath() prevents sibling-prefix bypasses (e.g. /proj_evil matching /proj) and catches drive changes
        try:
            common = os.path.commonpath([real_base, real_target])
        except ValueError:
            raise SecurityError(f"Cross-drive path traversal detected: {real_target}")

        if common != real_base:
            raise SecurityError(
                f"Path traversal or symlink escape detected! Attempted to escape base directory: {real_target}"
            )
        return real_target

    @classmethod
    def sanitize_filename(cls, filename: str) -> str:
        """
        Strips directory components, Unicode bidi/format controls, and dangerous characters.
        Maps empty strings, '.', '..', dot-only names, and control-only names to 'untitled',
        neutralizes Windows reserved device names (including trailing-space stems like 'CON .txt'),
        and enforces a 200-byte UTF-8 filename ceiling preserving extension.
        """
        if not filename:
            return "untitled"
        # Strip Unicode format/bidi-override characters (e.g. U+202E RLO filename spoofing)
        stripped_bidi = "".join(
            ch for ch in str(filename) if unicodedata.category(ch) != "Cf"
        )
        normalized = stripped_bidi.replace("\\", "/")
        raw_base = os.path.basename(normalized)
        clean = re.sub(r'[\/:*?"<>|\x00-\x1f\x7f]', '_', raw_base)
        clean = clean.strip()

        # Reject '.', '..', or dot-only names
        if not clean or clean in (".", "..") or re.fullmatch(r'\.+', clean):
            return "untitled"

        # Strip trailing dots/spaces (Windows filesystem hazard)
        clean = clean.rstrip(" .")
        if not clean or clean in (".", ".."):
            return "untitled"

        # Neutralize Windows reserved device names (e.g. CON, NUL.txt, "CON .txt")
        stem = clean.split(".", 1)[0].rstrip(" ").upper()
        if stem in cls._WINDOWS_RESERVED_NAMES:
            clean = f"_{clean}"

        # Enforce safe <= 200 UTF-8 byte ceiling so ext4/APFS/NTFS never raise ENAMETOOLONG
        encoded = clean.encode("utf-8")
        if len(encoded) > 200:
            base_part, ext_part = os.path.splitext(clean)
            ext_bytes = ext_part.encode("utf-8")
            if len(ext_bytes) > 32:
                ext_part = ""
                ext_bytes = b""
            max_base_bytes = max(1, 200 - len(ext_bytes))
            trimmed_base = base_part.encode("utf-8")[:max_base_bytes].decode("utf-8", errors="ignore").rstrip(" .")
            clean = (trimmed_base or "untitled") + ext_part

        return clean


class VaultEncryption:
    """AES-256-GCM / PBKDF2-HMAC-SHA256 Project Vault Encryption for offline privacy."""

    ITERATIONS = 600_000
    LEGACY_ITERATIONS = 300_000

    # Zip Bomb / Archive Extraction Safety Limits
    MAX_VAULT_FILES = 10_000
    MAX_VAULT_FILE_BYTES = 100 * 1024 * 1024     # 100 MB per single extracted file
    MAX_VAULT_TOTAL_BYTES = 500 * 1024 * 1024    # 500 MB total uncompressed vault size
    # AEAD-authenticated vaults exempt legitimate >100:1 compressible CSV/JSON/SVG files by default
    # (byte ceilings MAX_VAULT_FILE_BYTES / MAX_VAULT_TOTAL_BYTES are ALWAYS strictly enforced)
    MAX_VAULT_COMPRESSION_RATIO = 0.0

    _EXCLUDED_VAULT_DIRS = frozenset({".mw_wal_backups", "__pycache__", ".git", ".pytest_cache"})
    _EXCLUDED_VAULT_FILES = frozenset({
        ".multiwriter.lock", ".multiwriter.lock.reclaim", ".mw_journal.wal.json", ".DS_Store", "Thumbs.db",
    })

    @classmethod
    def is_crypto_available(cls) -> bool:
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
            return True
        except ImportError:
            return False

    @staticmethod
    def _derive_fallback_keys(password: str, salt: bytes, iterations: int) -> Tuple[bytes, bytes]:
        """
        Derives two independent 32-byte keys (enc_key, mac_key) via PBKDF2-HMAC-SHA256
        followed by HKDF-Expand domain separation.
        """
        master_key = hashlib.pbkdf2_hmac(
            'sha256', password.encode('utf-8'), salt, iterations, dklen=32
        )
        # Domain-separate independent encryption and MAC subkeys so CTR keystream never shares key material with HMAC
        enc_key = hmac.new(master_key, b"MWFB-v2-ENC-KEY\x01", hashlib.sha256).digest()
        mac_key = hmac.new(master_key, b"MWFB-v2-MAC-KEY\x01", hashlib.sha256).digest()
        return enc_key, mac_key

    @staticmethod
    def _hmac_ctr_crypt(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
        """Applies HMAC-SHA256 CTR keystream XOR chunk-by-chunk."""
        out = bytearray(len(data))
        block_size = 32
        data_len = len(data)
        offset = 0
        block_idx = 0
        while offset < data_len:
            keystream_block = hmac.new(
                enc_key, nonce + block_idx.to_bytes(4, 'big'), hashlib.sha256
            ).digest()
            end = min(offset + block_size, data_len)
            chunk = data[offset:end]
            for i in range(end - offset):
                out[offset + i] = chunk[i] ^ keystream_block[i]
            offset = end
            block_idx += 1
        return bytes(out)

    @classmethod
    def encrypt_bytes(cls, data: bytes, password: str) -> bytes:
        """Encrypts raw bytes using AES-256-GCM (binding header as AAD) or authenticated MWFB fallback."""
        salt = os.urandom(16)
        nonce = os.urandom(12)

        if cls.is_crypto_available():
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
            from cryptography.hazmat.primitives import hashes

            kdf = PBKDF2HMAC(
                algorithm=hashes.SHA256(),
                length=32,
                salt=salt,
                iterations=cls.ITERATIONS,
            )
            key = kdf.derive(password.encode('utf-8'))
            aesgcm = AESGCM(key)
            header = b"MWV1" + salt + nonce
            # Bind full header (magic + salt + nonce) as Associated Authenticated Data (AAD)
            ciphertext = aesgcm.encrypt(nonce, data, header)
            return header + ciphertext
        else:
            return cls._fallback_encrypt(data, password, salt, nonce)

    @classmethod
    def decrypt_bytes(cls, encrypted_data: bytes, password: str) -> bytes:
        """Decrypts AES-256-GCM (MWV1) or pure-Python authenticated (MWFB) vault payloads."""
        if len(encrypted_data) < 32:
            raise SecurityError("Corrupt vault payload: too short.")

        if encrypted_data[:8] == b"MWVAULT2":
            from ..security.vault_v2 import VaultV2
            from .vault_privacy import VaultError
            try:
                return VaultV2.decrypt_bytes(encrypted_data, password)
            except VaultError as exc:
                raise SecurityError(str(exc)) from exc

        if encrypted_data[:8] == b"MWVAULT1":
            from .vault_privacy import ProjectVault, VaultError
            try:
                return ProjectVault.decrypt_bytes(encrypted_data, password)
            except VaultError as exc:
                raise SecurityError(str(exc)) from exc

        magic = encrypted_data[:4]
        if magic == b"MWV1":
            salt = encrypted_data[4:20]
            nonce = encrypted_data[20:32]
            ciphertext = encrypted_data[32:]
            header = encrypted_data[:32]

            if cls.is_crypto_available():
                from cryptography.hazmat.primitives.ciphers.aead import AESGCM
                from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
                from cryptography.hazmat.primitives import hashes

                for iters in (cls.ITERATIONS, cls.LEGACY_ITERATIONS):
                    kdf = PBKDF2HMAC(
                        algorithm=hashes.SHA256(),
                        length=32,
                        salt=salt,
                        iterations=iters,
                    )
                    key = kdf.derive(password.encode('utf-8'))
                    aesgcm = AESGCM(key)
                    # Try AAD-bound header first, then legacy zero-AAD format for backward compatibility
                    for aad in (header, None):
                        try:
                            return aesgcm.decrypt(nonce, ciphertext, aad)
                        except Exception:
                            continue
                raise SecurityError("Incorrect vault password or data corrupted.")
            else:
                raise SecurityError(
                    "The 'cryptography' library is required to decrypt standard AES-256-GCM vaults (MWV1). "
                    "Please install via 'pip install cryptography'."
                )
        elif magic == b"MWFB":
            salt = encrypted_data[4:20]
            nonce = encrypted_data[20:32]
            payload = encrypted_data[32:]
            return cls._fallback_decrypt(payload, password, salt, nonce)
        else:
            raise SecurityError("Unrecognized vault format.")

    @classmethod
    def _fallback_encrypt(cls, data: bytes, password: str, salt: bytes, nonce: bytes) -> bytes:
        """Encrypt-then-MAC pure-Python fallback using separated enc/mac keys, HMAC-SHA256 CTR, and full-header MAC."""
        enc_key, mac_key = cls._derive_fallback_keys(password, salt, cls.ITERATIONS)
        ciphertext = cls._hmac_ctr_crypt(enc_key, nonce, data)
        header = b"MWFB" + salt + nonce
        tag = hmac.new(mac_key, header + ciphertext, hashlib.sha256).digest()
        return header + tag + ciphertext

    @classmethod
    def _fallback_decrypt(cls, raw: bytes, password: str, salt: bytes, nonce: bytes) -> bytes:
        """Verifies HMAC over magic + salt + nonce + ciphertext before decrypting."""
        if len(raw) < 32:
            raise SecurityError("Corrupt vault payload: missing authentication tag.")

        tag = raw[:32]
        ciphertext = raw[32:]
        header = b"MWFB" + salt + nonce

        for iters in (cls.ITERATIONS, cls.LEGACY_ITERATIONS):
            enc_key, mac_key = cls._derive_fallback_keys(password, salt, iters)
            computed_tag = hmac.new(mac_key, header + ciphertext, hashlib.sha256).digest()
            # Constant-time tag verification before decryption (Encrypt-then-MAC prevents chosen-ciphertext oracles)
            if hmac.compare_digest(tag, computed_tag):
                return cls._hmac_ctr_crypt(enc_key, nonce, ciphertext)

        raise SecurityError("Incorrect vault password or data tampered.")

    @classmethod
    def export_project_to_vault(cls, project_dir: str, password: str, vault_filepath: str) -> None:
        """Archives a Multi-Writer project directory (skipping symlinks & lock/journal files) into an encrypted .mwvault file."""
        real_root = os.path.realpath(project_dir)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for root, dirs, files in os.walk(real_root, followlinks=False):
                # Prune symlinked & ephemeral directories
                dirs[:] = sorted(
                    d for d in dirs
                    if d not in cls._EXCLUDED_VAULT_DIRS
                    and not os.path.islink(os.path.join(root, d))
                )
                for f in sorted(files):
                    if f in cls._EXCLUDED_VAULT_FILES or (
                        f.startswith(".recovery_journal") and f.endswith(".json")
                    ):
                        continue
                    full_p = os.path.join(root, f)
                    if os.path.islink(full_p):
                        continue
                    rel_p = os.path.relpath(full_p, real_root).replace("\\", "/")
                    z.write(full_p, rel_p)

        zip_bytes = buf.getvalue()
        encrypted = cls.encrypt_bytes(zip_bytes, password)
        # Restrict vault permissions to owner-only (0o600) and write atomically to avoid partial archives
        atomic_write_bytes(vault_filepath, encrypted, mode=0o600)

    @classmethod
    def import_vault_to_project(
        cls,
        vault_filepath: str,
        password: str,
        extract_dir: str,
        *,
        max_files: Optional[int] = None,
        max_file_bytes: Optional[int] = None,
        max_total_bytes: Optional[int] = None,
        max_compression_ratio: Optional[float] = None,
    ) -> None:
        """
        Decrypts a .mwvault file (MWV1, MWFB, or MWVAULT1) and safely extracts into
        `extract_dir` via an atomic staging directory with `0o600` file permissions,
        strict Zip Slip, duplicate-member, symlink, and Zip Bomb limits.
        """
        limit_files = cls.MAX_VAULT_FILES if max_files is None else max_files
        limit_file_bytes = cls.MAX_VAULT_FILE_BYTES if max_file_bytes is None else max_file_bytes
        limit_total_bytes = cls.MAX_VAULT_TOTAL_BYTES if max_total_bytes is None else max_total_bytes
        limit_ratio = cls.MAX_VAULT_COMPRESSION_RATIO if max_compression_ratio is None else max_compression_ratio

        with open(vault_filepath, "rb") as f:
            enc_data = f.read()

        zip_bytes = cls.decrypt_bytes(enc_data, password)
        buf = io.BytesIO(zip_bytes)

        os.makedirs(extract_dir, exist_ok=True)
        real_extract_dir = os.path.realpath(extract_dir)

        try:
            zf = zipfile.ZipFile(buf, "r")
        except zipfile.BadZipFile as exc:
            raise SecurityError(f"Vault payload is not a valid ZIP archive: {exc}") from exc

        staging_dir = tempfile.mkdtemp(prefix=".mw_vault_stage_", dir=real_extract_dir)
        try:
            with zf as z:
                infos = z.infolist()
                if len(infos) > limit_files:
                    raise SecurityError(
                        f"Zip bomb protection: archive contains {len(infos)} entries (limit: {limit_files})."
                    )

                # Pre-flight validation: Zip Slip, duplicates, symlinks, declared sizes & optional ratio
                declared_total = 0
                seen_lower: set = set()
                validated_targets: List[Tuple[zipfile.ZipInfo, str, str]] = []
                for info in infos:
                    unix_mode = (info.external_attr >> 16) & 0o170000
                    if unix_mode == 0o120000:
                        raise SecurityError(
                            f"Security violation: symlink entry '{info.filename}' rejected in vault archive."
                        )

                    norm_name = info.filename.replace("\\", "/")
                    if norm_name.startswith("/") or (len(norm_name) >= 2 and norm_name[1] == ":"):
                        raise SecurityError(
                            f"Zip Slip detected: absolute path '{info.filename}' in vault archive."
                        )

                    if not info.is_dir():
                        low_key = norm_name.rstrip("/").lower()
                        if low_key in seen_lower:
                            raise SecurityError(
                                f"Security violation: duplicate/colliding vault archive member '{info.filename}'."
                            )
                        seen_lower.add(low_key)

                    # Validate containment in both staging_dir and final real_extract_dir
                    stage_target = PathSecurity.safe_join(staging_dir, norm_name)
                    final_target = PathSecurity.safe_join(real_extract_dir, norm_name)

                    # Check raw un-resolved path under real_extract_dir for pre-existing symlinks
                    raw_check = real_extract_dir
                    for part in [p for p in norm_name.split("/") if p]:
                        raw_check = os.path.join(raw_check, part)
                        if os.path.islink(raw_check):
                            raise SecurityError(
                                f"Security violation: refusing to overwrite symlink target '{info.filename}'."
                            )

                    if info.file_size > limit_file_bytes:
                        raise SecurityError(
                            f"Zip bomb protection: entry '{info.filename}' exceeds max file size ({limit_file_bytes} bytes)."
                        )
                    declared_total += info.file_size
                    if declared_total > limit_total_bytes:
                        raise SecurityError(
                            f"Zip bomb protection: total uncompressed size exceeds limit ({limit_total_bytes} bytes)."
                        )
                    if (
                        limit_ratio > 0
                        and info.file_size > 1024 * 1024
                        and info.compress_size > 0
                        and (info.file_size / info.compress_size) > limit_ratio
                    ):
                        raise SecurityError(
                            f"Zip bomb protection: suspicious compression ratio on '{info.filename}'."
                        )

                    validated_targets.append((info, stage_target, final_target))

                # Stream-extract into staging directory enforcing real decompressed byte limits
                actual_total = 0
                chunk_size = 65536
                staged_files: List[Tuple[str, str]] = []
                for info, stage_target, final_target in validated_targets:
                    if info.is_dir():
                        os.makedirs(stage_target, exist_ok=True)
                        continue

                    os.makedirs(os.path.dirname(stage_target), exist_ok=True)
                    chunks: List[bytes] = []
                    entry_bytes = 0
                    with z.open(info, "r") as src:
                        while True:
                            chunk = src.read(chunk_size)
                            if not chunk:
                                break
                            entry_bytes += len(chunk)
                            actual_total += len(chunk)
                            if entry_bytes > limit_file_bytes:
                                raise SecurityError(
                                    f"Zip bomb protection: streamed entry '{info.filename}' exceeded {limit_file_bytes} bytes."
                                )
                            if actual_total > limit_total_bytes:
                                raise SecurityError(
                                    f"Zip bomb protection: total streamed size exceeded {limit_total_bytes} bytes."
                                )
                            chunks.append(chunk)
                    payload = b"".join(chunks)
                    atomic_write_bytes(stage_target, payload, mode=0o600)
                    staged_files.append((stage_target, final_target))

                # Promote verified staged files atomically with owner-only 0o600 permissions
                for stage_target, final_target in staged_files:
                    os.makedirs(os.path.dirname(final_target), exist_ok=True)
                    with open(stage_target, "rb") as sfh:
                        atomic_write_bytes(final_target, sfh.read(), mode=0o600)
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)


class IntegrityAuditor:
    """Computes and validates cryptographic checksums for documents and snapshots."""

    @staticmethod
    def file_sha256(filepath: str) -> str:
        hasher = hashlib.sha256()
        with open(filepath, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    @staticmethod
    def text_sha256(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ==============================================================================
# Anti-Scammer Phishing & Deceptive-Link Scanner (100% Offline, Read-Only)
# ==============================================================================

_PHISH_MD_LINK_RE = re.compile(
    r"(?<!\!)\[([^\]\n]+)\]\(\s*(?:<([^>\n]+)>|([^)\n]+?)(?:\s+(?:\"[^\"]*\"|'[^']*'))?)\s*\)"
)
_PHISH_HTML_LINK_RE = re.compile(
    r"<a\b[^>]*?\bhref\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))[^>]*>(.*?)</a>",
    re.IGNORECASE | re.DOTALL,
)
_PHISH_BARE_URL_RE = re.compile(
    r"(?:(?:https?|ftp|file)://[^\s<>\"'()\[\]]+"
    r"|(?:javascript|vbscript|ms-msdt|search-ms)\s*:[^\s<>\"'()\[\]]+"
    r"|data\s*:\s*(?:text/html|application/xhtml\+xml|image/svg\+xml)[^\s<>\"'()\[\]]*)",
    re.IGNORECASE,
)
_PHISH_VISIBLE_DOMAIN_RE = re.compile(
    r"^(?:https?://)?((?:www\.)?[A-Za-z0-9\u0080-\uffff](?:[A-Za-z0-9\u0080-\uffff\-]{0,61}[A-Za-z0-9\u0080-\uffff])?"
    r"(?:\.[A-Za-z0-9\u0080-\uffff\-]{2,63})+)(?:[:/?#].*)?$",
    re.IGNORECASE,
)
_PHISH_CTRL_WS_RE = re.compile(r"[\x00-\x20\x7f]+")
_DANGEROUS_SCHEMES = frozenset({"javascript", "vbscript", "file", "ms-msdt", "search-ms"})
_DANGEROUS_DATA_PREFIXES = ("data:text/html", "data:application/xhtml+xml", "data:image/svg+xml")


def _decode_url_for_inspection(raw_url: str) -> str:
    decoded = str(raw_url or "").strip()
    for _ in range(5):
        unesc = html.unescape(decoded)
        if unesc == decoded:
            break
        decoded = unesc
    return decoded


def _extract_script_family(ch: str) -> Optional[str]:
    if not ch.isalpha():
        return None
    if "a" <= ch.lower() <= "z":
        return "LATIN"
    name = unicodedata.name(ch, "")
    for family in ("LATIN", "CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE", "HEBREW", "ARABIC", "CJK"):
        if family in name:
            return family
    return "OTHER"


def _detect_host_homograph(host: str) -> Optional[Tuple[str, str]]:
    """Detect Punycode (`xn--`) or mixed-script Latin+Cyrillic/Greek homographs in a hostname."""
    if not host:
        return None
    low_host = host.strip().lower().rstrip(".")
    labels = [lbl for lbl in low_host.split(".") if lbl]
    if any(lbl.startswith("xn--") for lbl in labels):
        return (
            "punycode_homograph",
            f"Punycode internationalized domain ({low_host!r}) may spoof a trusted domain via IDN homographs.",
        )

    scripts_all = set()
    for lbl in labels:
        lbl_scripts = set()
        for ch in lbl:
            fam = _extract_script_family(ch)
            if fam:
                lbl_scripts.add(fam)
                scripts_all.add(fam)
        if "LATIN" in lbl_scripts and (lbl_scripts & {"CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE"}):
            mixed = ", ".join(sorted(lbl_scripts))
            return (
                "mixed_script_homograph",
                f"Mixed-script homograph label detected ({mixed}) in host {low_host!r}.",
            )
    if "LATIN" in scripts_all and (scripts_all & {"CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE"}):
        mixed = ", ".join(sorted(scripts_all))
        return (
            "mixed_script_homograph",
            f"Mixed-script homograph domain detected ({mixed}) in host {low_host!r}.",
        )
    return None


def _is_ip_literal_host(host: str) -> bool:
    """Return True for IPv4 dotted, IPv6 bracketed, integer/hex/octal obfuscated IP literals."""
    if not host:
        return False
    h = host.strip().strip("[]").lower()
    if not h:
        return False
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        is_std_ip = False
    if is_std_ip:
        return True
    # Pure integer IPv4 (e.g., 2130706433) or hex IPv4 (e.g., 0x7f000001)
    if re.fullmatch(r"0x[0-9a-f]+", h) or re.fullmatch(r"\d{7,10}", h):
        return True
    # Octal / mixed-radix dotted quads (e.g., 0177.0.0.1 or 0x7f.0.0.1)
    parts = h.split(".")
    if len(parts) == 4 and all(re.fullmatch(r"(?:0x[0-9a-f]+|0[0-7]+|\d+)", p) for p in parts):
        return True
    return False


def _normalize_host(raw_host: str) -> str:
    h = str(raw_host or "").strip().lower().rstrip(".")
    if h.startswith("www."):
        h = h[4:]
    return h


def _extract_host_and_userinfo(url: str) -> Tuple[str, str, str]:
    """Return `(scheme, userinfo, host)` from a URL safely without crashing on malformed brackets."""
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return ("", "", "")
    scheme = (parsed.scheme or "").lower()
    netloc = parsed.netloc or ""
    userinfo = ""
    hostport = netloc
    if "@" in netloc:
        userinfo, hostport = netloc.rsplit("@", 1)
    if hostport.startswith("["):
        end_br = hostport.find("]")
        host = hostport[1:end_br] if end_br != -1 else hostport
    else:
        host = hostport.split(":", 1)[0]
    return scheme, userinfo, host


def scan_phishing_and_scam_links(text: str) -> List[Dict[str, Any]]:
    """
    Strictly offline, read-only anti-scammer phishing and deceptive-link scanner.

    Inspects Markdown links (`[visible](target)`), HTML anchors (`<a href="...">`),
    and bare URLs for:
      1. `mismatched_visible_url`: Visible URL/domain differs from actual destination host
         (e.g. `[https://bank.co.za](https://scam.xyz)`).
      2. `punycode_homograph` / `mixed_script_homograph`: Punycode (`xn--`) or mixed
         Latin+Cyrillic/Greek lookalike hostnames.
      3. `credential_stuffed_url`: `@` userinfo spoofing (`https://trusted.org@evil.tld`).
      4. `ip_literal_url`: Direct IPv4/IPv6/hex/octal/integer IP links.
      5. `dangerous_scheme`: `javascript:`, `vbscript:`, `data:text/html`, `file://`,
         `ms-msdt:`, `search-ms:` (including HTML-entity / whitespace-smuggled forms).
    """
    if not text:
        return []

    findings: List[Dict[str, Any]] = []
    seen_keys: set = set()

    def _add(
        *,
        category: str,
        severity: str,
        line: int,
        url: str,
        visible_text: str,
        reason: str,
        recommendation: str,
    ) -> None:
        dedup = (category, line, url.strip().lower(), visible_text.strip().lower())
        if dedup in seen_keys:
            return
        seen_keys.add(dedup)
        findings.append({
            "category": category,
            "severity": severity,
            "line": line,
            "url": url,
            "visible_text": visible_text,
            "reason": reason,
            "recommendation": recommendation,
        })

    def _inspect_candidate(target_raw: str, visible_raw: str, line_no: int) -> None:
        target = str(target_raw or "").strip()
        visible = str(visible_raw or "").strip()
        if not target:
            return

        decoded = _decode_url_for_inspection(target)
        compact = _PHISH_CTRL_WS_RE.sub("", decoded)
        compact_low = compact.lower()

        # 1. Dangerous schemes (javascript:, vbscript:, data:text/html, file://, ms-msdt:, search-ms:)
        prefix = re.split(r"[/?#]", compact_low, maxsplit=1)[0]
        if ":" in prefix:
            scheme = prefix.split(":", 1)[0]
            if scheme in _DANGEROUS_SCHEMES:
                _add(
                    category="dangerous_scheme",
                    severity="CRITICAL",
                    line=line_no,
                    url=target,
                    visible_text=visible,
                    reason=f"Dangerous executable/local URL scheme `{scheme}:` detected.",
                    recommendation=f"Remove `{scheme}:` link; allow only verified `https://` or `mailto:` URLs.",
                )
                return
            if any(compact_low.startswith(dp) for dp in _DANGEROUS_DATA_PREFIXES):
                _add(
                    category="dangerous_scheme",
                    severity="CRITICAL",
                    line=line_no,
                    url=target,
                    visible_text=visible,
                    reason="Dangerous active `data:` HTML/SVG URI detected.",
                    recommendation="Remove active `data:` URI; active HTML/SVG payloads can execute scripts.",
                )
                return

        scheme, userinfo, host = _extract_host_and_userinfo(decoded)
        if not scheme and decoded.startswith("//"):
            scheme, userinfo, host = _extract_host_and_userinfo("https:" + decoded)

        # 2. Credential-stuffed URL (`https://trusted.org@evil.tld`)
        if scheme in ("http", "https", "ftp") and userinfo:
            _add(
                category="credential_stuffed_url",
                severity="HIGH",
                line=line_no,
                url=target,
                visible_text=visible,
                reason=(
                    f"Credential-stuffed URL authority (`{userinfo}@...`) disguises the true "
                    f"destination host {host!r}."
                ),
                recommendation="Remove embedded userinfo before `@` and verify the true destination domain.",
            )

        # 3. IP-literal link
        if host and _is_ip_literal_host(host):
            _add(
                category="ip_literal_url",
                severity="HIGH",
                line=line_no,
                url=target,
                visible_text=visible,
                reason=f"Direct IP-literal URL target ({host!r}) bypasses readable domain verification.",
                recommendation="Verify authenticity and prefer an official HTTPS domain name.",
            )

        # 4. Punycode (`xn--`) or mixed-script homograph domain
        if host:
            homo = _detect_host_homograph(host)
            if homo is not None:
                h_cat, h_reason = homo
                _add(
                    category=h_cat,
                    severity="HIGH",
                    line=line_no,
                    url=target,
                    visible_text=visible,
                    reason=h_reason,
                    recommendation="Inspect domain spelling character-by-character; homograph domains are a common phishing vector.",
                )

        # 5. Mismatched visible URL vs actual target URL
        if visible and host:
            vis_clean = re.sub(r"<[^>]+>", "", visible).strip().strip("<>()[]\"'")
            m_vis = _PHISH_VISIBLE_DOMAIN_RE.match(vis_clean)
            if m_vis:
                vis_host = _normalize_host(m_vis.group(1))
                tgt_host = _normalize_host(host)
                if vis_host and tgt_host and vis_host != tgt_host:
                    # Also verify it isn't merely a direct subdomain of the exact visible domain?
                    # Actually bank.co.za -> scam.xyz (or bank.co.za -> bank.co.za.evil.tld) MUST be flagged!
                    if not tgt_host.endswith("." + vis_host):
                        _add(
                            category="mismatched_visible_url",
                            severity="HIGH",
                            line=line_no,
                            url=target,
                            visible_text=visible,
                            reason=(
                                f"Deceptive link mismatch: visible text claims {vis_host!r}, "
                                f"but destination navigates to {tgt_host!r}."
                            ),
                            recommendation="Do not trust or publish mismatched links; make visible text match the verified target domain.",
                        )

    lines = text.splitlines()
    for line_no, line in enumerate(lines, start=1):
        consumed_spans: List[Tuple[int, int]] = []

        # Markdown links: [visible](target)
        for m in _PHISH_MD_LINK_RE.finditer(line):
            vis_txt = m.group(1) or ""
            tgt_url = m.group(2) or m.group(3) or ""
            consumed_spans.append((m.start(), m.end()))
            _inspect_candidate(tgt_url, vis_txt, line_no)

        # HTML anchors: <a href="target">visible</a>
        for m in _PHISH_HTML_LINK_RE.finditer(line):
            tgt_url = m.group(1) if m.group(1) is not None else (
                m.group(2) if m.group(2) is not None else (m.group(3) or "")
            )
            vis_txt = m.group(4) or ""
            consumed_spans.append((m.start(), m.end()))
            _inspect_candidate(tgt_url, vis_txt, line_no)

        # Bare URLs & bare dangerous schemes outside already-inspected link spans
        for m in _PHISH_BARE_URL_RE.finditer(line):
            ms, me = m.start(), m.end()
            if any(cs <= ms and me <= ce for cs, ce in consumed_spans):
                continue
            raw_u = m.group(0).rstrip(".,;:!?")
            _inspect_candidate(raw_u, "", line_no)

    return findings
