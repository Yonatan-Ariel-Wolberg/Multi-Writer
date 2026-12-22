/**
 * Canonical Structured Document IR — TypeScript Schema (MIT License)
 *
 * Strictly mirrors `nextgen/core-cpp/include/multiwriter/ir.hpp` field-for-field
 * so C++20, Rust/Tauri v2, Swift, Android JNI, and TypeScript share ONE single
 * canonical JSON contract with zero schema drift.
 */

export type InlineRun =
  | { type: "text"; text: string }
  | { type: "bold"; text: string }
  | { type: "italic"; text: string }
  | { type: "code"; text: string }
  | { type: "math_inline"; latex: string }
  | { type: "citation"; keys: string[]; locator?: string; prefix?: string }
  | { type: "cross_ref"; target: string; prefix?: string }
  | { type: "footnote"; text: string }
  | {
      type: "insertion";
      id: string;
      author: string;
      timestamp: string; // ISO-8601 UTC
      text: string;
    }
  | {
      type: "deletion";
      id: string;
      author: string;
      timestamp: string; // ISO-8601 UTC
      text: string;
    }
  | {
      type: "comment";
      id: string;
      author: string;
      timestamp: string; // ISO-8601 UTC
      anchor_text: string;
      body: string;
    };

export type CellAlign = "left" | "center" | "right";

export interface TableCell {
  runs: InlineRun[];
  colspan: number;
  rowspan: number;
  align: CellAlign;
  is_header: boolean;
}

export interface TableRow {
  cells: TableCell[];
}

export type CalloutKind = "note" | "tip" | "important" | "warning" | "caution";
export type SceneStatus = "outline" | "draft" | "revised" | "final";

export interface HeadingBlock {
  type: "heading";
  id?: string;
  level: 1 | 2 | 3 | 4 | 5 | 6;
  label?: string;
  runs: InlineRun[];
}

export interface ParagraphBlock {
  type: "paragraph";
  id?: string;
  runs: InlineRun[];
}

export interface TableBlock {
  type: "table";
  id?: string;
  label?: string;
  caption: string;
  header_rows: number;
  rows: TableRow[];
}

export interface FigureBlock {
  type: "figure";
  id?: string;
  label?: string;
  src: string;
  caption: string;
  alt: string;
  width_fraction: number;
}

export interface MathDisplayBlock {
  type: "math_display";
  id?: string;
  label?: string;
  latex: string;
  equation_number: string;
}

export interface CalloutBlock {
  type: "callout";
  id?: string;
  kind: CalloutKind;
  title: string;
  runs: InlineRun[];
}

export interface CodeBlock {
  type: "code_block";
  id?: string;
  language: string;
  caption?: string;
  code: string;
}

export interface SceneMetaBlock {
  type: "scene_meta";
  id?: string;
  scene_title: string;
  status: SceneStatus;
  pov_character: string;
  goal: string;
  conflict: string;
  outcome: string;
  characters: string[];
  locations: string[];
  items: string[];
  plotline: string;
  beat_summary: string;
  relevance: number;
  tension: number;
  humor: number;
  quality: number;
  duration_minutes: number;
  unused: boolean;
  word_target: number;
}

export type DocumentBlock =
  | HeadingBlock
  | ParagraphBlock
  | TableBlock
  | FigureBlock
  | MathDisplayBlock
  | CalloutBlock
  | CodeBlock
  | SceneMetaBlock;

export interface DocumentIR {
  schema_version: "1.0.0";
  id: string;
  title: string;
  subtitle?: string;
  authors: string[];
  language: string;
  bibliography_file?: string;
  blocks: DocumentBlock[];
}

export interface DocumentMetrics {
  words: number;
  characters: number;
  headings: number;
  paragraphs: number;
  tables: number;
  figures: number;
  display_equations: number;
  inline_equations: number;
  citations: number;
  tracked_insertions: number;
  tracked_deletions: number;
  comments: number;
  scenes: number;
}

export function createSampleDocumentIR(): DocumentIR {
  return {
    schema_version: "1.0.0",
    id: "doc-ch4-sample",
    title: "Multi-Caller Exome CNV Analysis & Dual-Engine Parity",
    authors: ["Yonatan Ariel Wolberg"],
    language: "en-GB",
    bibliography_file: "references.bib",
    blocks: [
      {
        type: "heading",
        id: "h-1",
        level: 1,
        label: "sec:overview",
        runs: [{ type: "text", text: "Single-Source Architecture Overview" }],
      },
      {
        type: "paragraph",
        id: "p-1",
        runs: [
          { type: "text", text: "Multi-Writer NextGen compiles one " },
          { type: "bold", text: "Canonical Document IR" },
          { type: "text", text: " directly to LaTeX, Typst, and ISO/IEC 29500 OpenXML with " },
          { type: "math_inline", latex: "\\int_0^\\infty f(x)\\,dx \\ge 0" },
          { type: "text", text: " " },
          { type: "citation", keys: ["wolberg2026"], prefix: "see", locator: "Ch. 4" },
          { type: "text", text: " as summarized in " },
          { type: "cross_ref", prefix: "Table", target: "tab:parity" },
          { type: "text", text: ". " },
          {
            type: "insertion",
            id: "rev-1",
            author: "Prof Zan'e Lombard",
            timestamp: "2026-12-22T10:15:00Z",
            text: "Verified 100% offline across desktop and iPadOS.",
          },
          {
            type: "deletion",
            id: "rev-2",
            author: "Prof Scott Hazelhurst",
            timestamp: "2026-12-22T10:20:00Z",
            text: "Legacy subprocess fallback.",
          },
          {
            type: "comment",
            id: "cmt-1",
            author: "Supervisor",
            timestamp: "2026-12-22T10:25:00Z",
            anchor_text: "Zero copyleft dependencies",
            body: "Confirm all crates and npm packages are MIT/Apache-2.0.",
          },
        ],
      },
      {
        type: "math_display",
        id: "eq-1",
        label: "eq:f1",
        latex: "F_1 = \\frac{2 \\cdot TP}{2 \\cdot TP + FP + FN}",
        equation_number: "1",
      },
      {
        type: "table",
        id: "t-1",
        label: "tab:parity",
        caption: "Cross-Platform Core Target Matrix",
        header_rows: 1,
        rows: [
          {
            cells: [
              { runs: [{ type: "text", text: "Platform" }], colspan: 1, rowspan: 1, align: "left", is_header: true },
              { runs: [{ type: "text", text: "Core Artifact" }], colspan: 1, rowspan: 1, align: "left", is_header: true },
              { runs: [{ type: "text", text: "License" }], colspan: 1, rowspan: 1, align: "center", is_header: true },
            ],
          },
          {
            cells: [
              { runs: [{ type: "bold", text: "macOS / Windows / Linux" }], colspan: 1, rowspan: 1, align: "left", is_header: false },
              { runs: [{ type: "code", text: "libmultiwriter_core.a" }], colspan: 1, rowspan: 1, align: "left", is_header: false },
              { runs: [{ type: "text", text: "MIT" }], colspan: 1, rowspan: 1, align: "center", is_header: false },
            ],
          },
          {
            cells: [
              { runs: [{ type: "bold", text: "iOS / iPadOS" }], colspan: 1, rowspan: 1, align: "left", is_header: false },
              { runs: [{ type: "code", text: "multiwriter_core.xcframework" }], colspan: 1, rowspan: 1, align: "left", is_header: false },
              { runs: [{ type: "text", text: "MIT" }], colspan: 1, rowspan: 1, align: "center", is_header: false },
            ],
          },
          {
            cells: [
              { runs: [{ type: "bold", text: "Android / Offline PWA" }], colspan: 1, rowspan: 1, align: "left", is_header: false },
              { runs: [{ type: "code", text: "NDK .so / WASM" }], colspan: 1, rowspan: 1, align: "left", is_header: false },
              { runs: [{ type: "text", text: "MIT" }], colspan: 1, rowspan: 1, align: "center", is_header: false },
            ],
          },
        ],
      },
      {
        type: "scene_meta",
        id: "sc-1",
        scene_title: "Scene 1: Opening Benchmark",
        status: "revised",
        pov_character: "Lead Researcher",
        goal: "Establish deterministic LaTeX/Typst/DOCX parity",
        conflict: "Mobile sandboxes prohibit external TeX subprocesses",
        outcome: "Portable C++20 core + in-process Typst compiles natively on all 5 OSes",
        characters: ["Lead Researcher", "Supervisor"],
        locations: ["Genomics Lab"],
        items: ["iPad Pro", "Linux Workstation"],
        plotline: "Architecture Spine",
        beat_summary: "Unifies desktop and tablet authoring without copyleft licenses",
        relevance: 9,
        tension: 7,
        humor: 1,
        quality: 9,
        duration_minutes: 30,
        unused: false,
        word_target: 1800,
      },
    ],
  };
}
