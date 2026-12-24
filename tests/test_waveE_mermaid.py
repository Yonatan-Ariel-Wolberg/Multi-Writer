"""
Wave E Comprehensive Regression Suite — Offline Mermaid-to-SVG Renderer,
Preview/LaTeX/EPUB Wiring, Thesis .mmd Stress Benchmark, and Portrait<->Landscape
Section-Break Round-Tripping.
"""

import ast
import glob
import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from unittest import mock

from multi_writer.editors.live_preview import PreviewRenderer
from multi_writer.export.epub_fountain import Epub3Exporter
from multi_writer.export.exporter import ManuscriptExporter
from multi_writer.export.mermaid_renderer import (
    MermaidRenderer,
    OKABE_ITO_LIGHT,
    _diagram_uid,
    _parse_flowchart,
    _render_flowchart_svg,
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THESIS_MMD_DIR = "/home/ywolberg/CNV-Caller-Combiner-phd-thesis/figures/callers/mmd"


def _assert_valid_svg(test_case: unittest.TestCase, svg_str: str) -> ET.Element:
    test_case.assertIn("<svg", svg_str)
    test_case.assertIn('xmlns="http://www.w3.org/2000/svg"', svg_str)
    test_case.assertIn("viewBox=", svg_str)
    root = ET.fromstring(svg_str)
    test_case.assertTrue(root.tag.endswith("svg"))
    vb_parts = (root.attrib.get("viewBox") or "").split()
    test_case.assertEqual(len(vb_parts), 4, f"Invalid viewBox: {root.attrib.get('viewBox')}")
    test_case.assertGreater(float(vb_parts[2]), 0.0)
    test_case.assertGreater(float(vb_parts[3]), 0.0)
    return root


class TestMermaidSixFamiliesCore(unittest.TestCase):
    """Validates all 6 core Mermaid diagram families in pure Python offline SVG."""

    def test_flowchart_nested_subgraphs_styles_shapes_quoted_and_chained_edges(self):
        code = r'''flowchart TD
    classDef highlight fill:#fef08a,stroke:#ca8a04,stroke-width:2.5px,color:#422006,font-weight:bold
    subgraph Outer ["Stage 1: Upstream Ingestion"]
        subgraph Inner ["QC Sub-Pipeline"]
            A(["Start (FASTQ)<br/>Batch #1"]) --> B[("Cohort DB")]
            B -->|valid| C{"Depth >= 25x?"}
        end
        D[["Subroutine<br/>Aligner"]]
    end
    E(("Hub"))
    F{{"Hexagon Step"}}:::highlight
    G[/"Input Stream"/]
    H[\"Output Stream"\]
    I("Rounded Filter")
    J["Final Report [v2]
Line 2 & Extra Info"]

    C -- Yes --> D --> E
    C -.->|Retry| A
    E & F ==> G --- H --> I --> J
    J --> J
    class D,E highlight
    style J fill:#dbeafe,stroke:#1d4ed8,stroke-width:2px,color:#1e3a8a
'''
        info = MermaidRenderer.inspect_diagram(code)
        self.assertEqual(info["diagram_type"], "flowchart")
        self.assertEqual(info["nodes"], 10)
        self.assertEqual(info["subgraphs"], 2)
        self.assertGreaterEqual(info["edges"], 10)

        svg = MermaidRenderer.render_svg(code, theme="light", prefer_mmdc=False)
        _assert_valid_svg(self, svg)

        # Subgraphs & titles rendered
        self.assertIn("Stage 1: Upstream Ingestion", svg)
        self.assertIn("QC Sub-Pipeline", svg)
        # Quoted multiline & special chars escaped cleanly
        self.assertIn("Final Report [v2]", svg)
        self.assertIn("Line 2 &amp; Extra Info", svg)
        self.assertIn("Depth &gt;= 25x?", svg)
        # Edge labels present
        self.assertIn("valid", svg)
        self.assertIn("Yes", svg)
        self.assertIn("Retry", svg)
        # classDef + class + ::: + style overrides applied
        self.assertIn('fill="#fef08a"', svg)
        self.assertIn('stroke="#ca8a04"', svg)
        self.assertIn('fill="#dbeafe"', svg)
        self.assertIn('stroke="#1d4ed8"', svg)
        # Shape primitives present (diamond/hexagon/parallelogram polygons, circle, cylinder ellipse)
        self.assertIn("<polygon", svg)
        self.assertIn("<circle", svg)
        self.assertIn("<ellipse", svg)

        # Verify all 5 flowchart directions produce valid SVG
        for direction in ("TD", "TB", "BT", "LR", "RL"):
            dir_svg = MermaidRenderer.render_svg(
                f"graph {direction}\nA[One]-->B[Two]-->C[Three]\n",
                prefer_mmdc=False,
            )
            _assert_valid_svg(self, dir_svg)
            self.assertIn("One", dir_svg)
            self.assertIn("Three", dir_svg)

    def test_sequence_diagram_actors_notes_frames_and_activations(self):
        code = """sequenceDiagram
    actor Clin as Clinical Geneticist
    participant Pipe as CNV-Caller-Combiner
    participant DB as Cohort SQLite

    Clin->>+Pipe: Submit WES Trio
    Note right of Pipe: Validate BAM & BED
    loop Per Caller
        Pipe->>DB: Write candidate intervals
        DB-->>Pipe: Acknowledge row count
    end
    alt Pathogenic hit found
        Pipe-->>Clin: Emit ACMG Tier 1 report
    else Benign only
        Pipe->>Pipe: Log negative audit
        Pipe-->>-Clin: Emit negative summary
    end
    opt Orthogonal QC
        Note over Clin,DB: Verify MLPA / CMA confirmation
    end
"""
        info = MermaidRenderer.inspect_diagram(code)
        self.assertEqual(info["diagram_type"], "sequenceDiagram")
        self.assertEqual(info["nodes"], 3)
        self.assertGreaterEqual(info["edges"], 6)
        self.assertEqual(info["subgraphs"], 3)

        svg = MermaidRenderer.render_svg(code, theme="light", prefer_mmdc=False)
        _assert_valid_svg(self, svg)
        self.assertIn("Clinical Geneticist", svg)
        self.assertIn("CNV-Caller-Combiner", svg)
        self.assertIn("Cohort SQLite", svg)
        self.assertIn("Submit WES Trio", svg)
        self.assertIn("LOOP", svg)
        self.assertIn("ALT", svg)
        self.assertIn("OPT", svg)
        self.assertIn("Verify MLPA / CMA confirmation", svg)

    def test_state_diagram_v2_composite_and_pseudostates(self):
        code = """stateDiagram-v2
    [*] --> Queued
    state "Running Pipeline" as Running {
        [*] --> Calling
        Calling --> Merging : 8 callers done
        Merging --> [*]
    }
    Queued --> Running : SLURM dispatch
    Running --> Failed : OOM error
    Running --> Complete : exit 0
    Complete : Verified SQLite & VCF
    Failed --> [*]
    Complete --> [*]
"""
        info = MermaidRenderer.inspect_diagram(code)
        self.assertEqual(info["diagram_type"], "stateDiagram-v2")
        self.assertGreaterEqual(info["nodes"], 6)
        self.assertEqual(info["subgraphs"], 1)

        svg = MermaidRenderer.render_svg(code, theme="light", prefer_mmdc=False)
        _assert_valid_svg(self, svg)
        self.assertIn("Running Pipeline", svg)
        self.assertIn("Calling", svg)
        self.assertIn("Merging", svg)
        self.assertIn("SLURM dispatch", svg)
        self.assertIn("Verified SQLite &amp; VCF", svg)
        self.assertIn("<circle", svg)

    def test_class_diagram_compartments_stereotypes_and_relationships(self):
        code = """classDiagram
    class CallerBase {
        <<abstract>>
        +String name
        -float threshold
        +call_cnvs(bam) List
    }
    class ExomeDepth {
        +float bf_min
        +run_hmm() VCF
    }
    class EnsemblePipeline {
        +int min_callers
        +merge() ConsensusVCF
    }
    class CohortMetadata {
        +String cohort_id
    }
    CallerBase <|-- ExomeDepth : implements
    EnsemblePipeline "1" *-- "1..*" CallerBase : orchestrates
    EnsemblePipeline o-- CohortMetadata : references
    ExomeDepth --> CohortMetadata : reads
"""
        info = MermaidRenderer.inspect_diagram(code)
        self.assertEqual(info["diagram_type"], "classDiagram")
        self.assertEqual(info["nodes"], 4)
        self.assertEqual(info["edges"], 4)

        svg = MermaidRenderer.render_svg(code, theme="light", prefer_mmdc=False)
        _assert_valid_svg(self, svg)
        self.assertIn("CallerBase", svg)
        self.assertIn("«abstract»", svg)
        self.assertIn("+call_cnvs(bam) List", svg)
        self.assertIn("ExomeDepth", svg)
        self.assertIn("orchestrates", svg)
        self.assertIn("1..*", svg)

    def test_er_diagram_entities_attributes_and_crows_foot_cardinality(self):
        code = """erDiagram
    SAMPLE {
        string sample_id PK
        string family_id FK
        float mean_depth
    }
    CNV_CALL {
        int call_id PK
        string sample_id FK
        string svtype
        float catboost_prob
    }
    ACMG_TIER {
        int tier_id PK
        string classification
    }
    SAMPLE ||--o{ CNV_CALL : generates
    CNV_CALL }o--|| ACMG_TIER : classified_as
    SAMPLE ||--|| ACMG_TIER : summarizes
"""
        info = MermaidRenderer.inspect_diagram(code)
        self.assertEqual(info["diagram_type"], "erDiagram")
        self.assertEqual(info["nodes"], 3)
        self.assertEqual(info["edges"], 3)

        svg = MermaidRenderer.render_svg(code, theme="light", prefer_mmdc=False)
        _assert_valid_svg(self, svg)
        self.assertIn("SAMPLE", svg)
        self.assertIn("CNV_CALL", svg)
        self.assertIn("catboost_prob", svg)
        self.assertIn("PK", svg)
        self.assertIn("generates", svg)
        self.assertIn("classified_as", svg)

    def test_pie_chart_arcs_okabe_ito_palette_and_single_slice_edge_case(self):
        code = """pie showData title CNV Variant Classification
    "Pathogenic" : 45
    "Likely Pathogenic" : 25
    "VUS" : 20
    "Benign" : 10
"""
        info = MermaidRenderer.inspect_diagram(code)
        self.assertEqual(info["diagram_type"], "pie")
        self.assertEqual(info["nodes"], 4)

        svg = MermaidRenderer.render_svg(code, theme="light", prefer_mmdc=False)
        _assert_valid_svg(self, svg)
        self.assertIn("CNV Variant Classification", svg)
        self.assertIn("Pathogenic (45, 45.0%)", svg)
        self.assertIn("45%", svg)
        # Elliptical/circular SVG arc command present
        self.assertRegex(svg, r'<path d="M [0-9.]+ [0-9.]+ L [0-9.]+ [0-9.]+ A ')
        # Okabe-Ito colors applied
        self.assertIn(OKABE_ITO_LIGHT[0], svg)
        self.assertIn(OKABE_ITO_LIGHT[1], svg)

        # Single-slice 100% pie chart must render as valid circle without degenerate arc
        single_svg = MermaidRenderer.render_svg('pie title Solo\n"All" : 100\n', prefer_mmdc=False)
        _assert_valid_svg(self, single_svg)
        self.assertIn("<circle", single_svg)
        self.assertIn("100%", single_svg)

    def test_themes_xss_escaping_and_mmdc_fallback(self):
        xss_flow = (
            'flowchart LR\n'
            '    A["<script>alert(1)</script> & <img src=x onerror=alert(2)>"] -->|<b>lbl</b>| B["Safe\x00Node"]\n'
            '    style A fill:#fff" onload="alert(3),stroke:#123456\n'
        )
        for theme in ("light", "dark", "sepia"):
            svg = MermaidRenderer.render_svg(xss_flow, theme=theme, prefer_mmdc=False)
            _assert_valid_svg(self, svg)
            self.assertNotIn("<script", svg.lower())
            self.assertNotIn("<img", svg.lower())
            self.assertNotIn("onload=", svg.lower())
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", svg)
            self.assertIn("&lt;b&gt;lbl&lt;/b&gt;", svg)

        # Dark and sepia themes emit distinct canvas background colors
        dark_svg = MermaidRenderer.render_svg("graph LR\nA-->B\n", theme="dark", prefer_mmdc=False)
        sepia_svg = MermaidRenderer.render_svg("graph LR\nA-->B\n", theme="sepia", prefer_mmdc=False)
        self.assertIn("#0f172a", dark_svg)
        self.assertIn("#faf4e6", sepia_svg)

        # Mock broken local mmdc binary -> clean fallback to pure-Python renderer
        with mock.patch("multi_writer.export.mermaid_renderer.shutil.which", return_value="/nonexistent/mmdc"):
            with mock.patch(
                "multi_writer.export.mermaid_renderer.subprocess.run",
                side_effect=OSError("mmdc crashed"),
            ):
                fallback_svg = MermaidRenderer.render_svg("graph TD\nX[Alpha] --> Y[Beta]\n", prefer_mmdc=True)
        _assert_valid_svg(self, fallback_svg)
        self.assertIn("Alpha", fallback_svg)
        self.assertIn("Beta", fallback_svg)


class TestRealWorldThesisMmdBenchmark(unittest.TestCase):
    """Strictly read-only stress test over all PhD thesis caller workflow .mmd files."""

    @unittest.skipUnless(os.path.isdir(THESIS_MMD_DIR), "Thesis .mmd directory not present in this CI environment")
    def test_all_thesis_caller_mmd_files_render_valid_overlap_free_svg(self):
        mmd_files = sorted(glob.glob(os.path.join(THESIS_MMD_DIR, "*.mmd")))
        self.assertGreaterEqual(len(mmd_files), 8, "Expected all 8 caller .mmd files in thesis directory")

        for mmd_path in mmd_files:
            fname = os.path.basename(mmd_path)
            with open(mmd_path, "r", encoding="utf-8") as fh:
                code = fh.read()

            info = MermaidRenderer.inspect_diagram(code)
            self.assertEqual(info["diagram_type"], "flowchart", fname)
            self.assertGreater(info["nodes"], 10, f"Too few nodes parsed in {fname}: {info}")
            self.assertGreater(info["subgraphs"], 3, f"Too few subgraphs parsed in {fname}: {info}")
            self.assertGreater(info["edges"], 10, f"Too few edges parsed in {fname}: {info}")

            svg = MermaidRenderer.render_svg(code, theme="light", prefer_mmdc=False)
            _assert_valid_svg(self, svg)

            # Geometric overlap and subgraph containment audit
            ast_obj = _parse_flowchart(code)
            _render_flowchart_svg(ast_obj, "light", _diagram_uid(code, "light"))
            nodes = list(ast_obj.nodes.values())
            for i in range(len(nodes)):
                for j in range(i + 1, len(nodes)):
                    a, b = nodes[i], nodes[j]
                    overlap = (
                        a.x < b.x + b.width
                        and a.x + a.width > b.x
                        and a.y < b.y + b.height
                        and a.y + a.height > b.y
                    )
                    self.assertFalse(overlap, f"Node overlap in {fname}: {a.id} vs {b.id}")

            sgs = list(ast_obj.subgraphs.values())
            for i in range(len(sgs)):
                for j in range(i + 1, len(sgs)):
                    a, b = sgs[i], sgs[j]
                    if a.parent_id == b.parent_id:
                        overlap = (
                            a.x < b.x + b.width
                            and a.x + a.width > b.x
                            and a.y < b.y + b.height
                            and a.y + a.height > b.y
                        )
                        self.assertFalse(overlap, f"Sibling subgraph overlap in {fname}: {a.id} vs {b.id}")

            for nd in nodes:
                if nd.subgraph_id:
                    sg = ast_obj.subgraphs[nd.subgraph_id]
                    self.assertGreaterEqual(nd.x, sg.x - 0.5, f"{fname}: {nd.id} left of {sg.id}")
                    self.assertGreaterEqual(nd.y, sg.y - 0.5, f"{fname}: {nd.id} above {sg.id}")
                    self.assertLessEqual(nd.x + nd.width, sg.x + sg.width + 0.5, f"{fname}: {nd.id} right of {sg.id}")
                    self.assertLessEqual(nd.y + nd.height, sg.y + sg.height + 0.5, f"{fname}: {nd.id} below {sg.id}")


class TestPreviewLatexEpubAndLandscapeWiring(unittest.TestCase):
    """Tests PreviewRenderer, ManuscriptExporter LaTeX/Overleaf, Epub3Exporter, and Landscape section breaks."""

    def test_live_preview_inline_svg_and_section_break_badges(self):
        md = (
            "# Methods\n\n"
            "```mermaid\n"
            "pie title Variant Breakdown\n"
            '    "DEL" : 60\n'
            '    "DUP" : 40\n'
            "```\n\n"
            "<!-- section:landscape -->\n\n"
            "Wide comparison table here.\n\n"
            "<!-- section:portrait -->\n\n"
            "```markdown\n"
            "<!-- section:landscape -->\n"
            "```\n\n"
            "```mermaid\n"
            "graph LR\n"
            '    X["<script>evil()</script>"] --> Y[Done]\n'
            "```\n"
        )
        rendered = PreviewRenderer.render(md, title="Wave E Preview", dark_mode=True)

        # Inline server-side rendered vector SVGs present inside .mermaid-rendered
        self.assertIn('<div class="mermaid-rendered"><svg xmlns="http://www.w3.org/2000/svg"', rendered)
        self.assertIn("Variant Breakdown", rendered)
        self.assertIn("#0f172a", rendered)  # dark theme synced into SVG
        # Compatibility backup retained inertly inside <template>
        self.assertIn('<pre class="mermaid">', rendered)
        self.assertIn("window.mermaid = mermaid", rendered)
        # XSS escaped in SVG & HTML
        self.assertNotIn("<script>evil()</script>", rendered)
        self.assertIn("&lt;script&gt;evil()&lt;/script&gt;", rendered)
        # Visual section-break badges rendered exactly once each (not inside code fence!)
        self.assertEqual(rendered.count("── Section Break: Landscape Page ──"), 1)
        self.assertEqual(rendered.count("── Section Break: Portrait Page ──"), 1)
        self.assertIn("&lt;!-- section:landscape --&gt;", rendered)

    def test_extract_and_replace_mermaid_blocks_markdown_and_latex(self):
        md = (
            "# Pipeline\n\n"
            "```mermaid\n"
            "flowchart TD\n"
            "    A[BAM] --> B[VCF]\n"
            "```\n"
        )
        with tempfile.TemporaryDirectory(prefix="mw_we_extract_") as td:
            md_out, md_assets = MermaidRenderer.extract_and_replace_mermaid_blocks(
                md, td, prefix="diag", fmt="markdown"
            )
            self.assertEqual(len(md_assets), 1)
            self.assertTrue(md_assets[0].endswith("diag_01.svg"))
            self.assertTrue(os.path.isfile(md_assets[0]))
            self.assertIn("![Workflow Diagram 1](diag_01.svg)", md_out)
            with open(md_assets[0], "r", encoding="utf-8") as fh:
                _assert_valid_svg(self, fh.read())

            tex_dir = os.path.join(td, "tex_figs")
            tex_md, tex_assets = MermaidRenderer.extract_and_replace_mermaid_blocks(
                md, tex_dir, prefix="mfig", fmt="latex"
            )
            self.assertIn(r"\begin{figure}[htbp]", tex_md)
            self.assertIn(r"\includegraphics[width=0.92\linewidth]", tex_md)
            self.assertIn(r"\caption{Workflow Diagram 1}", tex_md)
            svg_files = [p for p in tex_assets if p.endswith(".svg")]
            png_files = [p for p in tex_assets if p.endswith(".png")]
            self.assertEqual(len(svg_files), 1)
            self.assertTrue(os.path.isfile(svg_files[0]))
            # Verify 600-DPI PNG companion when Pillow or SVG rasterizer is present
            if png_files:
                with open(png_files[0], "rb") as fh:
                    self.assertTrue(fh.read(8).startswith(b"\x89PNG\r\n\x1a\n"))

    def test_latex_export_mermaid_assets_and_overleaf_zip(self):
        md = (
            "# Architecture\n\n"
            "```mermaid\n"
            "sequenceDiagram\n"
            "    User->>Server: Upload\n"
            "    Server-->>User: OK\n"
            "```\n"
        )
        # 1. String-only export_latex() stays side-effect free (backwards compatible)
        str_tex = ManuscriptExporter.export_latex(md, title="String Only")
        self.assertIn(r"\begin{lstlisting}", str_tex)

        # 2. export_latex() with output_path renders SVG + 600-DPI PNG & emits LaTeX figure
        with tempfile.TemporaryDirectory(prefix="mw_we_tex_") as td:
            tex_path = os.path.join(td, "paper.tex")
            tex_out = ManuscriptExporter.export_latex(md, output_path=tex_path, title="Paper")
            self.assertTrue(os.path.isfile(tex_path))
            self.assertTrue(os.path.isfile(os.path.join(td, "mermaid_fig_01.svg")))
            self.assertIn(r"\begin{figure}[htbp]", tex_out)
            self.assertIn(r"\includegraphics[width=0.92\linewidth]", tex_out)
            self.assertNotIn("```mermaid", tex_out)

            # 3. Dedicated helper export_latex_with_mermaid_assets()
            sub_dir = os.path.join(td, "bundle")
            res = ManuscriptExporter.export_latex_with_mermaid_assets(md, sub_dir, title="Bundled")
            self.assertTrue(os.path.isfile(res["tex_path"]))
            self.assertEqual(len(res["svg_assets"]), 1)
            self.assertTrue(os.path.isfile(res["svg_assets"][0]))
            self.assertIn(r"\begin{figure}[htbp]", res["tex_content"])

            # 4. Overleaf .zip bundles rendered Mermaid figures
            zip_path = os.path.join(td, "overleaf.zip")
            ManuscriptExporter.export_overleaf_package(md, zip_path, title="Overleaf")
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("main.tex", names)
                self.assertIn("figures/mermaid_fig_01.svg", names)
                _assert_valid_svg(self, zf.read("figures/mermaid_fig_01.svg").decode("utf-8"))
                main_tex = zf.read("main.tex").decode("utf-8")
                self.assertIn(r"\includegraphics[width=0.92\linewidth]{figures/mermaid_fig_01", main_tex)

    def test_landscape_portrait_section_break_latex_roundtrip_and_autoclose(self):
        md = (
            "# Results\n\n"
            "Portrait introduction paragraph.\n\n"
            "<!-- section:landscape -->\n\n"
            "| Caller | Recall | Precision |\n"
            "| --- | --- | --- |\n"
            "| Ensemble | 0.96 | 0.94 |\n\n"
            "<!-- section:portrait -->\n\n"
            "Portrait conclusion paragraph.\n"
        )
        tex = ManuscriptExporter.export_latex(md, title="Landscape Study", author="Y. Wolberg")
        self.assertIn(r"\usepackage{pdflscape}", tex)
        self.assertIn(r"\begin{landscape}", tex)
        self.assertIn(r"\end{landscape}", tex)
        self.assertIn(r"\begin{tabular}", tex)
        self.assertIn("Ensemble & 0.96 & 0.94", tex)

        # Round-trip import_latex() -> export_latex() preserves markers, inner table, and single pdflscape
        reimported = ManuscriptExporter.import_latex(tex)
        rt_md = reimported["content"]
        self.assertIn("<!-- section:landscape -->", rt_md)
        self.assertIn("<!-- section:portrait -->", rt_md)
        self.assertIn("| Ensemble | 0.96 | 0.94 |", rt_md)

        tex2 = ManuscriptExporter.export_latex(rt_md, latex_envelope=reimported["envelope"])
        self.assertEqual(tex2.count(r"\usepackage{pdflscape}"), 1)
        self.assertEqual(tex2.count(r"\begin{landscape}"), 1)
        self.assertEqual(tex2.count(r"\end{landscape}"), 1)
        self.assertIn("Ensemble & 0.96 & 0.94", tex2)

        # Auto-close unclosed <!-- section:landscape --> before \end{document}
        unclosed_md = "# Wide Appendix\n\n<!-- section:landscape -->\n\nWide content without closing tag.\n"
        unclosed_tex = ManuscriptExporter.export_latex(unclosed_md)
        self.assertIn(r"\usepackage{pdflscape}", unclosed_tex)
        self.assertEqual(unclosed_tex.count(r"\begin{landscape}"), 1)
        self.assertEqual(unclosed_tex.count(r"\end{landscape}"), 1)
        self.assertLess(unclosed_tex.index(r"\end{landscape}"), unclosed_tex.index(r"\end{document}"))

        # Plain portrait document must NOT inject unused \usepackage{pdflscape}
        plain_tex = ManuscriptExporter.export_latex("# Portrait Only\n\nRegular text.\n")
        self.assertNotIn("pdflscape", plain_tex)

    def test_epub3_export_packages_mermaid_svgs_with_valid_xhtml5_and_opf(self):
        chapters = [
            {
                "title": "System Architecture",
                "content": (
                    "The workflow processes samples in three stages.\n\n"
                    "```mermaid\n"
                    "flowchart LR\n"
                    '    subgraph Core ["Pipeline"]\n'
                    "        A[BAM] --> B[Callers] --> C[Consensus]\n"
                    "    end\n"
                    "```\n\n"
                    "```mermaid\n"
                    "pie title Call Distribution\n"
                    '    "DEL" : 55\n'
                    '    "DUP" : 45\n'
                    "```\n"
                ),
            }
        ]
        with tempfile.TemporaryDirectory(prefix="mw_we_epub_") as td:
            epub_path = os.path.join(td, "diagrams.epub")
            Epub3Exporter.export_epub(
                chapters,
                epub_path,
                title="Diagrams Monograph",
                author="Y. Wolberg",
            )
            self.assertTrue(os.path.isfile(epub_path))

            with zipfile.ZipFile(epub_path, "r") as zf:
                infos = zf.infolist()
                self.assertEqual(infos[0].filename, "mimetype")
                self.assertEqual(infos[0].compress_type, zipfile.ZIP_STORED)

                names = set(zf.namelist())
                self.assertIn("OEBPS/images/mermaid_001.svg", names)
                self.assertIn("OEBPS/images/mermaid_002.svg", names)

                # Every XML, OPF, XHTML, NCX, and SVG file must parse strictly as valid XML
                for m in names:
                    if m.endswith((".xml", ".opf", ".xhtml", ".ncx", ".svg")):
                        ET.fromstring(zf.read(m))

                opf = zf.read("OEBPS/content.opf").decode("utf-8")
                self.assertIn('href="images/mermaid_001.svg" media-type="image/svg+xml"', opf)
                self.assertIn('href="images/mermaid_002.svg" media-type="image/svg+xml"', opf)

                ch1 = zf.read("OEBPS/chapter_001.xhtml").decode("utf-8")
                self.assertIn('<figure class="epub-figure epub-mermaid"><img src="images/mermaid_001.svg"', ch1)
                self.assertIn('<figure class="epub-figure epub-mermaid"><img src="images/mermaid_002.svg"', ch1)
                self.assertNotIn("flowchart LR", ch1)

            # Device preview HTML also renders inline SVG for Mermaid blocks
            preview_html = Epub3Exporter.render_book_device_preview_html(chapters, device="tablet")
            self.assertIn('<svg xmlns="http://www.w3.org/2000/svg"', preview_html)
            self.assertIn("Call Distribution", preview_html)


class TestZeroSilentExceptPassInOwnedFiles(unittest.TestCase):
    """AST invariant: zero silent `except ...: pass` blocks in Wave E owned production modules."""

    OWNED_MODULES = (
        "multi_writer/export/mermaid_renderer.py",
        "multi_writer/editors/live_preview.py",
        "multi_writer/export/exporter.py",
        "multi_writer/export/epub_fountain.py",
    )

    def test_no_silent_except_pass_in_owned_modules(self):
        offenders = []
        for rel in self.OWNED_MODULES:
            fpath = os.path.join(REPO_ROOT, rel)
            with open(fpath, "r", encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        offenders.append(f"{rel}:{node.lineno}")
        self.assertEqual(offenders, [], f"Silent except:pass found: {offenders}")


if __name__ == "__main__":
    unittest.main()
