"""
Multi-Writer — Security, Sanitization, Path Containment & Vault Crypto
======================================================================
Module:       multi_writer.core.security
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (optional `cryptography` for AES-256-GCM vaults)

Purpose:
    Centralizes Multi-Writer's defensive security boundaries: strict allowlist
    HTML sanitization (`HTMLSanitizer`), symlink-aware path traversal prevention
    (`PathSecurity`), offline encrypted `.mwvault` archiving with Zip Slip and
    Zip Bomb defenses (`VaultEncryption`), and SHA-256 integrity hashing
    (`IntegrityAuditor`).

Key Invariants & Design Notes:
    - HTML sanitization parses DOM tokens via `HTMLParser` (never fragile regex
      stripping), drops dangerous subtrees (`script`, `svg`, `iframe`, etc.),
      recursively decodes HTML entities before URL scheme checks, and auto-adds
      `rel="noopener noreferrer"` on `_blank` links.
    - `PathSecurity.safe_join()` resolves symlinks with `os.path.realpath()`
      and compares via `os.path.commonpath()` to block sibling-prefix tricks,
      cross-drive escapes, NUL bytes, and Windows reserved device filenames.
    - `VaultEncryption` uses 600,000-iteration PBKDF2-HMAC-SHA256 + AES-256-GCM
      with header AAD binding (or Encrypt-then-MAC HMAC-CTR fallback using
      domain-separated keys and constant-time MAC verification), atomic `0o600`
      vault writes, and streaming byte-limit enforcement during ZIP extraction.
"""

import os
import re
import io
import html
import hashlib
import hmac
import zipfile
from html.parser import HTMLParser
from typing import Optional, Dict, Any, List, Tuple

from .recovery import atomic_write_bytes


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

    @classmethod
    def is_enabled(cls) -> bool:
        return bool(cls._locked)

    @classmethod
    def set_enabled(cls, locked: bool) -> bool:
        cls._locked = bool(locked)
        return cls._locked

    @classmethod
    def assert_network_allowed(cls, operation: str = "external network request") -> None:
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

        # Automatically harden target="_blank" links against reverse tabnabbing
        if tag == 'a' and has_target_blank and not has_rel:
            cleaned.append(('rel', 'noopener noreferrer'))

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
        for part in paths:
            if "\x00" in str(part):
                raise SecurityError("NUL byte detected in path component.")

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
        Strips directory components and dangerous characters from a filename.
        Maps empty strings, '.', '..', dot-only names, and control-only names to 'untitled'.
        """
        if not filename:
            return "untitled"
        normalized = str(filename).replace("\\", "/")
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

        # Neutralize Windows reserved device names (e.g. CON, NUL.txt)
        stem = clean.split(".", 1)[0].upper()
        if stem in cls._WINDOWS_RESERVED_NAMES:
            clean = f"_{clean}"

        return clean


class VaultEncryption:
    """AES-256-GCM / PBKDF2-HMAC-SHA256 Project Vault Encryption for offline privacy."""

    ITERATIONS = 600_000
    LEGACY_ITERATIONS = 300_000

    # Zip Bomb / Archive Extraction Safety Limits
    MAX_VAULT_FILES = 10_000
    MAX_VAULT_FILE_BYTES = 100 * 1024 * 1024     # 100 MB per single extracted file
    MAX_VAULT_TOTAL_BYTES = 500 * 1024 * 1024    # 500 MB total uncompressed vault size
    MAX_VAULT_COMPRESSION_RATIO = 100.0          # Guard against highly compressed zip bombs (>1MB entries)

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
        """Archives a Multi-Writer project directory (skipping escaping symlinks) into an encrypted .mwvault file."""
        real_root = os.path.realpath(project_dir)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for root, dirs, files in os.walk(real_root, followlinks=False):
                # Prune symlinked directories to prevent escaping project_dir
                dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
                for f in files:
                    full_p = os.path.join(root, f)
                    if os.path.islink(full_p):
                        continue
                    rel_p = os.path.relpath(full_p, real_root)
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
        Decrypts a .mwvault file and safely extracts the project directory with strict
        Zip Slip, zip symlink, and Zip Bomb limits.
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
            raise SecurityError(f"Vault payload is not a valid ZIP archive: {exc}")

        with zf as z:
            infos = z.infolist()
            if len(infos) > limit_files:
                raise SecurityError(
                    f"Zip bomb protection: archive contains {len(infos)} entries (limit: {limit_files})."
                )

            # Pre-flight validation: Zip Slip, symlinks, declared sizes & compression ratios
            declared_total = 0
            validated_targets: List[Tuple[zipfile.ZipInfo, str]] = []
            for info in infos:
                # Reject Unix symlinks stored inside zip (POSIX S_IFLNK = 0o120000 in upper 16 bits)
                unix_mode = (info.external_attr >> 16) & 0o170000
                if unix_mode == 0o120000:
                    raise SecurityError(f"Security violation: symlink entry '{info.filename}' rejected in vault archive.")

                # Validate path containment (blocks .., absolute paths, drive prefixes, NUL bytes)
                if info.filename.startswith(("/", "\\")) or (len(info.filename) >= 2 and info.filename[1] == ":"):
                    raise SecurityError(f"Zip Slip detected: absolute path '{info.filename}' in vault archive.")
                target_path = PathSecurity.safe_join(real_extract_dir, info.filename)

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

                validated_targets.append((info, target_path))

            # Stream-extract while enforcing real uncompressed byte counts (never trusting headers alone)
            actual_total = 0
            chunk_size = 65536
            for info, target_path in validated_targets:
                if info.is_dir():
                    os.makedirs(target_path, exist_ok=True)
                    continue

                parent = os.path.dirname(target_path)
                os.makedirs(parent, exist_ok=True)
                # Re-verify realpath after creating parent directories
                PathSecurity.safe_join(real_extract_dir, os.path.relpath(target_path, real_extract_dir))

                entry_bytes = 0
                with z.open(info, "r") as src, open(target_path, "wb") as dst:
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
                        dst.write(chunk)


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
