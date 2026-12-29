"""Unit tests for lossless bidirectional `.scriv` <-> Overleaf `.zip` structural mapping."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multiwriter.cli import main as cli_main  # noqa: E402
from multi_writer.core.scriv_overleaf import (  # noqa: E402
    META_SIDECAR_NAME,
    ScrivenerOverleafMapper,
    ScrivProjectTree,
    ScrivTreeNode,
    export_scriv_project_tree,
    load_scriv_project_tree,
)
from multi_writer.core.security import SecurityError  # noqa: E402


@contextlib.contextmanager
def _unprivileged_cli_ctx():
    """Simulate an unprivileged Windows user strictly for in-process CLI tests on
    elevated Windows CI runners (runneradmin) without weakening production guards.
    """
    if os.name == "nt":
        from multi_writer.core import doctor as _doctor_mod

        if _doctor_mod._is_windows_admin_default():
            with mock.patch.object(_doctor_mod, "_is_windows_admin_default", return_value=False):
                yield
            return
    yield


def _run_cli_json(argv):
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with _unprivileged_cli_ctx(), contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = cli_main(argv)
    if rc != 0:
        raise AssertionError(f"CLI {argv} exited with {rc}: stdout={out_buf.getvalue()!r} stderr={err_buf.getvalue()!r}")
    return json.loads(out_buf.getvalue())


class TestScrivenerOverleafMapper(unittest.TestCase):
    def test_academic_roundtrip_preserves_hierarchy_metadata_and_excludes_trash(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_scriv_ol_acad_") as td:
            src_scriv = os.path.join(td, "thesis_src.scriv")
            mid_zip = os.path.join(td, "thesis_overleaf.zip")
            dst_scriv = os.path.join(td, "thesis_rt.scriv")

            tree = ScrivProjectTree(
                title="PhD Thesis Draft",
                draft=[
                    ScrivTreeNode(
                        uuid="FM-FOLDER-1",
                        item_type="Folder",
                        title="Front Matter",
                        children=[
                            ScrivTreeNode(
                                uuid="FM-ABS-1",
                                item_type="Text",
                                title="Abstract",
                                synopsis="250-word abstract",
                                notes="Keep zero citations",
                                label="Final",
                                status="Revised",
                                target_words=250,
                                markdown="This thesis improves exome CNV calling [@wolberg2026].",
                            )
                        ],
                    ),
                    ScrivTreeNode(
                        uuid="CH-1",
                        item_type="Folder",
                        title="Chapter 1: Introduction",
                        synopsis="Intro overview",
                        label="Chapter",
                        status="First Draft",
                        children=[
                            ScrivTreeNode(
                                uuid="SEC-1-1",
                                item_type="Text",
                                title="Background",
                                synopsis="Clinical motivation",
                                notes="Verify DDD-Africa counts",
                                label="Scene",
                                status="Revised",
                                target_words=1200,
                                markdown="Exome sequencing detects **copy number variation**.",
                            ),
                            ScrivTreeNode(
                                uuid="SEC-1-2",
                                item_type="Text",
                                title="Scratchpad Unused",
                                include_in_compile=False,
                                synopsis="Cut scene",
                                markdown="Do not include this draft paragraph in PDF.",
                            ),
                        ],
                    ),
                    ScrivTreeNode(
                        uuid="APP-FOLDER",
                        item_type="Folder",
                        title="Appendices",
                        children=[
                            ScrivTreeNode(
                                uuid="APP-A",
                                item_type="Text",
                                title="Appendix A: Tables",
                                markdown="Supplementary evaluation metrics.",
                            )
                        ],
                    ),
                ],
                research=[
                    ScrivTreeNode(
                        uuid="RES-NOTE-1",
                        item_type="Text",
                        title="Supervisor Notes",
                        include_in_compile=False,
                        markdown="Confirm ethics clearance M2502103.",
                    )
                ],
                trash=[
                    ScrivTreeNode(
                        uuid="TRASH-1",
                        item_type="Text",
                        title="Deleted Secret",
                        include_in_compile=False,
                        markdown="MUST NEVER APPEAR IN OVERLEAF ZIP",
                    )
                ],
                research_binary_files=[
                    ("figures/roc.png", b"\x89PNG\r\n\x1a\nFAKE"),
                    ("references.bib", b"@article{wolberg2026,title={CNV}}"),
                ],
            )
            export_scriv_project_tree(tree, src_scriv)

            rep1 = ScrivenerOverleafMapper.scriv_to_overleaf_zip(src_scriv, mid_zip, mode="auto")
            self.assertEqual(rep1["mode"], "academic")
            self.assertEqual(rep1["frontmatter_items"], 1)
            self.assertEqual(rep1["chapters"], 1)
            self.assertEqual(rep1["scenes"], 1)
            self.assertEqual(rep1["appendix_items"], 1)
            self.assertEqual(rep1["excluded_items"], 1)

            with zipfile.ZipFile(mid_zip, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("main.tex", names)
                self.assertIn("preamble.tex", names)
                self.assertIn("frontmatter/01_abstract.tex", names)
                self.assertIn("chapters/ch01_chapter_1_introduction.tex", names)
                self.assertIn("chapters/ch01_chapter_1_introduction/sec01_background.tex", names)
                self.assertIn("unused/sec02_scratchpad_unused.tex", names)
                self.assertIn("appendices/app01_appendix_a_tables.tex", names)
                self.assertIn("figures/roc.png", names)
                self.assertIn("references.bib", names)
                self.assertIn(META_SIDECAR_NAME, names)
                for n in names:
                    self.assertNotIn(b"MUST NEVER APPEAR", zf.read(n))

            rep2 = ScrivenerOverleafMapper.overleaf_zip_to_scriv(mid_zip, dst_scriv, mode="auto")
            self.assertEqual(rep2["mode"], "academic")
            self.assertTrue(rep2["metadata_preserved"])
            self.assertEqual(rep2["frontmatter_items"], 1)
            self.assertEqual(rep2["chapters"], 1)
            self.assertEqual(rep2["appendix_items"], 1)

            rt = load_scriv_project_tree(dst_scriv)
            self.assertEqual(rt.title, "PhD Thesis Draft")
            self.assertEqual(rt.draft[0].title, "Front Matter")
            self.assertEqual(rt.draft[0].children[0].uuid, "FM-ABS-1")
            self.assertEqual(rt.draft[0].children[0].synopsis, "250-word abstract")
            self.assertEqual(rt.draft[0].children[0].notes, "Keep zero citations")
            self.assertEqual(rt.draft[1].title, "Chapter 1: Introduction")
            self.assertEqual(len(rt.draft[1].children), 2)
            self.assertTrue(rt.draft[1].children[0].include_in_compile)
            self.assertFalse(rt.draft[1].children[1].include_in_compile)
            self.assertTrue(any(n.title == "LaTeX-Build" for n in rt.research))
            self.assertTrue(any(p == "preamble.tex" for p, _ in rt.latex_build_files))

    def test_fiction_mode_uses_scenebreak_and_cli_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_scriv_ol_fict_") as td:
            src_scriv = os.path.join(td, "novel.scriv")
            mid_zip = os.path.join(td, "novel_overleaf.zip")
            dst_scriv = os.path.join(td, "novel_rt.scriv")

            tree = ScrivProjectTree(
                title="The Quantum Horizon",
                draft=[
                    ScrivTreeNode(
                        uuid="CH-FICT-1",
                        item_type="Folder",
                        title="Chapter One",
                        children=[
                            ScrivTreeNode(
                                uuid="SC-1",
                                item_type="Text",
                                title="Scene 1: Arrival",
                                synopsis="Elena steps off the train",
                                markdown='"We arrived before dawn," she said.',
                            ),
                            ScrivTreeNode(
                                uuid="SC-2",
                                item_type="Text",
                                title="Scene 2: The Blackout",
                                synopsis="Power grid fails",
                                markdown="The streetlights flickered and died.",
                            ),
                        ],
                    )
                ],
            )
            export_scriv_project_tree(tree, src_scriv)

            j1 = _run_cli_json(
                ["scriv", "to-overleaf", src_scriv, "-o", mid_zip, "--mode", "fiction", "--json"]
            )
            self.assertTrue(j1["ok"])
            self.assertEqual(j1["mode"], "fiction")

            with zipfile.ZipFile(mid_zip, "r") as zf:
                ch_tex = zf.read("chapters/ch01_chapter_one.tex").decode("utf-8")
                self.assertIn(r"\scenebreak", ch_tex)
                sc1_tex = zf.read("chapters/ch01_chapter_one/scene01_scene_1_arrival.tex").decode("utf-8")
                self.assertNotIn(r"\section{", sc1_tex)
                self.assertIn("% @scriv-scene: Scene 1: Arrival", sc1_tex)

            j2 = _run_cli_json(
                ["scriv", "from-overleaf", mid_zip, "-o", dst_scriv, "--json"]
            )
            self.assertTrue(j2["ok"])
            self.assertEqual(j2["mode"], "fiction")

            rt = load_scriv_project_tree(dst_scriv)
            self.assertEqual(len(rt.draft[0].children), 2)
            self.assertEqual(rt.draft[0].children[0].title, "Scene 1: Arrival")
            self.assertEqual(rt.draft[0].children[1].title, "Scene 2: The Blackout")

    def test_zip_slip_traversal_rejected_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_scriv_ol_sec_") as td:
            evil_zip = os.path.join(td, "evil.zip")
            out_scriv = os.path.join(td, "out.scriv")
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../escape.tex", "bad")
            with self.assertRaises(SecurityError):
                ScrivenerOverleafMapper.overleaf_zip_to_scriv(evil_zip, out_scriv)


if __name__ == "__main__":
    unittest.main()
