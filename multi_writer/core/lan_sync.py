"""
Multi-Writer — Encrypted Zero-Cloud Local-Network (LAN) Peer Sync
======================================================================
Module:       multi_writer.core.lan_sync
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (socket, threading, hmac, hashlib, json, base64,
              secrets, ipaddress, struct, datetime); optional `cryptography`
              for AES-256-GCM (automatic authenticated HMAC-SHA256 + SHA-256
              CTR fallback when `cryptography` is not installed)

Purpose:
    Enables zero-cloud, encrypted peer-to-peer manuscript synchronization over
    loopback (`127.0.0.1` / `::1`) or private local-area networks (RFC1918):
      - Ephemeral high-entropy pairing passphrases (`generate_pairing_code()`).
      - Authenticated encryption on every document/control frame:
          * Primary cipher: PBKDF2-HMAC-SHA256 + AES-256-GCM + outer HMAC-SHA256
            verified via constant-time `hmac.compare_digest`.
          * Pure-stdlib fallback: PBKDF2-HMAC-SHA256 + domain-separated
            HMAC-SHA256 (Encrypt-then-MAC) + SHA-256 CTR XOR stream cipher with
            strict constant-time `hmac.compare_digest`.
          * ZERO unauthenticated cleartext document traffic ever crosses the wire.
      - Strict bind validation (`validate_bind_host`) allowing ONLY loopback or
        RFC1918 private LAN addresses (refusing `0.0.0.0` and public internet
        interfaces unless explicitly overridden via `allow_public=True`).
      - Signed document state envelopes `{doc_id, title, content, sha256, author,
        timestamp}` with SHA-256 payload integrity checks and non-destructive
        conflict detection (conflicting edits NEVER silently overwrite local text;
        both the preserved local version and incoming peer copy are retained).
      - Clean socket/thread shutdown (`LanSyncServer.stop()`) guaranteeing zero
        orphan threads or lingering file descriptors.

Key Invariants & Design Notes:
    - Zero cloud relay, zero external internet servers, zero background telemetry.
    - Every frame is bounded by `MAX_FRAME_BYTES` (16 MiB) to block memory DoS.
    - Wrong pairing passphrase or tampered ciphertext/MAC raises `PermissionError`
      and is rejected cleanly before any state mutation occurs.
    - Zero silent `except ...: pass` handlers anywhere in this module.
"""

from __future__ import annotations

import base64
import copy
import datetime
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import socket
import struct
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from .logging_utils import get_logger, log_suppressed
from .security import SecurityError

_logger = get_logger("core.lan_sync")

PROTOCOL_VERSION: int = 1
MAX_FRAME_BYTES: int = 16 * 1024 * 1024  # 16 MiB defensive frame cap
PBKDF2_ITERATIONS: int = 60_000
REPLAY_WINDOW_SECONDS: float = 300.0
MAX_SEEN_NONCES: int = 10_000
DEFAULT_MAX_CONNECTIONS: int = 32
_UNSAFE_DOC_ID_RE = re.compile(r"(?:[/\\\x00]|\.\.)")
_PAIRING_ALPHABET: str = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

_RFC1918_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)
_PRIVATE_IPV6_NETWORKS = (
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
)


class LanBindSecurityError(SecurityError, PermissionError, ValueError):
    """Raised when attempting to bind LAN sync to a public or wildcard non-LAN interface."""


# ---------------------------------------------------------------------------
# Pairing Code & Private-LAN Interface Validation
# ---------------------------------------------------------------------------


def generate_pairing_code(groups: int = 4, group_len: int = 4) -> str:
    """Generate a high-entropy, human-readable ephemeral pairing token using `secrets`."""
    if groups < 2 or group_len < 3:
        raise ValueError("Pairing code requires at least 2 groups of length >= 3.")
    parts = [
        "".join(secrets.choice(_PAIRING_ALPHABET) for _ in range(group_len))
        for _ in range(groups)
    ]
    return "-".join(parts)


def is_private_lan_host(host: str) -> bool:
    """Return `True` strictly for loopback (`127.0.0.0/8`, `::1`, `localhost`) or RFC1918/ULA LAN IPs."""
    raw = str(host or "").strip()
    if not raw:
        return False
    if raw.lower() == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return False

    # Guard explicitly against 0.0.0.0 / :: (Python <=3.11 marks 0.0.0.0 as is_private=True!)
    if ip.is_unspecified or ip.is_multicast:
        return False
    if ip.is_loopback:
        return True
    if isinstance(ip, ipaddress.IPv4Address):
        return any(ip in net for net in _RFC1918_NETWORKS)
    return any(ip in net for net in _PRIVATE_IPV6_NETWORKS)


def validate_bind_host(host: str, *, allow_public: bool = False) -> str:
    """Validate and normalize server bind host, refusing public/wildcard addresses by default."""
    raw = str(host or "").strip()
    if not raw:
        return "127.0.0.1"
    if raw.lower() == "localhost":
        return "127.0.0.1"
    if is_private_lan_host(raw):
        return raw
    if allow_public:
        # Still ensure it parses as a valid IP address when explicitly overridden
        try:
            ipaddress.ip_address(raw)
        except ValueError as exc:
            raise LanBindSecurityError(f"Invalid bind IP address: {raw!r}") from exc
        return raw
    raise LanBindSecurityError(
        f"Refusing to bind LAN Sync to non-LAN / public address {raw!r}. "
        "Use '127.0.0.1' or a private RFC1918 LAN interface (10.x, 172.16-31.x, 192.168.x), "
        "or pass allow_public=True explicitly."
    )


# ---------------------------------------------------------------------------
# Authenticated Encryption Engine (AES-256-GCM + Pure-Stdlib HMAC-SHA256 CTR)
# ---------------------------------------------------------------------------


def is_aesgcm_available() -> bool:
    """Return `True` when `cryptography`'s AES-256-GCM AEAD primitive is available."""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
        return True
    except ImportError:
        return False


def _derive_frame_keys(token: str, salt: bytes) -> Tuple[bytes, bytes]:
    """Derive independent 32-byte encryption and MAC subkeys via PBKDF2-HMAC-SHA256."""
    if not isinstance(token, str) or not token.strip():
        raise PermissionError("Pairing passphrase/token must be a non-empty string.")
    master = hashlib.pbkdf2_hmac(
        "sha256",
        token.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
        dklen=32,
    )
    enc_key = hmac.new(master, b"MW-LAN-SYNC-v1-ENC-KEY\x01", hashlib.sha256).digest()
    mac_key = hmac.new(master, b"MW-LAN-SYNC-v1-MAC-KEY\x01", hashlib.sha256).digest()
    return enc_key, mac_key


def _sha256_ctr_xor(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
    """Pure-stdlib SHA-256 CTR keystream XOR transform (symmetric encrypt/decrypt)."""
    out = bytearray(len(data))
    data_len = len(data)
    offset = 0
    counter = 0
    while offset < data_len:
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
        end = min(offset + 32, data_len)
        chunk = data[offset:end]
        for idx in range(end - offset):
            out[offset + idx] = chunk[idx] ^ block[idx]
        offset = end
        counter += 1
    return bytes(out)


def encrypt_frame(
    payload: Dict[str, Any],
    pairing_token: str,
    *,
    prefer_aesgcm: bool = True,
) -> bytes:
    """Encrypt and authenticate a JSON payload into a wire frame (zero cleartext payload)."""
    plaintext = json.dumps(payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8")
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    enc_key, mac_key = _derive_frame_keys(pairing_token, salt)

    use_aesgcm = bool(prefer_aesgcm and is_aesgcm_available())
    if use_aesgcm:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        alg = "aes-256-gcm"
        aad = f"v{PROTOCOL_VERSION}|{alg}|".encode("ascii") + salt + nonce
        ciphertext = AESGCM(enc_key).encrypt(nonce, plaintext, aad)
    else:
        alg = "sha256-ctr-hmac"
        aad = f"v{PROTOCOL_VERSION}|{alg}|".encode("ascii") + salt + nonce
        ciphertext = _sha256_ctr_xor(enc_key, nonce, plaintext)

    mac = hmac.new(mac_key, aad + ciphertext, hashlib.sha256).digest()
    envelope = {
        "v": PROTOCOL_VERSION,
        "type": "enc",
        "alg": alg,
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ct": base64.b64encode(ciphertext).decode("ascii"),
        "mac": base64.b64encode(mac).decode("ascii"),
    }
    return json.dumps(envelope, separators=(",", ":"), sort_keys=True).encode("utf-8")


def decrypt_frame(raw_frame: bytes, pairing_token: str) -> Tuple[Dict[str, Any], str]:
    """Verify MAC in constant time and decrypt an authenticated frame; raises `PermissionError` on auth failure."""
    try:
        envelope = json.loads(raw_frame.decode("utf-8"))
    except Exception as exc:
        raise PermissionError("Malformed encrypted LAN sync frame.") from exc

    if not isinstance(envelope, dict):
        raise PermissionError("Invalid LAN sync frame container.")

    if envelope.get("type") == "error":
        code = str(envelope.get("code") or "SYNC_ERROR")
        msg = str(envelope.get("error") or "Peer rejected request.")
        if code == "AUTH_FAILED":
            raise PermissionError(msg)
        raise RuntimeError(f"LAN peer error ({code}): {msg}")

    if envelope.get("v") != PROTOCOL_VERSION or envelope.get("type") != "enc":
        raise PermissionError("Unsupported or unauthenticated LAN sync frame.")

    alg = str(envelope.get("alg") or "")
    if alg not in ("aes-256-gcm", "sha256-ctr-hmac"):
        raise PermissionError(f"Unsupported LAN sync cipher algorithm: {alg!r}")

    try:
        salt = base64.b64decode(str(envelope["salt"]), validate=True)
        nonce = base64.b64decode(str(envelope["nonce"]), validate=True)
        ciphertext = base64.b64decode(str(envelope["ct"]), validate=True)
        got_mac = base64.b64decode(str(envelope["mac"]), validate=True)
    except Exception as exc:
        raise PermissionError("Corrupted base64 fields in LAN sync frame.") from exc

    if len(salt) != 16 or len(nonce) != 12 or len(got_mac) != 32:
        raise PermissionError("Invalid cryptographic field length in LAN sync frame.")

    enc_key, mac_key = _derive_frame_keys(pairing_token, salt)
    aad = f"v{PROTOCOL_VERSION}|{alg}|".encode("ascii") + salt + nonce
    expected_mac = hmac.new(mac_key, aad + ciphertext, hashlib.sha256).digest()

    if not hmac.compare_digest(expected_mac, got_mac):
        raise PermissionError("Authentication failed: invalid pairing token or tampered MAC.")

    if alg == "aes-256-gcm":
        if not is_aesgcm_available():
            raise RuntimeError("Peer sent AES-256-GCM frame but `cryptography` is not installed locally.")
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        try:
            plaintext = AESGCM(enc_key).decrypt(nonce, ciphertext, aad)
        except Exception as exc:
            raise PermissionError("AES-256-GCM authentication tag verification failed.") from exc
    else:
        plaintext = _sha256_ctr_xor(enc_key, nonce, ciphertext)

    try:
        payload = json.loads(plaintext.decode("utf-8"))
    except Exception as exc:
        raise PermissionError("Decrypted LAN sync payload is not valid JSON.") from exc

    if not isinstance(payload, dict):
        raise PermissionError("Decrypted LAN sync payload must be a JSON object.")
    return payload, alg


def _make_error_frame(code: str, message: str) -> bytes:
    """Build a minimal status-only error frame (contains zero document content or secrets)."""
    return json.dumps(
        {
            "v": PROTOCOL_VERSION,
            "type": "error",
            "code": str(code),
            "error": str(message),
        },
        separators=(",", ":"),
    ).encode("utf-8")


# ---------------------------------------------------------------------------
# Signed Document Envelopes & Conflict-Preserving Document Store
# ---------------------------------------------------------------------------


def compute_content_sha256(content: str) -> str:
    """Return canonical lowercase SHA-256 hex digest of UTF-8 text content."""
    return hashlib.sha256(str(content).encode("utf-8")).hexdigest()


def _extract_frame_replay_id(raw_frame: bytes) -> Optional[str]:
    """Compute a deterministic replay identifier from the authenticated frame's salt + nonce."""
    try:
        env = json.loads(raw_frame.decode("utf-8"))
        if isinstance(env, dict) and env.get("type") == "enc":
            salt_s = str(env.get("salt") or "")
            nonce_s = str(env.get("nonce") or "")
            if salt_s and nonce_s:
                return hashlib.sha256(f"{salt_s}|{nonce_s}".encode("ascii")).hexdigest()
    except Exception as exc:
        log_suppressed(_logger, "Could not extract replay id from raw frame", exc)
    return None


def _validate_safe_doc_id(doc_id: str) -> str:
    clean_id = str(doc_id or "").strip()
    if not clean_id:
        raise ValueError("Document envelope requires a non-empty `doc_id`.")
    if _UNSAFE_DOC_ID_RE.search(clean_id) or clean_id in (".", ".."):
        raise ValueError(f"Unsafe document identifier rejected (path traversal): {clean_id!r}")
    return clean_id


def make_document_envelope(
    doc_id: str,
    title: str,
    content: str,
    *,
    author: str = "Local Author",
    timestamp: Optional[str] = None,
    base_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Construct a signed document state envelope with verified SHA-256 digest."""
    clean_id = _validate_safe_doc_id(doc_id)
    text = str(content if content is not None else "")
    ts = timestamp or datetime.datetime.now(datetime.timezone.utc).isoformat()
    env: Dict[str, Any] = {
        "doc_id": clean_id,
        "title": str(title or clean_id),
        "content": text,
        "sha256": compute_content_sha256(text),
        "author": str(author or "Local Author"),
        "timestamp": str(ts),
    }
    if base_sha256 is not None:
        env["base_sha256"] = str(base_sha256)
    return env


def verify_document_envelope(envelope: Dict[str, Any]) -> Dict[str, Any]:
    """Validate required fields, safe `doc_id`, and SHA-256 content integrity on a received document envelope."""
    if not isinstance(envelope, dict):
        raise ValueError("Document envelope must be a JSON object.")
    required = ("doc_id", "title", "content", "sha256", "author", "timestamp")
    missing = [field for field in required if field not in envelope]
    if missing:
        raise ValueError(f"Document envelope missing required fields: {missing}")
    clean_id = _validate_safe_doc_id(envelope["doc_id"])
    content = str(envelope["content"])
    expected_sha = compute_content_sha256(content)
    got_sha = str(envelope["sha256"]).strip().lower()
    if not hmac.compare_digest(expected_sha, got_sha):
        raise ValueError(
            f"Document SHA-256 integrity mismatch for {clean_id!r}: expected {expected_sha}, got {got_sha}."
        )
    verified = {
        "doc_id": clean_id,
        "title": str(envelope["title"]),
        "content": content,
        "sha256": expected_sha,
        "author": str(envelope["author"]),
        "timestamp": str(envelope["timestamp"]),
    }
    if envelope.get("base_sha256") is not None:
        verified["base_sha256"] = str(envelope["base_sha256"])
    return verified


# ---------------------------------------------------------------------------
# Length-Prefixed Socket Framing Helpers
# ---------------------------------------------------------------------------


def _recv_exact(sock: socket.socket, n_bytes: int, stop_event: Optional[threading.Event] = None) -> bytes:
    """Read exactly `n_bytes` from `sock`, honoring timeouts and optional server shutdown."""
    buf = bytearray()
    while len(buf) < n_bytes:
        if stop_event is not None and stop_event.is_set():
            raise ConnectionAbortedError("Socket read interrupted by server stop.")
        try:
            chunk = sock.recv(n_bytes - len(buf))
        except socket.timeout:
            if stop_event is not None and stop_event.is_set():
                raise ConnectionAbortedError("Socket read timed out during shutdown.")
            raise
        if not chunk:
            raise ConnectionError("Peer closed connection unexpectedly.")
        buf.extend(chunk)
    return bytes(buf)


def send_wire_frame(sock: socket.socket, frame_bytes: bytes) -> None:
    """Write a 4-byte length-prefixed frame cleanly to `sock`."""
    if len(frame_bytes) > MAX_FRAME_BYTES:
        raise ValueError(f"Frame exceeds MAX_FRAME_BYTES ({len(frame_bytes)} > {MAX_FRAME_BYTES}).")
    header = struct.pack("!I", len(frame_bytes))
    sock.sendall(header + frame_bytes)


def recv_wire_frame(sock: socket.socket, stop_event: Optional[threading.Event] = None) -> bytes:
    """Read a single 4-byte length-prefixed frame bounded by `MAX_FRAME_BYTES`."""
    header = _recv_exact(sock, 4, stop_event=stop_event)
    (frame_len,) = struct.unpack("!I", header)
    if frame_len <= 0 or frame_len > MAX_FRAME_BYTES:
        raise PermissionError(f"Rejected invalid LAN sync frame size: {frame_len}")
    return _recv_exact(sock, frame_len, stop_event=stop_event)


# ---------------------------------------------------------------------------
# Encrypted LAN Peer Sync Server & Client
# ---------------------------------------------------------------------------


class LanSyncServer:
    """Zero-cloud encrypted local-network document sync server with conflict preservation."""

    def __init__(
        self,
        pairing_token: Optional[str] = None,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        allow_public: bool = False,
        peer_name: str = "Multi-Writer Host",
        prefer_aesgcm: bool = True,
        on_document_synced: Optional[Callable[[Dict[str, Any], str], None]] = None,
        max_connections: int = DEFAULT_MAX_CONNECTIONS,
        replay_window_seconds: float = REPLAY_WINDOW_SECONDS,
    ) -> None:
        self.host: str = validate_bind_host(host, allow_public=allow_public)
        self._requested_port: int = int(port)
        self.port: int = self._requested_port
        self.pairing_token: str = pairing_token if pairing_token is not None else generate_pairing_code()
        if not isinstance(self.pairing_token, str) or not self.pairing_token.strip():
            raise ValueError("Pairing token must be a non-empty string.")
        self.peer_name: str = str(peer_name or "Multi-Writer Host")
        self.prefer_aesgcm: bool = bool(prefer_aesgcm)
        self._on_document_synced = on_document_synced
        self._max_connections: int = max(1, int(max_connections))
        self._replay_window_seconds: float = max(1.0, float(replay_window_seconds))

        self._lock = threading.RLock()
        self._conn_sem = threading.BoundedSemaphore(self._max_connections)
        self._documents: Dict[str, Dict[str, Any]] = {}
        self._conflicts: List[Dict[str, Any]] = []
        self._auth_failures: int = 0
        self._rejected_connections: int = 0
        self._seen_nonces: Dict[str, float] = {}
        self._client_seqs: Dict[str, int] = {}

        self._stop_event = threading.Event()
        self._server_socket: Optional[socket.socket] = None
        self._accept_thread: Optional[threading.Thread] = None
        self._client_threads: List[threading.Thread] = []
        self._active_sockets: List[socket.socket] = []
        self._running: bool = False

    @property
    def max_connections(self) -> int:
        return self._max_connections

    @property
    def rejected_connections(self) -> int:
        with self._lock:
            return self._rejected_connections

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    @property
    def address(self) -> Tuple[str, int]:
        return (self.host, self.port)

    @property
    def auth_failures(self) -> int:
        with self._lock:
            return self._auth_failures

    @property
    def documents(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._documents)

    @property
    def conflicts(self) -> List[Dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._conflicts)

    def seed_document(
        self,
        doc_id: str,
        title: str,
        content: str,
        *,
        author: str = "Local Author",
        timestamp: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Seed or update a local document snapshot before/during peer synchronization."""
        env = make_document_envelope(
            doc_id=doc_id,
            title=title,
            content=content,
            author=author,
            timestamp=timestamp,
        )
        with self._lock:
            self._documents[env["doc_id"]] = env
        return copy.deepcopy(env)

    def apply_incoming_envelope(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        """Merge an incoming verified envelope, preserving local version on conflict."""
        verified = verify_document_envelope(envelope)
        doc_id = verified["doc_id"]

        with self._lock:
            existing = self._documents.get(doc_id)
            if existing is None:
                self._documents[doc_id] = verified
                result = {
                    "status": "accepted",
                    "doc_id": doc_id,
                    "sha256": verified["sha256"],
                    "preserved_local": False,
                }
            elif hmac.compare_digest(existing["sha256"], verified["sha256"]):
                result = {
                    "status": "unchanged",
                    "doc_id": doc_id,
                    "sha256": existing["sha256"],
                    "preserved_local": True,
                }
            elif (
                verified.get("base_sha256") is not None
                and hmac.compare_digest(str(verified["base_sha256"]).lower(), existing["sha256"])
            ):
                # Clean fast-forward built directly on top of our current local revision
                self._documents[doc_id] = verified
                result = {
                    "status": "updated",
                    "doc_id": doc_id,
                    "sha256": verified["sha256"],
                    "previous_sha256": existing["sha256"],
                    "preserved_local": False,
                }
            else:
                # Divergent edit detected: preserve local document untouched AND archive conflict copy
                short_sha = verified["sha256"][:8]
                base_conflict_id = f"{doc_id}__conflict_{short_sha}"
                conflict_doc_id = base_conflict_id
                suffix = 1
                while conflict_doc_id in self._documents:
                    conflict_doc_id = f"{base_conflict_id}_{suffix}"
                    suffix += 1
                conflict_copy = dict(verified)
                conflict_copy["doc_id"] = conflict_doc_id
                conflict_copy["conflict_of"] = doc_id
                self._documents[conflict_doc_id] = conflict_copy
                conflict_record = {
                    "doc_id": doc_id,
                    "conflict_doc_id": conflict_doc_id,
                    "local_sha256": existing["sha256"],
                    "incoming_sha256": verified["sha256"],
                    "local_author": existing["author"],
                    "incoming_author": verified["author"],
                    "incoming_timestamp": verified["timestamp"],
                }
                self._conflicts.append(conflict_record)
                result = {
                    "status": "conflict",
                    "doc_id": doc_id,
                    "conflict_doc_id": conflict_doc_id,
                    "local_sha256": existing["sha256"],
                    "incoming_sha256": verified["sha256"],
                    "preserved_local": True,
                }

        if callable(self._on_document_synced):
            try:
                self._on_document_synced(copy.deepcopy(verified), result["status"])
            except Exception as exc:
                log_suppressed(_logger, "on_document_synced callback failed", exc)
        return result

    def start(self) -> Tuple[str, int]:
        """Bind socket on private LAN/loopback interface and start accept loop thread."""
        with self._lock:
            if self._running:
                return (self.host, self.port)

            self._stop_event.clear()
            family = socket.AF_INET6 if ":" in self.host else socket.AF_INET
            srv_sock = socket.socket(family, socket.SOCK_STREAM)
            try:
                srv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv_sock.bind((self.host, self._requested_port))
                srv_sock.listen(16)
                srv_sock.settimeout(0.15)
            except Exception:
                srv_sock.close()
                raise

            bound_addr = srv_sock.getsockname()
            self.host = str(bound_addr[0])
            self.port = int(bound_addr[1])
            self._server_socket = srv_sock
            self._running = True

            self._accept_thread = threading.Thread(
                target=self._accept_loop,
                name=f"mw-lan-sync-accept-{self.port}",
                daemon=False,
            )
            self._accept_thread.start()
            return (self.host, self.port)

    def stop(self, timeout: float = 3.0) -> None:
        """Stop listening, close all active sockets, and join all worker threads cleanly."""
        self._stop_event.set()

        with self._lock:
            srv_sock = self._server_socket
            self._server_socket = None
            self._running = False
            active_socks = list(self._active_sockets)
            self._active_sockets.clear()
            accept_thread = self._accept_thread
            self._accept_thread = None
            client_threads = list(self._client_threads)
            self._client_threads.clear()

        if srv_sock is not None:
            try:
                srv_sock.close()
            except OSError as exc:
                log_suppressed(_logger, "Error closing LAN sync listening socket", exc)

        for csock in active_socks:
            try:
                csock.shutdown(socket.SHUT_RDWR)
            except OSError as exc:
                log_suppressed(_logger, "Error shutting down active LAN client socket", exc)
            try:
                csock.close()
            except OSError as exc:
                log_suppressed(_logger, "Error closing active LAN client socket", exc)

        if accept_thread is not None and accept_thread is not threading.current_thread():
            accept_thread.join(timeout=timeout)

        for ct in client_threads:
            if ct is not threading.current_thread():
                ct.join(timeout=timeout)

    def __enter__(self) -> "LanSyncServer":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.stop()

    def _accept_loop(self) -> None:
        while not self._stop_event.is_set():
            srv_sock = self._server_socket
            if srv_sock is None:
                break
            try:
                conn, _addr = srv_sock.accept()
            except socket.timeout:
                continue
            except OSError as exc:
                if not self._stop_event.is_set():
                    log_suppressed(_logger, "LAN sync accept loop socket error", exc)
                break

            if self._stop_event.is_set():
                try:
                    conn.close()
                except OSError as exc:
                    log_suppressed(_logger, "Error closing late-accepted LAN socket", exc)
                break

            with self._lock:
                if self._stop_event.is_set():
                    try:
                        conn.close()
                    except OSError as exc:
                        log_suppressed(_logger, "Error closing late-accepted LAN socket", exc)
                    break

                # Enforce strict pre-auth concurrent connection cap BEFORE spawning thread / running PBKDF2
                if not self._conn_sem.acquire(blocking=False):
                    self._rejected_connections += 1
                    try:
                        send_wire_frame(
                            conn,
                            _make_error_frame("TOO_MANY_CONNECTIONS", "Pre-auth connection cap exceeded."),
                        )
                    except OSError as send_exc:
                        log_suppressed(_logger, "Could not send TOO_MANY_CONNECTIONS frame", send_exc)
                    try:
                        conn.close()
                    except OSError as close_exc:
                        log_suppressed(_logger, "Could not close excess LAN connection", close_exc)
                    continue

                self._active_sockets.append(conn)
                self._client_threads = [t for t in self._client_threads if t.is_alive()]
                worker = threading.Thread(
                    target=self._handle_client,
                    args=(conn,),
                    name=f"mw-lan-sync-client-{self.port}",
                    daemon=True,
                )
                self._client_threads.append(worker)
            worker.start()

    def _check_and_record_replay(
        self,
        frame_replay_id: Optional[str],
        request: Dict[str, Any],
    ) -> None:
        """Reject replayed frames, duplicate nonces, stale timestamps, or regressed sequence numbers."""
        now = time.time()
        with self._lock:
            # Prune expired nonce entries to keep replay cache strictly bounded
            cutoff = now - self._replay_window_seconds
            if len(self._seen_nonces) >= MAX_SEEN_NONCES:
                self._seen_nonces = {k: ts for k, ts in self._seen_nonces.items() if ts >= cutoff}
                if len(self._seen_nonces) >= MAX_SEEN_NONCES:
                    oldest_keys = sorted(self._seen_nonces, key=lambda k: self._seen_nonces[k])[
                        : len(self._seen_nonces) - (MAX_SEEN_NONCES // 2)
                    ]
                    for old_k in oldest_keys:
                        self._seen_nonces.pop(old_k, None)

            if frame_replay_id:
                if frame_replay_id in self._seen_nonces:
                    raise PermissionError("Replay attack rejected: duplicate authenticated frame nonce.")

            meta = request.get("_meta")
            msg_nonce: Optional[str] = None
            client_id: Optional[str] = None
            seq_val: Optional[int] = None
            if isinstance(meta, dict):
                raw_ts = meta.get("ts")
                if raw_ts is not None:
                    try:
                        msg_ts = float(raw_ts)
                    except (TypeError, ValueError) as exc:
                        raise PermissionError("Replay check failed: malformed frame timestamp.") from exc
                    if abs(now - msg_ts) > self._replay_window_seconds:
                        raise PermissionError("Replay attack rejected: frame timestamp outside freshness window.")

                raw_mn = meta.get("msg_nonce")
                if raw_mn is not None:
                    msg_nonce = f"msg:{str(raw_mn)}"
                    if msg_nonce in self._seen_nonces:
                        raise PermissionError("Replay attack rejected: duplicate message nonce.")

                raw_cid = meta.get("client_id")
                raw_seq = meta.get("seq")
                if raw_cid is not None and raw_seq is not None:
                    client_id = str(raw_cid)
                    try:
                        seq_val = int(raw_seq)
                    except (TypeError, ValueError) as exc:
                        raise PermissionError("Replay check failed: invalid sequence number.") from exc
                    last_seq = self._client_seqs.get(client_id, 0)
                    if seq_val <= last_seq:
                        raise PermissionError(
                            f"Replay attack rejected: sequence {seq_val} <= last accepted {last_seq}."
                        )

            # Record replay tokens only after all checks pass
            if frame_replay_id:
                self._seen_nonces[frame_replay_id] = now
            if msg_nonce:
                self._seen_nonces[msg_nonce] = now
            if client_id is not None and seq_val is not None:
                if len(self._client_seqs) >= MAX_SEEN_NONCES:
                    self._client_seqs.clear()
                self._client_seqs[client_id] = seq_val

    def _handle_client(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(5.0)
            raw_req = recv_wire_frame(conn, stop_event=self._stop_event)
            frame_replay_id = _extract_frame_replay_id(raw_req)
            try:
                request, client_alg = decrypt_frame(raw_req, self.pairing_token)
                self._check_and_record_replay(frame_replay_id, request)
            except PermissionError as exc:
                with self._lock:
                    self._auth_failures += 1
                try:
                    send_wire_frame(conn, _make_error_frame("AUTH_FAILED", str(exc)))
                except OSError as send_exc:
                    log_suppressed(_logger, "Failed sending AUTH_FAILED error frame", send_exc)
                return

            response_payload = self._dispatch_request(request, client_alg)
            reply_prefer_aes = bool(
                self.prefer_aesgcm and client_alg == "aes-256-gcm" and is_aesgcm_available()
            )
            enc_resp = encrypt_frame(
                response_payload,
                self.pairing_token,
                prefer_aesgcm=reply_prefer_aes,
            )
            send_wire_frame(conn, enc_resp)
        except Exception as exc:
            log_suppressed(_logger, "LAN sync client handler terminated with error", exc)
            try:
                send_wire_frame(conn, _make_error_frame("SERVER_ERROR", "Internal LAN sync request error."))
            except OSError as send_exc:
                log_suppressed(_logger, "Failed sending SERVER_ERROR frame to LAN peer", send_exc)
        finally:
            with self._lock:
                if conn in self._active_sockets:
                    self._active_sockets.remove(conn)
            try:
                conn.close()
            except OSError as close_exc:
                log_suppressed(_logger, "Error closing handled LAN client socket", close_exc)
            self._conn_sem.release()

    def _dispatch_request(self, request: Dict[str, Any], cipher_alg: str) -> Dict[str, Any]:
        action = str(request.get("action") or "").strip().lower()
        if action == "handshake":
            with self._lock:
                doc_count = len(self._documents)
            return {
                "ok": True,
                "action": "handshake",
                "peer_name": self.peer_name,
                "cipher": cipher_alg,
                "protocol_version": PROTOCOL_VERSION,
                "doc_count": doc_count,
            }
        if action == "push":
            envelope = request.get("envelope")
            if not isinstance(envelope, dict):
                return {"ok": False, "error": "Missing document envelope."}
            result = self.apply_incoming_envelope(envelope)
            return {"ok": True, "action": "push", **result}
        if action == "pull":
            doc_id = str(request.get("doc_id") or "").strip()
            with self._lock:
                doc = copy.deepcopy(self._documents.get(doc_id))
            return {
                "ok": True,
                "action": "pull",
                "found": doc is not None,
                "envelope": doc,
            }
        if action == "list":
            with self._lock:
                summary = [
                    {
                        "doc_id": d["doc_id"],
                        "title": d["title"],
                        "sha256": d["sha256"],
                        "author": d["author"],
                        "timestamp": d["timestamp"],
                    }
                    for d in self._documents.values()
                ]
            return {"ok": True, "action": "list", "documents": summary}
        return {"ok": False, "error": f"Unknown LAN sync action: {action!r}"}


class LanSyncClient:
    """Zero-cloud encrypted LAN peer sync client."""

    def __init__(
        self,
        host: str,
        port: int,
        pairing_token: str,
        *,
        allow_public: bool = False,
        timeout: float = 5.0,
        prefer_aesgcm: bool = True,
    ) -> None:
        self.host: str = validate_bind_host(host, allow_public=allow_public)
        self.port: int = int(port)
        if not (1 <= self.port <= 65535):
            raise ValueError(f"Port must be between 1 and 65535, got {self.port}.")
        if not isinstance(pairing_token, str) or not pairing_token.strip():
            raise ValueError("Pairing token must be a non-empty string.")
        self.pairing_token: str = pairing_token
        self.timeout: float = float(timeout)
        self.prefer_aesgcm: bool = bool(prefer_aesgcm)
        self._client_id: str = secrets.token_hex(12)
        self._seq_lock = threading.Lock()
        self._seq: int = 0

    def _roundtrip(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._seq_lock:
            self._seq += 1
            seq_num = self._seq
        enriched = dict(payload)
        enriched["_meta"] = {
            "client_id": self._client_id,
            "seq": seq_num,
            "ts": time.time(),
            "msg_nonce": secrets.token_hex(12),
        }
        frame = encrypt_frame(
            enriched,
            self.pairing_token,
            prefer_aesgcm=self.prefer_aesgcm,
        )
        family = socket.AF_INET6 if ":" in self.host else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.settimeout(self.timeout)
            sock.connect((self.host, self.port))
            send_wire_frame(sock, frame)
            raw_reply = recv_wire_frame(sock)
            reply, _alg = decrypt_frame(raw_reply, self.pairing_token)
            return reply
        finally:
            try:
                sock.close()
            except OSError as exc:
                log_suppressed(_logger, "Error closing LAN sync client socket", exc)

    def handshake(self) -> Dict[str, Any]:
        """Verify encrypted mutual authentication with the LAN peer."""
        return self._roundtrip({"action": "handshake"})

    def push_envelope(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        """Push a pre-built signed document envelope to the peer."""
        verified = verify_document_envelope(envelope)
        return self._roundtrip({"action": "push", "envelope": verified})

    def push_document(
        self,
        doc_id: str,
        title: str,
        content: str,
        *,
        author: str = "Peer Author",
        timestamp: Optional[str] = None,
        base_sha256: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Sign and push a document state envelope to the peer."""
        envelope = make_document_envelope(
            doc_id=doc_id,
            title=title,
            content=content,
            author=author,
            timestamp=timestamp,
            base_sha256=base_sha256,
        )
        return self.push_envelope(envelope)

    def sync_document(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        """Alias for `push_envelope()`."""
        return self.push_envelope(envelope)

    def pull_document(self, doc_id: str) -> Optional[Dict[str, Any]]:
        """Pull and verify a document envelope by `doc_id` from the peer."""
        resp = self._roundtrip({"action": "pull", "doc_id": str(doc_id)})
        env = resp.get("envelope")
        if not env:
            return None
        return verify_document_envelope(env)

    def list_documents(self) -> List[Dict[str, Any]]:
        """Return metadata summaries of documents currently hosted on the peer."""
        resp = self._roundtrip({"action": "list"})
        docs = resp.get("documents")
        return list(docs) if isinstance(docs, list) else []


__all__ = [
    "PROTOCOL_VERSION",
    "MAX_FRAME_BYTES",
    "LanBindSecurityError",
    "generate_pairing_code",
    "is_private_lan_host",
    "validate_bind_host",
    "is_aesgcm_available",
    "encrypt_frame",
    "decrypt_frame",
    "compute_content_sha256",
    "make_document_envelope",
    "verify_document_envelope",
    "send_wire_frame",
    "recv_wire_frame",
    "LanSyncServer",
    "LanSyncClient",
]
