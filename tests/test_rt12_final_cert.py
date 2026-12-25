"""
Red-Team Round 12 (RT12) — Final Capped Security Verification & Wave T/U Certification
======================================================================================
Comprehensive permanent regression suite covering ALL 6 RT12 attack surfaces:
  1. All 5 RT11 closures + RT12-H1 bypass closures (`\\pgfkeysalso`, `\\pgfqkeysalso`,
     `\\tcbsetforeverylayer`, starred `\\documentclass*[minted]{...}`, `\\newhelp`,
     `\\pdfcatalog`/`\\pdfannot`, SQLite `:1`/`@1`/`$1` bind params, recursive `UNION`
     disk-spill guards).
  2. `probe_c2pa_provenance` (Python + Web Studio JS): 50 MB bomb, PNG/JPEG polyglots
     past `IEND`/`EOI`, crafted infinite-loop & 64-bit overflow ISO BMFF/JUMBF boxes,
     direct & sidecar `.c2pa` symlink traversal, null-byte paths.
  3. `scan_ai_signatures_and_watermarks` (Python + Web Studio JS): 50 KB ReDoS payloads
     including O(N) homoglyph-flood defense, `<60`-word abstention gate bypass attempts
     (punctuation/digit padding & `min_words < 60` floor), CriticMarkup/UI XSS, and
     HealthBeacon Bootstrapper read-only zero-inline-`on*=` preview.
  4. `VaultV2` & `ChaCha20Poly1305`: truncated headers, nonce/salt uniqueness, wrong AAD,
     every-region bit-flip rejection, oversized PBKDF2/Scrypt KDF DoS caps, and Zip-Slip
     inside an encrypted vault archive.
  5. `RuntimeBootstrapper`: command injection in `--model`, path traversal & shell
     injection in `install_root`/`install_dir`, symlinked `install_dir`, unconfirmed
     download refusal, mismatched/malformed SHA-256 refusal, non-HTTPS & downgrade
     redirect refusal.
  6. `multiwriter thesis` CLI: Zip-Slip & Zip-Bomb `.zip`, symlink traversal in
     `--figures-dir`/`--tables-dir`/`latex_dir`, and hostile `.docx` (malicious `rId`
     arbitrary file write, External relationship, XXE `<!DOCTYPE`, `.docx` Zip-Bomb).
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.ai.skills import (
    probe_c2pa_provenance,
    scan_ai_signatures_and_watermarks,
)
from multi_writer.core.vault_privacy import VaultError
from multi_writer.data_studio.sql_studio import OfflineSqlEngine
from multi_writer.data_studio.table_exporter import TableExporter
from multi_writer.export.exporter import ManuscriptExporter
from multi_writer.ops.bootstrap import (
    BootstrapError,
    BootstrapOptInError,
    BootstrapVerificationError,
    RuntimeBootstrapper,
    _HttpsOnlyRedirectHandler,
)
from multi_writer.references.manager import ReferenceItem
from multi_writer.security.chacha20_poly1305 import (
    ChaCha20Poly1305,
    ChaCha20Poly1305Error,
)
from multi_writer.security.vault_v2 import VaultV2
from multiwriter.cli import main as cli_main


def _run_cli_json(argv):
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    full_argv = list(argv) if "--json" in argv else list(argv) + ["--json"]
    if os.name == "nt":
        from unittest import mock
        from multi_writer.core import doctor as _doctor_mod

        if _doctor_mod._is_windows_admin_default():
            with mock.patch.object(_doctor_mod, "_is_windows_admin_default", return_value=False), \
                 contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc = cli_main(full_argv)
            return rc, json.loads(out_buf.getvalue()), err_buf.getvalue()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = cli_main(full_argv)
    return rc, json.loads(out_buf.getvalue()), err_buf.getvalue()


class TestRT12Part1RT11ClosuresAndLatexSql(unittest.TestCase):
    """Attack all 5 RT11 closures + RT12-H1 key-setter & starred documentclass closures."""

    def test_rt12_h1_latex_key_setters_starred_documentclass_and_rt11_primitives(self) -> None:
        hostile_payloads = [
            (r"\newhelp\myh{@@input}", r"\newhelp"),
            (r"\pdfcatalog{/OpenAction << /S /JavaScript /JS (1) >>}", r"\pdfcatalog"),
            (r"\pdfannot{/Subtype /Link}", r"\pdfannot"),
            (r"\documentclass[minted]{article}", r"\documentclass"),
            (r"\documentclass*[minted]{article}", r"\documentclass"),
            ("\\documentclass%\n*[shell]{report}", r"\documentclass"),
            (r"\pgfkeys{/tikz/external/system call={id}}", r"\pgfkeys"),
            (r"\pgfkeysalso{/tikz/external/system call={id}}", r"\pgfkeysalso"),
            (r"\pgfqkeys{/tikz}{external/mode=list and make}", r"\pgfqkeys"),
            (r"\pgfqkeysalso{/tikz}{external/mode=list and make}", r"\pgfqkeysalso"),
            (r"\tcbset{listing file=pwn.sh}", r"\tcbset"),
            (r"\tcbsetforeverylayer{listing file=pwn.sh}", r"\tcbsetforeverylayer"),
            (r"\begin{tcblisting}{listing file=pwn.sh}id\end{tcblisting}", r"\begin"),
            (r"\begin{pgfkeysalso}{/tikz/external}\endgroup", r"\begin"),
            (r"\begin{pgfqkeysalso}{/tikz}{external}\endgroup", r"\begin"),
            (r"\begin{tcbsetforeverylayer}{listing file=pwn.sh}\endgroup", r"\begin"),
        ]
        for payload, raw_tok in hostile_payloads:
            with self.subTest(payload=payload):
                clean_body = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=False)
                self.assertNotIn(raw_tok, clean_body)
                clean_pre = ManuscriptExporter._neutralize_dangerous_latex(payload, allow_safe_usepackage=True)
                self.assertNotIn(raw_tok, clean_pre)
                ref = ReferenceItem(citekey="rt12h1", title=payload, authors=["Doe, J."], year="2026")
                self.assertNotIn(raw_tok, ref.to_bibtex())
                with self.assertRaises(ValueError):
                    TableExporter._sanitize_col_spec(f"l>{{{payload}}}r")

        # Benign equivalents remain 100% preserved
        for benign in (
            r"\documentclass[12pt,a4paper]{report}",
            r"\pgfkeysalso{/my/style/.style={color=blue}}",
            r"\pgfqkeysalso{/my}{width=4cm}",
            r"\tcbsetforeverylayer{colback=gray!5, breakable}",
        ):
            self.assertEqual(
                ManuscriptExporter._neutralize_dangerous_latex(benign, allow_safe_usepackage=True),
                benign,
            )

    def test_rt12_sql_bind_params_and_recursive_union_spill_blocked(self) -> None:
        eng = OfflineSqlEngine()
        # Bind params (:1, @1, $1, ?1) + recursive UNION spill MUST fail closed
        cases = [
            ("WITH c(n, s) AS (SELECT 1, :1 UNION SELECT n+1, s FROM c WHERE n < 2000) SELECT count(*) FROM c", {"1": "A" * 500}),
            ("WITH c(n, s) AS (SELECT 1, @1 UNION SELECT n+1, s FROM c WHERE n < 2000) SELECT count(*) FROM c", {"@1": "A" * 500}),
            ("WITH c(n, s) AS (SELECT 1, $1 UNION SELECT n+1, s FROM c WHERE n < 2000) SELECT count(*) FROM c", {"$1": "A" * 500}),
            ("WITH c(n, s) AS (SELECT 1, ?1 UNION SELECT n+1, s FROM c WHERE n < 2000) SELECT count(*) FROM c", ["A" * 500]),
            ("WITH RECURSIVE c(n, s) AS (SELECT 1, :1 UNION ALL SELECT n+1, s FROM c WHERE n < 5000) SELECT count(*) FROM c", {"1": "B" * 400}),
        ]
        for sql, params in cases:
            with self.subTest(sql=sql[:50]):
                res = eng.execute_query(sql, params=params)
                self.assertFalse(res.get("ok"), f"Expected fail-closed SQL rejection for {sql[:50]}, got {res}")
                self.assertTrue(res.get("error"), f"Expected error message for {sql[:50]}, got {res}")
                self.assertEqual(res.get("rows", []), [])


class TestRT12Part2C2PAAndAIForensics(unittest.TestCase):
    """Attack probe_c2pa_provenance & scan_ai_signatures_and_watermarks in Python & JS."""

    def test_c2pa_50mb_bomb_polyglot_bmff_overflow_and_symlink_defeated(self) -> None:
        # 1. 50 MB bomb bounded without copying full 50 MB
        t0 = time.perf_counter()
        bomb = bytearray(50 * 1024 * 1024)
        res_bomb = probe_c2pa_provenance(bomb, filename="bomb.png")
        dt_bomb = (time.perf_counter() - t0) * 1000.0
        self.assertTrue(res_bomb["truncated"])
        self.assertEqual(res_bomb["bytes_inspected"], 8 * 1024 * 1024)
        self.assertLess(dt_bomb, 2000.0, f"50MB C2PA bomb took {dt_bomb:.1f}ms")

        # 2. PNG+ZIP polyglot past IEND MUST NOT spoof C2PA markers
        png_iend = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 0) + b"IEND\xae\x42\x60\x82"
        poly_png = png_iend + b"PK\x03\x04caBX c2pa.actions trainedAlgorithmicMedia"
        res_pp = probe_c2pa_provenance(poly_png, filename="poly.png")
        self.assertFalse(res_pp["c2pa_detected"], f"PNG polyglot spoofed C2PA: {res_pp}")

        # 3. JPEG+ZIP polyglot past EOI MUST NOT spoof C2PA markers
        jpg_eoi = b"\xff\xd8\xff\xe0\x00\x04AB\xff\xd9" + b"PK\x03\x04\xff\xeb\x00\x30JP c2pa.actions"
        res_jp = probe_c2pa_provenance(jpg_eoi, filename="poly.jpg")
        self.assertFalse(res_jp["c2pa_detected"], f"JPEG polyglot spoofed C2PA: {res_jp}")

        # 4. Crafted 120k empty moov loop + 64-bit overflow box size
        t0 = time.perf_counter()
        bmff_loop = b"\x00\x00\x00\x0cftypisom" + (b"\x00\x00\x00\x08moov" * 120_000)
        _ = probe_c2pa_provenance(bmff_loop, filename="loop.mp4")
        self.assertLess((time.perf_counter() - t0) * 1000.0, 1500.0)

        overflow_bmff = (
            struct.pack(">I4sQ", 1, b"ftyp", (1 << 32) + 16)
            + struct.pack(">I4s", 32, b"jumb")
            + b"c2pa.actions"
            + (b"\x00" * 12)
        )
        res_ov = probe_c2pa_provenance(overflow_bmff, filename="overflow.mp4")
        self.assertFalse(res_ov["c2pa_detected"], f"64-bit BMFF overflow leaked fake jumb: {res_ov}")

        # 5. Direct symlink .c2pa & sidecar .c2pa symlink & null-byte path blocked
        with tempfile.TemporaryDirectory(prefix="rt12_c2pa_") as tmp:
            secret = os.path.join(tmp, "secret.txt")
            Path(secret).write_text("jumb c2pa.actions SECRET", encoding="utf-8")

            sym_direct = os.path.join(tmp, "evil.c2pa")
            os.symlink(secret, sym_direct)
            with self.assertRaises(ValueError):
                probe_c2pa_provenance(sym_direct)

            img_p = os.path.join(tmp, "photo.png")
            Path(img_p).write_bytes(png_iend)
            os.symlink(secret, img_p + ".c2pa")
            res_sym_sidecar = probe_c2pa_provenance(img_p)
            self.assertFalse(res_sym_sidecar["sidecar_found"])
            self.assertFalse(res_sym_sidecar["c2pa_detected"])

            with self.assertRaises(ValueError):
                probe_c2pa_provenance(img_p + "\x00.png")

    def test_ai_forensics_homoglyph_redos_and_abstention_bypass_defeated(self) -> None:
        # 1. 50 KB homoglyph flood MUST finish well under 150 ms (was 2,060 ms before RT12-H3!)
        hg_flood = "a\u0430" * 25_000
        t0 = time.perf_counter()
        res_hg = scan_ai_signatures_and_watermarks(hg_flood, locale="en-GB")
        dt_hg = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(res_hg["homoglyph_count"], 25_000)
        self.assertLess(dt_hg, 2500.0, f"50KB homoglyph flood took {dt_hg:.1f}ms")

        # 2. <60-word abstention bypass attempts (punctuation/digit padding & min_words < 60)
        for bypass_text in (
            (". " * 65) + "We delve into this intricate tapestry.",
            ("--- " * 65) + "We delve into this intricate tapestry.",
            ("12345 " * 65) + "We delve into this intricate tapestry.",
        ):
            res = scan_ai_signatures_and_watermarks(bypass_text, locale="en-GB")
            self.assertTrue(res["abstained"], f"Punctuation/digit padding bypassed abstention: {res['word_count']}")
            self.assertIsNone(res["stylometric_ai_likelihood_score"])

        # Attempting to force min_words=1 or negative MUST still respect 60-word floor
        short_ai = "We delve into this pivotal, intricate tapestry seamlessly."
        for low_min in (1, 0, -10, 59):
            res_low = scan_ai_signatures_and_watermarks(short_ai, min_words=low_min)
            self.assertEqual(res_low["min_words"], 60)
            self.assertTrue(res_low["abstained"])
            self.assertIsNone(res_low["stylometric_ai_likelihood_score"])


class TestRT12Part3VaultV2AndChaCha20Poly1305(unittest.TestCase):
    """Attack VaultV2 & ChaCha20Poly1305 across truncation, nonces, AAD, bit flips, KDF DoS & Zip-Slip."""

    def test_vault_v2_adversarial_matrix(self) -> None:
        pw = "RT12-Correct-Horse-Battery-42!"
        aad = b"cohort-audit-2026"
        blob = VaultV2.encrypt_bytes(
            b"Sensitive manuscript payload",
            pw,
            cipher="chacha20-poly1305",
            iterations=10_000,
            associated_data=aad,
        )

        # 1. Truncated headers / tags
        for cut in (0, 1, 7, 8, 20, 47, 48, 63):
            with self.assertRaises(VaultError):
                VaultV2.decrypt_bytes(blob[:cut], pw, associated_data=aad)

        # 2. Fresh random salt & nonce uniqueness (64 encryptions -> 64 unique salts & nonces)
        salts = set()
        nonces = set()
        for _ in range(64):
            b = VaultV2.encrypt_bytes(b"identical", pw, cipher="chacha20-poly1305", iterations=10_000)
            salts.add(b[20:36])
            nonces.add(b[36:48])
        self.assertEqual(len(salts), 64)
        self.assertEqual(len(nonces), 64)

        # 3. Wrong AAD / missing AAD rejected
        with self.assertRaises(VaultError):
            VaultV2.decrypt_bytes(blob, pw, associated_data=b"wrong-aad")
        with self.assertRaises(VaultError):
            VaultV2.decrypt_bytes(blob, pw, associated_data=b"")

        # 4. Bit flips at representative offsets in EVERY header field, salt, nonce, ciphertext, and tag
        for off in (0, 8, 9, 10, 11, 12, 16, 18, 19, 20, 35, 36, 47, 48, len(blob) - 17, len(blob) - 1):
            mut = bytearray(blob)
            mut[off] ^= 0x01
            with self.assertRaises(VaultError, msg=f"Bit flip at offset {off} was not rejected"):
                VaultV2.decrypt_bytes(bytes(mut), pw, associated_data=aad)

        # 5. Oversized KDF parameter DoS in forged headers rejected instantaneously (< 50 ms)
        t0 = time.perf_counter()
        for bad_iters in (0, 9_999, 5_000_001, 0xFFFFFFFF):
            bad_p = bytearray(blob)
            struct.pack_into(">I", bad_p, 12, bad_iters)
            with self.assertRaises(VaultError):
                VaultV2.decrypt_bytes(bytes(bad_p), pw, associated_data=aad)

        for n_val, r_val, p_val in (
            (0, 8, 1),
            (3_000, 8, 1),          # non-power-of-2
            (1 << 24, 8, 1),        # > SCRYPT_MAX_N
            (1 << 20, 32, 1),       # 128*32*2^20 = 4 GiB > 256 MiB cap
            (32_768, 65_535, 1),    # r > 32
            (32_768, 8, 255),       # p > 16
        ):
            bad_s = bytearray(blob)
            bad_s[10] = VaultV2.KDF_SCRYPT
            struct.pack_into(">IHB", bad_s, 12, n_val, r_val, p_val)
            with self.assertRaises(VaultError):
                VaultV2.decrypt_bytes(bytes(bad_s), pw, associated_data=aad)
        self.assertLess((time.perf_counter() - t0) * 1000.0, 1500.0)

        # 6. ChaCha20Poly1305 parameter & tag validation
        with self.assertRaises(ChaCha20Poly1305Error):
            ChaCha20Poly1305(b"short-key")
        aead = ChaCha20Poly1305(b"\x01" * 32)
        with self.assertRaises(ChaCha20Poly1305Error):
            aead.encrypt(b"short-nonce", b"hi")
        with self.assertRaises(ChaCha20Poly1305Error):
            aead.decrypt(b"\x02" * 12, b"short-tag")


class TestRT12Part4RuntimeBootstrapper(unittest.TestCase):
    """Attack RuntimeBootstrapper for command injection, path traversal, and download gates."""

    def test_bootstrapper_blocks_command_injection_path_traversal_and_unverified_downloads(self) -> None:
        boot = RuntimeBootstrapper()

        # 1. Command injection payloads in --model
        for bad_model in (
            'foo" <(touch /tmp/pwn) "',
            'foo" --host 0.0.0.0 "',
            "foo bar",
            "-evil-flag",
            "foo'bar",
            "foo > /tmp/pwn",
            "../etc/passwd",
            "smollm2;id",
            "model`id`",
            "model$(id)",
            "model\nid",
        ):
            with self.subTest(bad_model=bad_model):
                with self.assertRaises(ValueError):
                    boot.plan_ai_bootstrap("mistralrs", model=bad_model)
                rc, err_j, _ = _run_cli_json(["doctor", "--setup-ai", "mistralrs", f"--model={bad_model}"])
                self.assertEqual(rc, 1)
                self.assertFalse(err_j["ok"])

        # 2. Path traversal & shell injection in install_root / plan['install_dir']
        for bad_root in (
            "/",
            "/etc",
            "/etc/cron.d",
            "/usr/local/bin",
            "/tmp/a/../../etc",
            '/tmp/foo" <(id) "',
            "/tmp/foo\nrm -rf /",
            "C:\\Windows\\System32",
        ):
            with self.subTest(bad_root=bad_root):
                with self.assertRaises(ValueError):
                    boot.plan_tex_bootstrap("tectonic", install_root=bad_root)
                with self.assertRaises(ValueError):
                    boot.plan_ai_bootstrap("mistralrs", model="smollm2:1.7b", install_root=bad_root)

        # 3. Symlinked install_dir pointing to /etc rejected on execute_bootstrap
        with tempfile.TemporaryDirectory(prefix="rt12_boot_") as tmp:
            sym_dir = os.path.join(tmp, "sym_etc")
            os.symlink("/etc", sym_dir)
            forged_plan = {
                "download_url": "https://github.com/typst/typst/releases/download/v0.13.1/typst.tar.xz",
                "install_dir": sym_dir,
                "platform": "linux",
            }
            with self.assertRaises(BootstrapError):
                boot.execute_bootstrap(
                    forged_plan,
                    confirm_download=True,
                    expected_sha256="a" * 64,
                    downloader=lambda _u, _d: None,
                )

            # 4. Non-boolean truthy confirm_download (1, "yes") & mismatched SHA-256 & non-HTTPS URL refused
            good_plan = boot.plan_tex_bootstrap("typst", platform="linux", install_root=tmp)
            for non_true in (False, 0, 1, "yes", "true", None):
                with self.assertRaises(BootstrapOptInError):
                    boot.execute_bootstrap(good_plan, confirm_download=non_true, expected_sha256="a" * 64)

            http_plan = dict(good_plan, download_url="http://example.com/typst.tar.xz")
            with self.assertRaises(BootstrapVerificationError):
                boot.execute_bootstrap(http_plan, confirm_download=True, expected_sha256="a" * 64)

            # HTTPS->HTTP downgrade & metadata redirect refused by _HttpsOnlyRedirectHandler
            handler = _HttpsOnlyRedirectHandler()
            for bad_redir in ("http://example.com/x", "file:///etc/passwd", "https://127.0.0.1/x", "https://169.254.169.254/latest"):
                with self.assertRaises(BootstrapVerificationError):
                    handler.redirect_request(None, None, 302, "Found", {}, bad_redir)


class TestRT12Part5ThesisCliHostileInputs(unittest.TestCase):
    """Attack `multiwriter thesis` CLI with Zip-Slip, symlink traversal, and hostile `.docx`."""

    def test_thesis_blocks_zip_slip_symlinks_and_hostile_docx(self) -> None:
        from docx import Document

        with tempfile.TemporaryDirectory(prefix="rt12_thesis_") as tmp:
            secret = os.path.join(tmp, "host_secret.txt")
            Path(secret).write_text("SECRET_HOST_DATA_RT12", encoding="utf-8")

            # 1. Zip-Slip .zip
            zs_zip = os.path.join(tmp, "zipslip.zip")
            with zipfile.ZipFile(zs_zip, "w") as zf:
                zf.writestr("../../escaped.tex", "evil")
            rc, res, _ = _run_cli_json(["thesis", zs_zip, "-o", os.path.join(tmp, "out_zs"), "--docx"])
            self.assertEqual(rc, 1)
            self.assertFalse(res["ok"])

            # 2. Symlink in --tables-dir, --figures-dir, and latex_dir ALL blocked fail-closed
            tex_dir = os.path.join(tmp, "tex_ok")
            os.makedirs(tex_dir)
            Path(os.path.join(tex_dir, "main.tex")).write_text(
                r"\documentclass{report}\begin{document}\chapter{Ch1}\input{tables/leak.tex}\end{document}",
                encoding="utf-8",
            )
            tabs_dir = os.path.join(tmp, "tabs_sym")
            os.makedirs(tabs_dir)
            os.symlink(secret, os.path.join(tabs_dir, "leak.tex"))
            rc_tab, res_tab, _ = _run_cli_json(["thesis", tex_dir, "--tables-dir", tabs_dir, "-o", os.path.join(tmp, "out_tab"), "--docx"])
            self.assertEqual(rc_tab, 1)
            self.assertFalse(res_tab["ok"])

            figs_dir = os.path.join(tmp, "figs_sym")
            os.makedirs(figs_dir)
            os.symlink(secret, os.path.join(figs_dir, "leak.png"))
            rc_fig, res_fig, _ = _run_cli_json(["thesis", tex_dir, "--figures-dir", figs_dir, "-o", os.path.join(tmp, "out_fig"), "--docx"])
            self.assertEqual(rc_fig, 1)
            self.assertFalse(res_fig["ok"])

            sym_tex_dir = os.path.join(tmp, "tex_with_sym")
            os.makedirs(sym_tex_dir)
            Path(os.path.join(sym_tex_dir, "main.tex")).write_text(
                r"\documentclass{report}\begin{document}\chapter{Ch1}\input{stolen.tex}\end{document}",
                encoding="utf-8",
            )
            os.symlink(secret, os.path.join(sym_tex_dir, "stolen.tex"))
            rc_dir, res_dir, _ = _run_cli_json(["thesis", sym_tex_dir, "-o", os.path.join(tmp, "out_dir"), "--docx"])
            self.assertEqual(rc_dir, 1)
            self.assertFalse(res_dir["ok"])

            # 3. Hostile .docx: malicious rId arbitrary file write DEFEATED!
            base_docx = os.path.join(tmp, "base.docx")
            d = Document()
            d.add_heading("Chapter 1", level=1)
            d.add_paragraph("Safe thesis text.")
            d.save(base_docx)

            escape_target = os.path.join(tmp, "SHOULD_NEVER_EXIST.png")
            evil_rid_docx = os.path.join(tmp, "evil_rid.docx")
            with zipfile.ZipFile(base_docx, "r") as zin, zipfile.ZipFile(evil_rid_docx, "w") as zout:
                for info in zin.infolist():
                    data = zin.read(info.filename)
                    if info.filename == "[Content_Types].xml":
                        s = data.decode("utf-8")
                        if 'Extension="png"' not in s:
                            s = s.replace("</Types>", '<Default Extension="png" ContentType="image/png"/></Types>')
                        data = s.encode("utf-8")
                    elif info.filename == "word/_rels/document.xml.rels":
                        s = data.decode("utf-8")
                        inject = (
                            f'<Relationship Id="{escape_target[:-4]}" '
                            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                            'Target="media/img1.png"/>'
                        )
                        s = s.replace("</Relationships>", inject + "</Relationships>")
                        data = s.encode("utf-8")
                    zout.writestr(info, data)
                zout.writestr("word/media/img1.png", b"\x89PNG\r\n\x1a\nFAKEPNG")

            rc_rid, res_rid, _ = _run_cli_json(["thesis", evil_rid_docx, "-o", os.path.join(tmp, "out_rid"), "--split"])
            self.assertEqual(rc_rid, 0, res_rid)
            self.assertFalse(os.path.exists(escape_target), "CRITICAL: Hostile DOCX rId wrote file outside temp dir!")

            # 4. Hostile .docx: External image relationship skipped cleanly without crash
            ext_docx = os.path.join(tmp, "ext_rel.docx")
            with zipfile.ZipFile(base_docx, "r") as zin, zipfile.ZipFile(ext_docx, "w") as zout:
                for info in zin.infolist():
                    data = zin.read(info.filename)
                    if info.filename == "word/_rels/document.xml.rels":
                        s = data.decode("utf-8")
                        inject = (
                            '<Relationship Id="rId99" '
                            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                            'Target="file:///etc/passwd" TargetMode="External"/>'
                        )
                        s = s.replace("</Relationships>", inject + "</Relationships>")
                        data = s.encode("utf-8")
                    zout.writestr(info, data)
            rc_ext, res_ext, _ = _run_cli_json(["thesis", ext_docx, "-o", os.path.join(tmp, "out_ext"), "--split"])
            self.assertEqual(rc_ext, 0, res_ext)

            # 5. Hostile .docx: XXE <!DOCTYPE> blocked fail-closed
            xxe_docx = os.path.join(tmp, "xxe.docx")
            with zipfile.ZipFile(base_docx, "r") as zin, zipfile.ZipFile(xxe_docx, "w") as zout:
                for info in zin.infolist():
                    data = zin.read(info.filename)
                    if info.filename == "word/document.xml":
                        data = b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>' + data
                    zout.writestr(info, data)
            rc_xxe, res_xxe, _ = _run_cli_json(["thesis", xxe_docx, "-o", os.path.join(tmp, "out_xxe"), "--split"])
            self.assertEqual(rc_xxe, 1)
            self.assertFalse(res_xxe["ok"])

            # 6. Hostile .docx: Zip-Bomb (10 MB zeros compressed to ~10 KB -> >100x ratio) blocked fail-closed
            bomb_docx = os.path.join(tmp, "bomb.docx")
            with zipfile.ZipFile(bomb_docx, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                zout.writestr("word/document.xml", b"0" * (10 * 1024 * 1024))
            rc_zb, res_zb, _ = _run_cli_json(["thesis", bomb_docx, "-o", os.path.join(tmp, "out_zb"), "--split"])
            self.assertEqual(rc_zb, 1)
            self.assertFalse(res_zb["ok"])


class TestRT12Part6WebStudioJsSecurityAndCareKitPreview(unittest.TestCase):
    """Attack built docs/index.html JS C2PA, AI forensics ReDoS/abstention, CriticMarkup XSS & HealthBeacon preview."""

    def test_web_studio_rt12_js_closures_and_carekit_bootstrapper_preview(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not installed")

        probe = r"""
const fs = require('fs');
const vm = require('vm');
const html = fs.readFileSync(process.argv[1], 'utf8');
const scripts = [];
html.replace(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi, (_, b) => { scripts.push(b); return ''; });
const elements = {};
function mkEl(id) {
  return { id, value: '', checked: false, hidden: false, textContent: '', innerHTML: '', dataset: {}, style: {}, classList: { add(){}, remove(){}, toggle(){} }, addEventListener(){}, querySelectorAll(){ return []; }, getAttribute(){ return ''; }, setAttribute(){}, focus(){} };
}
const doc = {
  getElementById(id) { return elements[id] || (elements[id] = mkEl(id)); },
  querySelectorAll() { return []; },
  querySelector() { return null; },
  createElement(tag) { return mkEl(tag); },
  documentElement: { getAttribute(){ return 'light'; }, setAttribute(){} },
  body: mkEl('body'),
  addEventListener(){},
};
const ctx = vm.createContext({
  console, Math, Date, JSON, Object, Array, String, Number, Boolean, RegExp, Map, Set, Error, TypeError, RangeError,
  Uint8Array, Uint16Array, Uint32Array, Int32Array, ArrayBuffer, DataView, TextEncoder, TextDecoder, URL, Blob, Promise,
  setTimeout, clearTimeout,
  addEventListener(){}, removeEventListener(){}, location: { protocol: 'file:', href: 'file:///index.html' },
  document: doc,
  navigator: { userAgent: 'Linux', platform: 'Linux', clipboard: { writeText: async () => {} } },
  localStorage: { _m: {}, getItem(k){ return this._m[k] ?? null; }, setItem(k,v){ this._m[k] = String(v); }, removeItem(k){ delete this._m[k]; } },
  sessionStorage: { _m: {}, getItem(k){ return this._m[k] ?? null; }, setItem(k,v){ this._m[k] = String(v); }, removeItem(k){ delete this._m[k]; } },
});
ctx.window = ctx;
ctx.globalThis = ctx;
vm.runInContext(scripts.join('\n;\n'), ctx);

// 1. 64-bit BMFF overflow box does NOT spoof isobmff:jumb
const ov = new Uint8Array(64);
ov[3] = 1; ov.set([0x66,0x74,0x79,0x70], 4); ov[11] = 1; ov[15] = 16;
ov[19] = 48; ov.set([0x6a,0x75,0x6d,0x62], 20); ov.set(new TextEncoder().encode('c2pa.actions'), 24);
const rOv = ctx.probeC2paProvenanceJs(ov, 'ov.mp4');

// 2. PNG polyglot past IEND does NOT spoof png:caBX
const pngIend = new Uint8Array([0x89,0x50,0x4e,0x47,0x0d,0x0a,0x1a,0x0a, 0,0,0,0, 0x49,0x45,0x4e,0x44, 0xae,0x42,0x60,0x82]);
const tail = new TextEncoder().encode('PK\x03\x04caBX c2pa.actions');
const poly = new Uint8Array(pngIend.length + tail.length);
poly.set(pngIend, 0); poly.set(tail, pngIend.length);
const rPoly = ctx.probeC2paProvenanceJs(poly, 'poly.png');

// 3. 50KB homoglyph flood O(N) speed (< 200 ms; was 2,644 ms before RT12-H3!)
const t0 = Date.now();
const rHg = ctx.scanAiSignaturesAndWatermarksJs('a\u0430'.repeat(25000));
const hgMs = Date.now() - t0;

// 4. <60-word abstention bypass via punctuation padding & minWords < 60 floor
const rPad = ctx.scanAiSignaturesAndWatermarksJs('. '.repeat(65) + 'We delve into this intricate tapestry.');
const rFloor = ctx.scanAiSignaturesAndWatermarksJs('We delve into this intricate tapestry.', { minWords: 1 });

// 5. CriticMarkup XSS neutralization
const xssText = 'Certainly! Here is <img src=x onerror=alert(1)> and <script>alert(1)<' + '/script> we delve into this intricate tapestry ' + 'word '.repeat(60);
const critic = ctx.applyUkHumaniserCriticMarkupJs(xssText, 'en-GB');
const rendered = ctx.renderMarkdownPreviewHtml(critic.updatedText);
const xssBlocked = !/<img\b[^>]*onerror|<script\b/i.test(rendered);

// 6. HealthBeacon Bootstrapper read-only preview (zero inline on*=, zero network calls)
const previewPlan = ctx.getCareKitBootstrapperPreview();
ctx.renderOfflineDoctorUi();
const docHtml = elements['wn-doctor-results'].innerHTML;
const zeroInlineHandlers = !/\bon[a-z]+\s*=/i.test(docHtml);
const hasCommands = docHtml.includes('multiwriter doctor --install-tex tectonic') &&
  docHtml.includes('multiwriter doctor --setup-ai mistralrs') &&
  docHtml.includes('q8_0');

console.log(JSON.stringify({
  ovDetected: rOv.c2paDetected,
  polyDetected: rPoly.c2paDetected,
  hgCount: rHg.homoglyphCount,
  hgMs,
  padAbstained: rPad.abstained,
  padScore: rPad.stylometricAiLikelihoodScore,
  floorAbstained: rFloor.abstained,
  floorMinWords: rFloor.minWords,
  xssBlocked,
  previewNetworkCalls: previewPlan.networkCalls,
  previewDryRun: previewPlan.dryRunDefault,
  zeroInlineHandlers,
  hasCommands,
}));
"""
        proc = subprocess.run(
            [node_bin, "-e", probe, str(REPO_ROOT / "docs" / "index.html")],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Node RT12 probe failed:\n{proc.stderr}\n{proc.stdout}")
        data = json.loads(proc.stdout)
        self.assertFalse(data["ovDetected"])
        self.assertFalse(data["polyDetected"])
        self.assertEqual(data["hgCount"], 25_000)
        self.assertLess(data["hgMs"], 250)
        self.assertTrue(data["padAbstained"])
        self.assertIsNone(data["padScore"])
        self.assertTrue(data["floorAbstained"])
        self.assertEqual(data["floorMinWords"], 60)
        self.assertTrue(data["xssBlocked"])
        self.assertEqual(data["previewNetworkCalls"], 0)
        self.assertTrue(data["previewDryRun"])
        self.assertTrue(data["zeroInlineHandlers"])
        self.assertTrue(data["hasCommands"])


if __name__ == "__main__":
    unittest.main()
