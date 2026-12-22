"""
Multi-Writer — Publication Table Exporter (LaTeX, Markdown, CSV, TSV)
======================================================================
Module:       multi_writer.data_studio.table_exporter
Layer:        Data Studio
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only

Purpose:
    Converts ``TabularDataset`` instances into GitHub-Flavored Markdown pipe
    tables, Overleaf/LaTeX ``booktabs`` table environments, and RFC-compliant
    CSV/TSV strings for one-click manuscript insertion and archival export.

Key Invariants & Design Notes:
    - ``escape_latex`` escapes all 10 LaTeX special characters in a single
      compiled-regex pass so replacement tokens like ``\\textbackslash{}`` are
      never re-escaped into broken ``\\textbackslash\\{\\}`` sequences.
    - Column alignments derive automatically from ``dataset.col_types``
      (right-aligned numbers, centered dates/booleans, left-aligned text) across
      both Markdown and LaTeX outputs.
    - Embedded line breaks in cell text are flattened to spaces so multi-line
      cell payloads cannot break Markdown pipe rows or LaTeX tabular rows.
"""

import io
import csv
import re
from typing import Optional, List, Dict
from .dataset import TabularDataset


class TableExporter:
    """Exports tabular datasets into academic Markdown and LaTeX formats."""

    # Single-pass replacement map + compiled alternation regex: sequential .replace()
    # calls would double-escape braces/backslashes introduced by \textbackslash{},
    # \textasciitilde{}, or \textasciicircum{} into invalid LaTeX like \textbackslash\{\}.
    _LATEX_SPECIAL_MAP = {
        '\\': r'\textbackslash{}',
        '&': r'\&',
        '%': r'\%',
        '$': r'\$',
        '#': r'\#',
        '_': r'\_',
        '{': r'\{',
        '}': r'\}',
        '~': r'\textasciitilde{}',
        '^': r'\textasciicircum{}',
    }
    _LATEX_ESCAPE_RE = re.compile(r'[\\&%$#_{}~^]')

    @staticmethod
    def escape_latex(text: str) -> str:
        """Escapes LaTeX special characters in tabular cells in a single pass."""
        if text is None or text == "":
            return ""
        # Flatten line breaks first so multi-line cell values cannot split LaTeX tabular rows.
        s = str(text).replace('\r\n', ' ').replace('\n', ' ').replace('\r', ' ')
        return TableExporter._LATEX_ESCAPE_RE.sub(
            lambda m: TableExporter._LATEX_SPECIAL_MAP[m.group(0)], s
        )

    @classmethod
    def to_markdown(
        cls,
        dataset: TabularDataset,
        max_rows: Optional[int] = None,
        cols: Optional[List[str]] = None
    ) -> str:
        """Generates GitHub-flavored Markdown pipe table with intelligent alignment."""
        if not dataset.columns:
            return ""

        target_cols = [c for c in (cols or dataset.columns) if c in dataset.columns]
        if not target_cols:
            return ""

        col_indices = [dataset.columns.index(c) for c in target_cols]
        rows = dataset.rows[:max_rows] if max_rows is not None else dataset.rows

        # Format Header
        headers = [c.replace('|', r'\|') for c in target_cols]
        header_line = "| " + " | ".join(headers) + " |"

        # Format Delimiter line with alignments
        delimiters = []
        for c in target_cols:
            t = dataset.col_types.get(c, "text")
            if t == "numeric":
                delimiters.append("---:")  # Right align numbers
            elif t in ("date", "boolean"):
                delimiters.append(":---:")  # Center align dates & booleans
            else:
                delimiters.append(":---")  # Left align text
        delim_line = "| " + " | ".join(delimiters) + " |"

        # Format Data rows (escape pipe delimiters and flatten newlines to preserve GFM row syntax)
        data_lines = []
        for r in rows:
            formatted_cells = []
            for idx in col_indices:
                val = r[idx] if idx < len(r) and r[idx] is not None else ""
                val_str = str(val).replace('|', r'\|').replace('\n', ' ')
                formatted_cells.append(val_str)
            data_lines.append("| " + " | ".join(formatted_cells) + " |")

        out = [header_line, delim_line] + data_lines
        if max_rows is not None and len(dataset.rows) > max_rows:
            out.append(f"\n*Showing top {max_rows} of {len(dataset.rows):,} total rows.*")
        return "\n".join(out)

    @classmethod
    def to_latex(
        cls,
        dataset: TabularDataset,
        max_rows: Optional[int] = None,
        cols: Optional[List[str]] = None,
        caption: str = "Dataset Summary",
        label: str = "tab:dataset",
        use_booktabs: bool = True,
        center: bool = True
    ) -> str:
        """
        Generates publication-ready Overleaf LaTeX table environment.
        Supports standard booktabs (\\toprule, \\midrule, \\bottomrule).
        """
        if not dataset.columns:
            return ""

        target_cols = [c for c in (cols or dataset.columns) if c in dataset.columns]
        if not target_cols:
            return ""

        col_indices = [dataset.columns.index(c) for c in target_cols]
        rows = dataset.rows[:max_rows] if max_rows is not None else dataset.rows

        # Determine alignment specifier: r for numbers, l for text, c for dates/booleans
        align_specs = []
        for c in target_cols:
            t = dataset.col_types.get(c, "text")
            if t == "numeric":
                align_specs.append("r")
            elif t in ("date", "boolean"):
                align_specs.append("c")
            else:
                align_specs.append("l")
        col_format = "".join(align_specs)

        # Header row
        header_cells = [f"\\textbf{{{cls.escape_latex(c)}}}" for c in target_cols]
        header_row = "  " + " & ".join(header_cells) + r" \\"

        # Data rows
        body_rows = []
        for r in rows:
            row_cells = []
            for idx in col_indices:
                val = r[idx] if idx < len(r) and r[idx] is not None else ""
                row_cells.append(cls.escape_latex(str(val)))
            body_rows.append("  " + " & ".join(row_cells) + r" \\")

        lines = [r"\begin{table}[htbp]"]
        if center:
            lines.append(r"  \centering")
        lines.append(f"  \\caption{{{cls.escape_latex(caption)}}}")
        # Keep label unescaped: LaTeX \label keys rely on raw underscores/colons.
        lines.append(f"  \\label{{{label}}}")
        lines.append(f"  \\begin{{tabular}}{{{col_format}}}")

        if use_booktabs:
            lines.append(r"  \toprule")
            lines.append(header_row)
            lines.append(r"  \midrule")
            lines.extend(body_rows)
            lines.append(r"  \bottomrule")
        else:
            lines.append(r"  \hline")
            lines.append(header_row)
            lines.append(r"  \hline")
            lines.extend(body_rows)
            lines.append(r"  \hline")

        lines.append(r"  \end{tabular}")
        if max_rows is not None and len(dataset.rows) > max_rows:
            lines.append(f"  \\\\[1ex] \\footnotesize{{Showing top {max_rows} of {len(dataset.rows):,} total rows.}}")
        lines.append(r"\end{table}")

        return "\n".join(lines)

    @classmethod
    def to_csv(cls, dataset: TabularDataset, cols: Optional[List[str]] = None) -> str:
        out = io.StringIO()
        target_cols = [c for c in (cols or dataset.columns) if c in dataset.columns]
        writer = csv.writer(out)
        writer.writerow(target_cols)
        indices = [dataset.columns.index(c) for c in target_cols]
        for r in dataset.rows:
            writer.writerow([r[i] if i < len(r) else "" for i in indices])
        return out.getvalue()

    @classmethod
    def to_tsv(cls, dataset: TabularDataset, cols: Optional[List[str]] = None) -> str:
        out = io.StringIO()
        target_cols = [c for c in (cols or dataset.columns) if c in dataset.columns]
        writer = csv.writer(out, delimiter='\t')
        writer.writerow(target_cols)
        indices = [dataset.columns.index(c) for c in target_cols]
        for r in dataset.rows:
            writer.writerow([r[i] if i < len(r) else "" for i in indices])
        return out.getvalue()
