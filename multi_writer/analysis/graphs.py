"""
Multi-Writer — Offline Manuscript Analytics & Word-Count Charts
======================================================================
Module:       multi_writer.analysis.graphs
Layer:        Analysis
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib (html), multi_writer.core.project,
              multi_writer.data_studio.publication_plotter (Matplotlib/Seaborn)

Purpose:
    Computes per-document word counts across active manuscript scenes and
    chapters (`ManuscriptAnalytics`) and renders self-contained HTML charts for
    Multi-Writer's analytics panels via ``PublicationPlotterEngine`` (with a
    graceful zero-dependency inline SVG fallback when Matplotlib is absent and
    an explicit empty-state page for projects without prose documents).

Key Invariants & Design Notes:
    - Strict Air-Gap & Zero CDN Policy: Inline Matplotlib vector SVG needs no
      external assets, and optional Plotly exports pass ``include_plotlyjs=True``
      (never ``'cdn'``).
    - XSS Prevention: All chapter titles are XML/HTML-escaped cleanly before
      injection into SVG ``<text>``/``<title>`` tags or Plotly axis labels.
    - Honest Accounting: Excludes ``NON_MANUSCRIPT_TYPES``, trashed descendants,
      and ``is_unused`` drafts; never fabricates placeholder bars for empty books.
"""

from __future__ import annotations

import html
from typing import List, Tuple
from ..core.logging_utils import get_logger, log_suppressed
from ..core.project import MultiWriterProject
from ..data_studio.dataset import TabularDataset
from ..data_studio.publication_plotter import (
    PublicationPlotConfig,
    PublicationPlotterEngine,
)

_logger = get_logger("analysis.graphs")


class ManuscriptAnalytics:
    @staticmethod
    def _collect_manuscript_word_counts(project: MultiWriterProject) -> Tuple[List[str], List[int]]:
        """Collects (title, word_count) pairs for active manuscript documents, excluding Trash & non-manuscript entities."""
        chapter_names: List[str] = []
        word_counts: List[int] = []
        trash_id = project.get_trash_folder_id()

        for item_id, item in project.items.items():
            # Exclude non-manuscript binder types (research, character/location dossiers, folders).
            if item.type in MultiWriterProject.NON_MANUSCRIPT_TYPES:
                continue
            # Exclude items inside Trash so deleted scenes never inflate manuscript totals.
            if trash_id and project.is_descendant(trash_id, item_id):
                continue
            # Exclude drafts explicitly flagged as unused/archived by the author.
            if getattr(item, "is_unused", False):
                continue
            chapter_names.append(item.title or "Untitled")
            word_counts.append(project.get_word_count(item_id))

        return chapter_names, word_counts

    @staticmethod
    def _render_stdlib_svg_fallback(chapter_names: List[str], word_counts: List[int]) -> str:
        """Pure-stdlib SVG fallback when Matplotlib is unavailable."""
        max_words = max(1, max(word_counts))
        chart_h = 300
        bar_w = max(24, min(60, int(680 / max(1, len(chapter_names)) - 10)))
        svg_w = max(760, len(chapter_names) * (bar_w + 10) + 80)
        svg_bars = []

        for i, (name, count) in enumerate(zip(chapter_names, word_counts)):
            h = int((count / max_words) * 200)
            x = i * (bar_w + 10) + 40
            y = chart_h - h - 40
            trunc_name = (name[:10] + "..") if len(name) > 10 else name
            safe_name = html.escape(trunc_name)
            safe_full = html.escape(name)
            svg_bars.append(
                f'<rect x="{x}" y="{y}" width="{bar_w}" height="{h}" fill="#0072B2" rx="4">'
                f'<title>{safe_full}: {count} words</title></rect>'
            )
            svg_bars.append(
                f'<text x="{x + bar_w // 2}" y="{y - 5}" text-anchor="middle" '
                f'font-size="11" fill="#1e293b">{count}</text>'
            )
            svg_bars.append(
                f'<text x="{x + bar_w // 2}" y="{chart_h - 20}" text-anchor="middle" '
                f'font-size="10" fill="#64748b">{safe_name}</text>'
            )

        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_w}" height="{chart_h}" '
            f'style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px;">'
            f'{"".join(svg_bars)}</svg>'
        )

    @classmethod
    def _render_svg_chart_html(cls, chapter_names: List[str], word_counts: List[int]) -> str:
        """Renders a strictly escaped, 100% offline responsive SVG bar chart via PublicationPlotterEngine."""
        svg_markup = ""
        if PublicationPlotterEngine.is_available():
            try:
                ds = TabularDataset(
                    "ManuscriptWordCounts",
                    ["Document", "Words"],
                    [[str(name), int(cnt)] for name, cnt in zip(chapter_names, word_counts)],
                )
                cfg = PublicationPlotConfig(
                    chart_type="bar",
                    x_col="Document",
                    y_col="Words",
                    agg_func="sum",
                    title="Manuscript Word Count Distribution",
                    x_label="Scenes & Chapters",
                    y_label="Word Count",
                    palette="bioinformatics",
                    show_grid=True,
                    show_labels=True,
                    label_fmt="{:,.0f}",
                    width_mm=170.0,
                    height_mm=85.0,
                )
                svg_markup = PublicationPlotterEngine.render_svg(ds, cfg)
            except Exception as exc:
                log_suppressed(_logger, "PublicationPlotterEngine manuscript chart failed; using stdlib fallback", exc)
                svg_markup = ""

        if not svg_markup:
            svg_markup = cls._render_stdlib_svg_fallback(chapter_names, word_counts)

        return (
            "<!DOCTYPE html>\n<html>\n<head><meta charset=\"utf-8\">"
            "<style>body { font-family: sans-serif; text-align: center; padding: 20px; background: #ffffff; }"
            "svg { max-width: 100%; height: auto; }</style></head>\n"
            f"<body>\n    <h3>Manuscript Word Count Distribution</h3>\n    {svg_markup}\n</body>\n</html>\n"
        )

    @classmethod
    def generate_chapter_chart_html(cls, project: MultiWriterProject, use_plotly: bool = False) -> str:
        """
        Generates a 100% offline HTML chart showing word counts per manuscript scene/chapter.
        Never fabricates placeholder bars for empty projects and never loads external CDNs.
        """
        chapter_names, word_counts = cls._collect_manuscript_word_counts(project)

        if not chapter_names:
            return (
                "<!DOCTYPE html>\n<html>\n<head><meta charset=\"utf-8\">"
                "<style>body { font-family: sans-serif; text-align: center; padding: 32px; color: #64748b; }</style></head>\n"
                "<body>\n    <h3>Manuscript Word Count Distribution</h3>\n"
                "    <p>No manuscript documents available yet. Add a chapter or scene to view word count analytics.</p>\n"
                "</body>\n</html>\n"
            )

        if use_plotly:
            try:
                import plotly.graph_objects as go

                safe_names = [html.escape(n) for n in chapter_names]
                fig = go.Figure(
                    data=[
                        go.Bar(
                            x=safe_names,
                            y=word_counts,
                            marker_color="#0072B2",
                            text=word_counts,
                            textposition="auto",
                        )
                    ]
                )
                fig.update_layout(
                    title="Manuscript Word Count Distribution",
                    xaxis_title="Scenes & Chapters",
                    yaxis_title="Word Count",
                    template="plotly_white",
                    margin=dict(l=40, r=40, t=50, b=80),
                    xaxis_tickangle=-45,
                )
                return fig.to_html(include_plotlyjs=True)
            except Exception as exc:
                log_suppressed(_logger, "Optional Plotly chart unavailable; falling back to PublicationPlotterEngine SVG", exc)

        return cls._render_svg_chart_html(chapter_names, word_counts)
