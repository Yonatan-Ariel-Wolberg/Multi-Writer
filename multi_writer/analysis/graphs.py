"""
Manuscript Analytics and 100% Offline Visual Charts.
Renders self-contained inline SVG word count distribution charts with strict HTML escaping,
zero external CDN calls, and honest empty-state handling.
"""

import html
from typing import List
from ..core.project import MultiWriterProject


class ManuscriptAnalytics:
    @staticmethod
    def _collect_manuscript_word_counts(project: MultiWriterProject):
        """Collects (title, word_count) pairs for active manuscript documents, excluding Trash & non-manuscript entities."""
        chapter_names: List[str] = []
        word_counts: List[int] = []
        trash_id = project.get_trash_folder_id()

        for item_id, item in project.items.items():
            if item.type in MultiWriterProject.NON_MANUSCRIPT_TYPES:
                continue
            if trash_id and project.is_descendant(trash_id, item_id):
                continue
            if getattr(item, "is_unused", False):
                continue
            chapter_names.append(item.title or "Untitled")
            word_counts.append(project.get_word_count(item_id))

        return chapter_names, word_counts

    @staticmethod
    def _render_svg_chart_html(chapter_names: List[str], word_counts: List[int]) -> str:
        """Renders a strictly HTML-escaped, 100% offline responsive SVG bar chart."""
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
                f'<rect x="{x}" y="{y}" width="{bar_w}" height="{h}" fill="#3b82f6" rx="4">'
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

        return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><style>body {{ font-family: sans-serif; text-align: center; padding: 20px; }}</style></head>
<body>
    <h3>Manuscript Word Count Distribution</h3>
    <svg width="{svg_w}" height="{chart_h}" style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px;">
        {''.join(svg_bars)}
    </svg>
</body>
</html>
"""

    @classmethod
    def generate_chapter_chart_html(cls, project: MultiWriterProject, use_plotly: bool = False) -> str:
        """
        Generates a 100% offline HTML chart showing word counts per manuscript scene/chapter.
        Never fabricates placeholder bars for empty projects and never loads external CDNs.
        """
        chapter_names, word_counts = cls._collect_manuscript_word_counts(project)

        if not chapter_names:
            return """<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><style>body { font-family: sans-serif; text-align: center; padding: 32px; color: #64748b; }</style></head>
<body>
    <h3>Manuscript Word Count Distribution</h3>
    <p>No manuscript documents available yet. Add a chapter or scene to view word count analytics.</p>
</body>
</html>
"""

        if use_plotly:
            try:
                import plotly.graph_objects as go
                safe_names = [html.escape(n) for n in chapter_names]
                fig = go.Figure(data=[
                    go.Bar(
                        x=safe_names,
                        y=word_counts,
                        marker_color='#3b82f6',
                        text=word_counts,
                        textposition='auto',
                    )
                ])
                fig.update_layout(
                    title="Manuscript Word Count Distribution",
                    xaxis_title="Scenes & Chapters",
                    yaxis_title="Word Count",
                    template="plotly_white",
                    margin=dict(l=40, r=40, t=50, b=80),
                    xaxis_tickangle=-45
                )
                # Strictly inline Plotly JS (NEVER 'cdn')
                return fig.to_html(include_plotlyjs=True)
            except Exception:
                pass

        return cls._render_svg_chart_html(chapter_names, word_counts)
