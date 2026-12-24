"""
Multi-Writer — Folio Canvas: Pure-Python OLE2 Compound Binary (MS-CFB) Parser
==============================================================================
Module:       multi_writer.core.ole2_reader
Layer:        Core — Folio Canvas (Legacy `.doc`/`.dot` Compatibility)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (dataclasses, os, re, struct, typing);
              multi_writer.core.logging_utils

Purpose:
    Implements a hardened, 100% pure-Python MS-CFB (OLE2 Compound Binary)
    container reader and `[MS-DOC]` text extractor for legacy `.doc` and `.dot`
    files without requiring external binaries or third-party suites:
      - Parses the 512-byte MS-CFB header (`D0 CF 11 E0 A1 B1 1A E1`), v3
        (512 B sectors) and v4 (4,096 B sectors) geometry, DIFAT + FAT chains,
        directory entries (`Root Entry`, `WordDocument`, `0Table`, `1Table`,
        `EncryptedPackage`, `EncryptionInfo`), and MiniFAT + MiniStream.
      - Decodes `[MS-DOC]` FIB (`wIdent=0xA5EC`) and `Clx`/`PlcPcd` piece
        tables (both compressed CP1252 and UTF-16LE runs) with readable
        stream-text fallback when a document omits a piece table.

Security & Rootless Invariants:
    - Strictly offline, rootless, pure-stdlib: zero external executables, zero
      network calls, and zero dynamic code evaluation.
    - Hard `MAX_OLE2_BYTES` (32 MiB) cap, `MAX_SECTOR_CHAIN` / `MAX_DIFAT_SECTORS`
      hop ceilings, and `visited`-set cycle guards on every DIFAT, FAT, and
      MiniFAT walk prevent infinite loops and decompression/memory exhaustion.
    - Fails closed (`Ole2EncryptedError`) on `EncryptedPackage`,
      `EncryptionInfo`, or FIB `fEncrypted` (`0x0100`) containers.
    - All recoverable parser skips log explicitly via `log_suppressed`.

Key Exports:
    - `OLE2_MAGIC`, `MAX_OLE2_BYTES`, `FREESECT`, `ENDOFCHAIN`, `FATSECT`,
      `DIFSECT`, `MAXREGSECT`
    - `Ole2Error`, `Ole2CorruptError`, `Ole2EncryptedError`
    - `Ole2DirectoryEntry`, `Ole2ExtractResult`, `Ole2CompoundFile`
    - `extract_ole2_word_text`
"""

from __future__ import annotations

import os
import re
import struct
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from .logging_utils import get_logger, log_suppressed

_logger = get_logger("core.ole2_reader")

OLE2_MAGIC: bytes = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# MS-CFB Special Sector IDs
FREESECT: int = 0xFFFFFFFF
ENDOFCHAIN: int = 0xFFFFFFFE
FATSECT: int = 0xFFFFFFFD
DIFSECT: int = 0xFFFFFFFC
MAXREGSECT: int = 0xFFFFFFFA

# Defensive Security & Resource Ceilings
MAX_OLE2_BYTES: int = 32 * 1024 * 1024       # 32 MiB hard file/stream cap
MAX_SECTOR_CHAIN: int = 65_536               # max sectors per chain walk
MAX_DIFAT_SECTORS: int = 1_024               # max DIFAT chaining hops
MAX_DIR_ENTRIES: int = 4_096                 # max directory entries parsed
MAX_PIECE_COUNT: int = 65_536                # max Clx PlcPcd pieces

_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")
_CTRL_CLEAN_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_OLE2_BOILERPLATE_RE = re.compile(
    r"^(?:Root Entry|WordDocument|1Table|0Table|Data|CompObj|SummaryInformation|"
    r"DocumentSummaryInformation|ObjectPool|MsoDataStore|Microsoft (?:Office )?Word|"
    r"Normal\.dotm?|Times New Roman|Calibri|Cambria|Arial|Heading \d|Default Paragraph Font)$",
    re.IGNORECASE,
)


class Ole2Error(ValueError):
    """Base fail-closed exception for OLE2 MS-CFB parsing failures."""

    def __init__(self, message: str, *, error_code: str = "MW-E009") -> None:
        super().__init__(message)
        self.error_code = error_code


class Ole2CorruptError(Ole2Error):
    """Raised on truncated headers, out-of-bounds sectors, or FAT/DIFAT/MiniFAT cycles."""


class Ole2EncryptedError(Ole2Error):
    """Raised fail-closed when an OLE2 document is password-protected (`EncryptedPackage`/FIB)."""


@dataclass
class Ole2DirectoryEntry:
    """Single 128-byte MS-CFB directory entry."""

    entry_id: int
    name: str
    obj_type: int
    start_sector: int
    stream_size: int
    left_sibling: int = FREESECT
    right_sibling: int = FREESECT
    child_id: int = FREESECT

    @property
    def is_root(self) -> bool:
        return self.obj_type == 5

    @property
    def is_storage(self) -> bool:
        return self.obj_type == 1

    @property
    def is_stream(self) -> bool:
        return self.obj_type == 2


@dataclass
class Ole2ExtractResult:
    """Structured text and diagnostic metadata returned by `extract_ole2_word_text()`."""

    text: str
    paragraphs: List[str]
    extraction_method: str
    streams_found: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Pure-Python MS-CFB Compound File Parser
# ---------------------------------------------------------------------------


class Ole2CompoundFile:
    """Hardened pure-Python reader for OLE2 Compound Binary (MS-CFB v3/v4) containers."""

    def __init__(self, raw: bytes) -> None:
        if not isinstance(raw, (bytes, bytearray, memoryview)):
            raise Ole2CorruptError("OLE2 input must be bytes.")
        data = bytes(raw)
        if len(data) > MAX_OLE2_BYTES:
            raise Ole2CorruptError(
                f"OLE2 file exceeds 32 MiB defensive limit ({len(data)} > {MAX_OLE2_BYTES}).",
                error_code="MW-E008",
            )
        if len(data) < 512:
            raise Ole2CorruptError(
                f"Truncated OLE2 header ({len(data)} bytes; minimum 512 required)."
            )
        if not data.startswith(OLE2_MAGIC):
            raise Ole2CorruptError("Invalid OLE2 magic signature (expected D0 CF 11 E0 A1 B1 1A E1).")

        self._data: bytes = data
        self._parse_header()
        self._fat: List[int] = self._build_fat()
        self._entries: List[Ole2DirectoryEntry] = self._parse_directory()
        self._stream_map: Dict[str, Ole2DirectoryEntry] = {}
        self._root_entry: Optional[Ole2DirectoryEntry] = None
        for entry in self._entries:
            if entry.is_root and self._root_entry is None:
                self._root_entry = entry
            elif entry.is_stream and entry.name:
                self._stream_map.setdefault(entry.name, entry)

        self._minifat: List[int] = self._build_minifat()
        self._ministream: bytes = self._load_ministream()

    def _parse_header(self) -> None:
        hdr = self._data[:512]
        # MS-CFB spec: byte_order must be 0xFFFE (little-endian); major_ver 3 uses
        # 2^9 = 512 B sectors (32-bit sizes), major_ver 4 uses 2^12 = 4096 B sectors (64-bit).
        minor_ver, major_ver, byte_order, sec_shift, mini_shift = struct.unpack_from("<5H", hdr, 24)
        if byte_order != 0xFFFE:
            raise Ole2CorruptError(f"Unsupported OLE2 byte order marker: 0x{byte_order:04X}.")
        if major_ver not in (3, 4):
            raise Ole2CorruptError(f"Unsupported MS-CFB major version: {major_ver}.")
        if sec_shift not in (9, 12):
            raise Ole2CorruptError(f"Invalid MS-CFB sector shift: {sec_shift} (expected 9 or 12).")
        if mini_shift != 6:
            raise Ole2CorruptError(f"Invalid MS-CFB mini-sector shift: {mini_shift} (expected 6).")

        self.minor_version: int = minor_ver
        self.major_version: int = major_ver
        self.sector_size: int = 1 << sec_shift
        self.mini_sector_size: int = 1 << mini_shift

        (
            self.num_dir_sectors,
            self.num_fat_sectors,
            self.first_dir_sector,
            _tx_sig,
            self.mini_stream_cutoff,
            self.first_minifat_sector,
            self.num_minifat_sectors,
            self.first_difat_sector,
            self.num_difat_sectors,
        ) = struct.unpack_from("<9I", hdr, 40)

        if self.mini_stream_cutoff == 0 or self.mini_stream_cutoff > 65_536:
            self.mini_stream_cutoff = 4096

        max_possible_sectors = max(0, (len(self._data) - self.sector_size) // self.sector_size + 1)
        self._max_sector_id: int = max_possible_sectors
        # The first 109 FAT sector pointers live inline in bytes 76..511 of the header.
        self._header_difat: Tuple[int, ...] = struct.unpack_from("<109I", hdr, 76)

    def _read_sector(self, sector_id: int) -> bytes:
        if sector_id < 0 or sector_id > MAXREGSECT:
            raise Ole2CorruptError(f"Invalid MS-CFB sector ID: 0x{sector_id:08X}.")
        # Sector IDs are 0-based AFTER the header sector, so physical offset is (sid + 1) * sector_size.
        offset = (sector_id + 1) * self.sector_size
        end = offset + self.sector_size
        if offset >= len(self._data):
            raise Ole2CorruptError(
                f"Out-of-bounds MS-CFB sector {sector_id} (offset {offset} >= file size {len(self._data)})."
            )
        chunk = self._data[offset:end]
        if len(chunk) < self.sector_size:
            chunk = chunk + (b"\x00" * (self.sector_size - len(chunk)))
        return chunk

    def _build_fat(self) -> List[int]:
        fat_sector_ids: List[int] = [
            sid for sid in self._header_difat if sid <= MAXREGSECT
        ]

        # Follow DIFAT chain if present with strict cycle and hop protection
        cur_difat = self.first_difat_sector
        visited_difat: Set[int] = set()
        difat_hops = 0
        ints_per_sec = self.sector_size // 4
        while cur_difat not in (ENDOFCHAIN, FREESECT):
            if cur_difat > MAXREGSECT:
                raise Ole2CorruptError(f"Corrupt DIFAT sector pointer: 0x{cur_difat:08X}.")
            if cur_difat in visited_difat:
                raise Ole2CorruptError(f"Cyclic MS-CFB DIFAT chain detected at sector {cur_difat}.")
            if difat_hops >= MAX_DIFAT_SECTORS or (
                self.num_difat_sectors > 0 and difat_hops >= self.num_difat_sectors
            ):
                raise Ole2CorruptError("DIFAT chain exceeded maximum sector count limit.")
            visited_difat.add(cur_difat)
            difat_hops += 1

            sec = self._read_sector(cur_difat)
            vals = struct.unpack_from(f"<{ints_per_sec}I", sec, 0)
            for sid in vals[:-1]:
                if sid <= MAXREGSECT:
                    fat_sector_ids.append(sid)
            cur_difat = vals[-1]

        if self.num_fat_sectors > 0:
            fat_sector_ids = fat_sector_ids[: max(self.num_fat_sectors, len(fat_sector_ids))]
            if self.num_fat_sectors < len(fat_sector_ids):
                fat_sector_ids = fat_sector_ids[: self.num_fat_sectors]

        if len(fat_sector_ids) > MAX_SECTOR_CHAIN:
            raise Ole2CorruptError("FAT sector count exceeds defensive limit.")

        fat: List[int] = []
        seen_fat_sids: Set[int] = set()
        for fsid in fat_sector_ids:
            if fsid in seen_fat_sids:
                raise Ole2CorruptError(f"Duplicate/cyclic FAT sector reference {fsid}.")
            seen_fat_sids.add(fsid)
            sec = self._read_sector(fsid)
            fat.extend(struct.unpack_from(f"<{ints_per_sec}I", sec, 0))
        return fat

    def _read_fat_chain(self, start_sector: int, *, max_bytes: int = MAX_OLE2_BYTES) -> bytes:
        if start_sector in (ENDOFCHAIN, FREESECT):
            return b""
        chunks: List[bytes] = []
        visited: Set[int] = set()
        cur = start_sector
        total_bytes = 0

        while cur != ENDOFCHAIN:
            # FAT chain security guard: reject reserved sentinels, cycles (visited set),
            # excessive hops, and unbounded byte expansion from malicious sector tables.
            if cur in (FREESECT, FATSECT, DIFSECT) or cur > MAXREGSECT:
                raise Ole2CorruptError(f"Invalid FAT chain pointer: 0x{cur:08X}.")
            if cur in visited:
                raise Ole2CorruptError(f"Cyclic MS-CFB FAT chain detected at sector {cur}.")
            if len(visited) >= MAX_SECTOR_CHAIN:
                raise Ole2CorruptError("FAT chain exceeded maximum sector hop limit.")
            visited.add(cur)

            sec_bytes = self._read_sector(cur)
            chunks.append(sec_bytes)
            total_bytes += len(sec_bytes)
            if total_bytes > max_bytes + self.sector_size:
                raise Ole2CorruptError(
                    f"OLE2 stream chain exceeded defensive byte limit ({max_bytes} bytes).",
                    error_code="MW-E008",
                )

            if cur >= len(self._fat):
                raise Ole2CorruptError(
                    f"FAT table truncated: sector {cur} beyond FAT length {len(self._fat)}."
                )
            cur = self._fat[cur]

        return b"".join(chunks)

    def _parse_directory(self) -> List[Ole2DirectoryEntry]:
        if self.first_dir_sector in (ENDOFCHAIN, FREESECT):
            raise Ole2CorruptError("Missing MS-CFB root directory sector.")
        dir_bytes = self._read_fat_chain(self.first_dir_sector, max_bytes=MAX_DIR_ENTRIES * 128)
        count = min(len(dir_bytes) // 128, MAX_DIR_ENTRIES)
        entries: List[Ole2DirectoryEntry] = []
        for idx in range(count):
            raw_entry = dir_bytes[idx * 128 : (idx + 1) * 128]
            name_raw = raw_entry[0:64]
            name_len, obj_type, _color = struct.unpack_from("<HBB", raw_entry, 64)
            left_sib, right_sib, child_id = struct.unpack_from("<3I", raw_entry, 68)
            start_sector = struct.unpack_from("<I", raw_entry, 116)[0]
            if self.major_version == 3:
                stream_size = struct.unpack_from("<I", raw_entry, 120)[0]
            else:
                stream_size = struct.unpack_from("<Q", raw_entry, 120)[0]

            if obj_type == 0:
                continue
            clamped_len = min(max(0, name_len), 64)
            if clamped_len >= 2:
                name_bytes = name_raw[:clamped_len]
                name = name_bytes.decode("utf-16-le", errors="ignore").rstrip("\x00")
            else:
                name = ""
            entries.append(
                Ole2DirectoryEntry(
                    entry_id=idx,
                    name=name,
                    obj_type=obj_type,
                    start_sector=start_sector,
                    stream_size=int(stream_size),
                    left_sibling=left_sib,
                    right_sibling=right_sib,
                    child_id=child_id,
                )
            )
        return entries

    def _build_minifat(self) -> List[int]:
        if self.first_minifat_sector in (ENDOFCHAIN, FREESECT) or self.num_minifat_sectors == 0:
            return []
        raw_mf = self._read_fat_chain(
            self.first_minifat_sector, max_bytes=MAX_SECTOR_CHAIN * 4
        )
        n_ints = len(raw_mf) // 4
        return list(struct.unpack_from(f"<{n_ints}I", raw_mf, 0))

    def _load_ministream(self) -> bytes:
        if self._root_entry is None or self._root_entry.stream_size == 0:
            return b""
        if self._root_entry.start_sector in (ENDOFCHAIN, FREESECT):
            return b""
        if self._root_entry.stream_size > MAX_OLE2_BYTES:
            raise Ole2CorruptError("MiniStream declared size exceeds 32 MiB cap.", error_code="MW-E008")
        raw_ms = self._read_fat_chain(
            self._root_entry.start_sector, max_bytes=self._root_entry.stream_size
        )
        return raw_ms[: self._root_entry.stream_size]

    def _read_minifat_chain(self, start_mini_sector: int, stream_size: int) -> bytes:
        if stream_size == 0 or start_mini_sector in (ENDOFCHAIN, FREESECT):
            return b""
        chunks: List[bytes] = []
        visited: Set[int] = set()
        cur = start_mini_sector
        total = 0

        while cur != ENDOFCHAIN:
            if cur in (FREESECT, FATSECT, DIFSECT) or cur > MAXREGSECT:
                raise Ole2CorruptError(f"Invalid MiniFAT chain pointer: 0x{cur:08X}.")
            if cur in visited:
                raise Ole2CorruptError(f"Cyclic MS-CFB MiniFAT chain detected at mini-sector {cur}.")
            if len(visited) >= MAX_SECTOR_CHAIN:
                raise Ole2CorruptError("MiniFAT chain exceeded maximum hop limit.")
            visited.add(cur)

            offset = cur * self.mini_sector_size
            end = offset + self.mini_sector_size
            if offset >= len(self._ministream):
                raise Ole2CorruptError(
                    f"Out-of-bounds MiniStream sector {cur} (offset {offset} >= {len(self._ministream)})."
                )
            chunk = self._ministream[offset:end]
            if len(chunk) < self.mini_sector_size:
                chunk = chunk + (b"\x00" * (self.mini_sector_size - len(chunk)))
            chunks.append(chunk)
            total += len(chunk)
            if total >= stream_size:
                break
            if cur >= len(self._minifat):
                raise Ole2CorruptError(
                    f"MiniFAT truncated at mini-sector {cur} (len {len(self._minifat)})."
                )
            cur = self._minifat[cur]

        return b"".join(chunks)[:stream_size]

    def list_streams(self) -> List[str]:
        return sorted(self._stream_map.keys())

    def has_stream(self, name: str) -> bool:
        return name in self._stream_map or any(k.lower() == name.lower() for k in self._stream_map)

    def _get_entry(self, name: str) -> Optional[Ole2DirectoryEntry]:
        if name in self._stream_map:
            return self._stream_map[name]
        low = name.lower()
        for k, v in self._stream_map.items():
            if k.lower() == low:
                return v
        return None

    def read_stream(self, name: str) -> bytes:
        entry = self._get_entry(name)
        if entry is None:
            raise KeyError(f"OLE2 stream not found: {name!r}")
        if entry.stream_size > MAX_OLE2_BYTES:
            raise Ole2CorruptError(
                f"OLE2 stream {name!r} exceeds 32 MiB defensive limit ({entry.stream_size} bytes).",
                error_code="MW-E008",
            )
        if entry.stream_size == 0:
            return b""
        if entry.stream_size < self.mini_stream_cutoff and self._ministream:
            return self._read_minifat_chain(entry.start_sector, entry.stream_size)
        raw_stream = self._read_fat_chain(entry.start_sector, max_bytes=entry.stream_size)
        return raw_stream[: entry.stream_size]


# ---------------------------------------------------------------------------
# Word Binary Format ([MS-DOC]) FIB & Clx/PlcPcd Piece-Table Extractor
# ---------------------------------------------------------------------------


def _clean_word_text(raw_text: str) -> List[str]:
    """Normalize Word binary control codes (fields, cell marks, CRs) into clean paragraphs."""
    # Strip inline Word field codes: \x13 <instruction> \x14 <display> \x15 -> <display>
    chars: List[str] = []
    field_depth = 0
    in_field_code = False
    for ch in raw_text:
        code = ord(ch)
        if code == 0x13:
            field_depth += 1
            in_field_code = True
            continue
        if code == 0x14 and field_depth > 0:
            in_field_code = False
            continue
        if code == 0x15 and field_depth > 0:
            field_depth -= 1
            in_field_code = field_depth > 0
            continue
        if in_field_code:
            continue
        if ch in ("\r", "\x0b", "\x0c"):
            chars.append("\n")
        elif ch == "\x07":
            chars.append("\t")
        elif ch == "\t" or ch == "\n" or code >= 0x20:
            chars.append(ch)

    cleaned = _SURROGATE_RE.sub("\ufffd", "".join(chars))
    cleaned = _CTRL_CLEAN_RE.sub("", cleaned)
    paragraphs: List[str] = []
    for line in cleaned.splitlines():
        norm = re.sub(r"[ \t]+", " ", line).strip()
        if norm:
            paragraphs.append(norm)
    return paragraphs


def _extract_fib_piece_table_text(
    word_doc_bytes: bytes,
    table_0_bytes: Optional[bytes],
    table_1_bytes: Optional[bytes],
) -> Tuple[Optional[str], Dict[str, Any]]:
    """
    Parse `[MS-DOC]` File Information Block (FIB) and `Clx`/`PlcPcd` piece table.

    Raises `Ole2EncryptedError` if FIB `fEncrypted` (`0x0100`) is set.
    Returns `(text_or_None, fib_metadata)`.
    """
    meta: Dict[str, Any] = {}
    if len(word_doc_bytes) < 0x000C:
        return None, meta

    w_ident, n_fib = struct.unpack_from("<HH", word_doc_bytes, 0)
    if w_ident != 0xA5EC:
        return None, meta

    # [MS-DOC] FIB bitflags at offset 0x000A:
    #   bit 8 (0x0100) = fEncrypted (fail-closed rejection BEFORE full FIB length check)
    #   bit 9 (0x0200) = fWhichTblStm (1 -> read Clx from '1Table', 0 -> '0Table')
    flags = struct.unpack_from("<H", word_doc_bytes, 0x000A)[0]
    f_encrypted = bool(flags & 0x0100)
    f_which_tbl_stm = bool(flags & 0x0200)
    meta["nFib"] = n_fib
    meta["fEncrypted"] = f_encrypted
    meta["table_stream"] = "1Table" if f_which_tbl_stm else "0Table"

    if f_encrypted:
        raise Ole2EncryptedError(
            "Password-protected legacy Word document (FIB fEncrypted=1) cannot be decrypted offline.",
            error_code="MW-E009",
        )

    if len(word_doc_bytes) < 0x009C:
        return None, meta

    # Locate FibRgLw97 (ccpText) and FibRgFcLcb97 (fcClx / lcbClx) dynamically from csw / cslw
    csw = struct.unpack_from("<H", word_doc_bytes, 0x0020)[0]
    cslw_off = 0x0022 + csw * 2
    if cslw_off + 2 > len(word_doc_bytes):
        return None, meta
    cslw = struct.unpack_from("<H", word_doc_bytes, cslw_off)[0]
    rg_lw_off = cslw_off + 2
    ccp_text = 0
    if cslw >= 4 and rg_lw_off + 16 <= len(word_doc_bytes):
        ccp_text = struct.unpack_from("<I", word_doc_bytes, rg_lw_off + 12)[0]
    meta["ccpText"] = ccp_text

    cb_rg_fclcb_off = rg_lw_off + cslw * 4
    if cb_rg_fclcb_off + 2 > len(word_doc_bytes):
        return None, meta
    cb_rg_fclcb = struct.unpack_from("<H", word_doc_bytes, cb_rg_fclcb_off)[0]
    rg_fclcb_off = cb_rg_fclcb_off + 2

    # Entry index 33 in FibRgFcLcb97 is (fcClx, lcbClx), each entry = 8 bytes
    clx_pair_off = rg_fclcb_off + 33 * 8
    if cb_rg_fclcb <= 33 or clx_pair_off + 8 > len(word_doc_bytes):
        return None, meta

    fc_clx, lcb_clx = struct.unpack_from("<II", word_doc_bytes, clx_pair_off)
    if lcb_clx == 0:
        return None, meta

    tbl_bytes = table_1_bytes if f_which_tbl_stm else table_0_bytes
    if not tbl_bytes or fc_clx + lcb_clx > len(tbl_bytes):
        return None, meta

    clx = tbl_bytes[fc_clx : fc_clx + lcb_clx]
    pos = 0
    # Skip any leading Prc structures (clxt == 0x01)
    while pos < len(clx) and clx[pos] == 0x01:
        if pos + 3 > len(clx):
            return None, meta
        cb_grpprl = struct.unpack_from("<H", clx, pos + 1)[0]
        pos += 3 + cb_grpprl

    if pos + 5 > len(clx) or clx[pos] != 0x02:
        return None, meta
    lcb_plcpcd = struct.unpack_from("<I", clx, pos + 1)[0]
    pos += 5
    if lcb_plcpcd < 16 or pos + lcb_plcpcd > len(clx) or (lcb_plcpcd - 4) % 12 != 0:
        return None, meta

    # PlcPcd layout: (n_pieces + 1) uint32 character positions followed by n_pieces
    # 8-byte Pcd descriptors -> total size = 4 + 12 * n_pieces.
    n_pieces = (lcb_plcpcd - 4) // 12
    if n_pieces <= 0 or n_pieces > MAX_PIECE_COUNT:
        return None, meta

    plcpcd = clx[pos : pos + lcb_plcpcd]
    cps = struct.unpack_from(f"<{n_pieces + 1}I", plcpcd, 0)
    pcd_base = 4 * (n_pieces + 1)

    pieces_text: List[str] = []
    for i in range(n_pieces):
        cp_start, cp_end = cps[i], cps[i + 1]
        if cp_end < cp_start:
            continue
        char_count = cp_end - cp_start
        if char_count == 0 or char_count > MAX_OLE2_BYTES:
            continue
        pcd_off = pcd_base + i * 8
        # [MS-DOC] FcCompressed bit 30 (0x40000000): 1 = 8-bit CP1252 stored at
        # (fc & 0x3FFFFFFF) // 2; 0 = 16-bit UTF-16LE stored directly at raw_fc.
        fc_val = struct.unpack_from("<I", plcpcd, pcd_off + 2)[0]
        is_compressed = bool(fc_val & 0x40000000)
        raw_fc = fc_val & 0x3FFFFFFF
        if is_compressed:
            byte_off = raw_fc // 2
            byte_len = char_count
            if byte_off + byte_len <= len(word_doc_bytes):
                chunk = word_doc_bytes[byte_off : byte_off + byte_len]
                pieces_text.append(chunk.decode("cp1252", errors="replace"))
        else:
            byte_off = raw_fc
            byte_len = char_count * 2
            if byte_off + byte_len <= len(word_doc_bytes):
                chunk = word_doc_bytes[byte_off : byte_off + byte_len]
                pieces_text.append(chunk.decode("utf-16-le", errors="replace"))

    if not pieces_text:
        return None, meta

    joined = "".join(pieces_text)
    if 0 < ccp_text <= len(joined):
        joined = joined[:ccp_text]
    meta["piece_count"] = n_pieces
    return joined, meta


def _extract_readable_runs(raw: bytes) -> List[str]:
    """Cleanly recover UTF-16LE and CP1252 printable text runs while filtering OLE2 noise."""
    extracted: List[str] = []
    seen_norm: Set[str] = set()

    u16_pat = re.compile(rb"(?:[\x20-\x7e\t\r\n]\x00){4,}")
    for m in u16_pat.finditer(raw):
        text = _CTRL_CLEAN_RE.sub("", m.group(0).decode("utf-16-le", errors="ignore")).strip()
        for line in text.splitlines():
            clean_ln = re.sub(r"\s+", " ", line).strip()
            if len(clean_ln) < 3 or _OLE2_BOILERPLATE_RE.match(clean_ln):
                continue
            if not any(ch.isalpha() for ch in clean_ln):
                continue
            key = clean_ln.lower()
            if key not in seen_norm:
                seen_norm.add(key)
                extracted.append(clean_ln)

    ascii_pat = re.compile(rb"[\x20-\x7e\t\r\n]{6,}")
    for m in ascii_pat.finditer(raw):
        text = _CTRL_CLEAN_RE.sub("", m.group(0).decode("cp1252", errors="ignore")).strip()
        for line in text.splitlines():
            clean_ln = re.sub(r"\s+", " ", line).strip()
            if len(clean_ln) < 4 or _OLE2_BOILERPLATE_RE.match(clean_ln):
                continue
            alpha_count = sum(1 for ch in clean_ln if ch.isalpha())
            if alpha_count < 3 or (alpha_count / max(1, len(clean_ln))) < 0.45:
                continue
            key = clean_ln.lower()
            if key not in seen_norm:
                seen_norm.add(key)
                extracted.append(clean_ln)

    return extracted


# ---------------------------------------------------------------------------
# Public Entrypoint
# ---------------------------------------------------------------------------


def extract_ole2_word_text(
    source: Union[str, os.PathLike, bytes],
    *,
    strict_cfb: bool = False,
) -> Ole2ExtractResult:
    """
    Parse an OLE2 Compound Binary `.doc` / `.dot` file (or raw bytes) and extract Word text.

    - Enforces `<= 32 MiB` defensive size cap and full DIFAT/FAT/MiniFAT cycle checks.
    - Rejects `EncryptedPackage`, `EncryptionInfo`, and Word FIB `fEncrypted` fail-closed.
    - Uses MS-DOC FIB + `Clx`/`PlcPcd` piece-table decoding first, falling back to
      clean `WordDocument` stream text recovery when no piece table is present.
    """
    if isinstance(source, (bytes, bytearray, memoryview)):
        raw = bytes(source)
    else:
        abs_path = os.path.abspath(os.fspath(source))
        with open(abs_path, "rb") as fh:
            raw = fh.read(MAX_OLE2_BYTES + 1)

    if len(raw) > MAX_OLE2_BYTES:
        raise Ole2CorruptError(
            f"Legacy OLE2 document exceeds 32 MiB safety cap ({len(raw)} bytes).",
            error_code="MW-E008",
        )

    # Check raw markers for EncryptedPackage immediately (covers minimal stubs too)
    if (
        b"E\x00n\x00c\x00r\x00y\x00p\x00t\x00e\x00d\x00P\x00a\x00c\x00k\x00a\x00g\x00e" in raw
        or b"EncryptedPackage" in raw
    ):
        raise Ole2EncryptedError(
            "Password-protected OLE2 document (`EncryptedPackage`) cannot be decrypted offline without its key.",
            error_code="MW-E009",
        )

    # Distinguish full MS-CFB containers (>= 512 bytes) from minimal legacy stubs
    is_full_cfb_candidate = len(raw) >= 512 and raw.startswith(OLE2_MAGIC)
    if strict_cfb or is_full_cfb_candidate:
        cfb = Ole2CompoundFile(raw)
        streams = cfb.list_streams()
        if cfb.has_stream("EncryptedPackage") or cfb.has_stream("EncryptionInfo"):
            raise Ole2EncryptedError(
                "Password-protected OLE2 container (`EncryptedPackage`/`EncryptionInfo`) rejected.",
                error_code="MW-E009",
            )

        warnings: List[str] = []
        meta: Dict[str, Any] = {
            "ole2_magic": True,
            "cfb_major_version": cfb.major_version,
            "sector_size": cfb.sector_size,
            "stream_count": len(streams),
        }

        if cfb.has_stream("WordDocument"):
            word_bytes = cfb.read_stream("WordDocument")
            tbl0 = cfb.read_stream("0Table") if cfb.has_stream("0Table") else None
            tbl1 = cfb.read_stream("1Table") if cfb.has_stream("1Table") else None

            fib_text, fib_meta = _extract_fib_piece_table_text(word_bytes, tbl0, tbl1)
            meta.update(fib_meta)
            if fib_text is not None:
                paras = _clean_word_text(fib_text)
                return Ole2ExtractResult(
                    text="\n\n".join(paras),
                    paragraphs=paras,
                    extraction_method="fib_piece_table",
                    streams_found=streams,
                    warnings=warnings,
                    metadata=meta,
                )

            # Fallback to clean stream text inside WordDocument
            paras = _extract_readable_runs(word_bytes)
            warnings.append(
                "OLE2 `WordDocument` stream had no standard Word 97-2003 Clx piece table; "
                "recovered readable UTF-16LE/CP1252 text from stream."
            )
            return Ole2ExtractResult(
                text="\n\n".join(paras),
                paragraphs=paras,
                extraction_method="ole2_stream_text",
                streams_found=streams,
                warnings=warnings,
                metadata=meta,
            )

        # No WordDocument stream: recover readable text from all non-empty streams safely
        collected: List[str] = []
        for sname in streams:
            try:
                sdata = cfb.read_stream(sname)
            except Ole2Error as exc:
                log_suppressed(_logger, f"Skipped unreadable OLE2 stream {sname!r}", exc)
                continue
            collected.extend(_extract_readable_runs(sdata))
        warnings.append(
            "OLE2 container lacked a `WordDocument` stream; extracted readable text from available streams."
        )
        return Ole2ExtractResult(
            text="\n\n".join(collected),
            paragraphs=collected,
            extraction_method="ole2_multi_stream_fallback",
            streams_found=streams,
            warnings=warnings,
            metadata=meta,
        )

    # Graceful fallback for truncated/minimal legacy stubs (< 512 bytes) when strict_cfb=False
    paras = _extract_readable_runs(raw)
    return Ole2ExtractResult(
        text="\n\n".join(paras),
        paragraphs=paras,
        extraction_method="legacy_stub_fallback",
        streams_found=[],
        warnings=[
            "Legacy binary OLE2 input was shorter than a 512-byte MS-CFB header; "
            "extracted readable UTF-16LE/ASCII text via graceful recovery."
        ],
        metadata={"ole2_magic": raw.startswith(OLE2_MAGIC), "extracted_segments": len(paras)},
    )


__all__ = [
    "OLE2_MAGIC",
    "MAX_OLE2_BYTES",
    "FREESECT",
    "ENDOFCHAIN",
    "FATSECT",
    "DIFSECT",
    "MAXREGSECT",
    "Ole2Error",
    "Ole2CorruptError",
    "Ole2EncryptedError",
    "Ole2DirectoryEntry",
    "Ole2ExtractResult",
    "Ole2CompoundFile",
    "extract_ole2_word_text",
]
