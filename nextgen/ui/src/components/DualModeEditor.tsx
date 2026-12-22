import React, { useEffect, useMemo, useState } from "react";
import { coreBridge } from "../bridge/coreBridge";
import type { DocumentIR, DocumentMetrics, InlineRun } from "../ir/schema";

type TargetFormat = "latex" | "typst" | "ooxml";

interface DualModeEditorProps {
  document: DocumentIR;
  metrics: DocumentMetrics | null;
  onUpdateDocument: (next: DocumentIR) => void;
}

interface TrackChangeItem {
  id: string;
  kind: "insertion" | "deletion" | "comment";
  author: string;
  timestamp: string;
  summary: string;
}

export const DualModeEditor: React.FC<DualModeEditorProps> = ({
  document,
  metrics,
  onUpdateDocument,
}) => {
  const [targetFormat, setTargetFormat] = useState<TargetFormat>("typst");
  const [includeSceneMeta, setIncludeSceneMeta] = useState<boolean>(false);
  const [emittedSource, setEmittedSource] = useState<string>("");
  const [showPdfPreview, setShowPdfPreview] = useState<boolean>(false);
  const [draftNote, setDraftNote] = useState<string>("");

  useEffect(() => {
    let active = true;
    (async () => {
      let out = "";
      if (targetFormat === "latex") {
        out = await coreBridge.emitLatex(document, true, includeSceneMeta);
      } else if (targetFormat === "typst") {
        out = await coreBridge.emitTypst(document, true, includeSceneMeta);
      } else {
        out = await coreBridge.emitOoxml(document, includeSceneMeta);
      }
      if (active) setEmittedSource(out);
    })();
    return () => {
      active = false;
    };
  }, [document, targetFormat, includeSceneMeta]);

  const trackedChanges = useMemo<TrackChangeItem[]>(() => {
    const items: TrackChangeItem[] = [];
    for (const block of document.blocks) {
      if (block.type !== "paragraph" && block.type !== "heading" && block.type !== "callout") {
        continue;
      }
      for (const run of block.runs) {
        if (run.type === "insertion" || run.type === "deletion") {
          items.push({
            id: run.id,
            kind: run.type,
            author: run.author,
            timestamp: run.timestamp,
            summary: run.text,
          });
        } else if (run.type === "comment") {
          items.push({
            id: run.id,
            kind: "comment",
            author: run.author,
            timestamp: run.timestamp,
            summary: `${run.anchor_text}: ${run.body}`,
          });
        }
      }
    }
    return items;
  }, [document]);

  const handleAppendParagraph = () => {
    const trimmed = draftNote.trim();
    if (!trimmed) return;
    onUpdateDocument({
      ...document,
      blocks: [
        ...document.blocks,
        {
          type: "paragraph",
          id: `p-${Date.now()}`,
          runs: [{ type: "text", text: trimmed }],
        },
      ],
    });
    setDraftNote("");
  };

  const renderInlineRun = (run: InlineRun, idx: number): React.ReactNode => {
    switch (run.type) {
      case "text":
        return <span key={idx}>{run.text}</span>;
      case "bold":
        return <strong key={idx}>{run.text}</strong>;
      case "italic":
        return <em key={idx}>{run.text}</em>;
      case "code":
        return <code key={idx}>{run.text}</code>;
      case "math_inline":
        return (
          <code key={idx} className="mw-inline-math" title="KaTeX offline inline math">
            ${run.latex}$
          </code>
        );
      case "citation":
        return (
          <span key={idx} className="mw-cite-pill">
            ({run.prefix ? `${run.prefix} ` : ""}
            {run.keys.join("; ")}
            {run.locator ? `, ${run.locator}` : ""})
          </span>
        );
      case "cross_ref":
        return (
          <span key={idx} className="mw-xref-pill">
            {run.prefix ? `${run.prefix} ` : ""}@{run.target}
          </span>
        );
      case "footnote":
        return (
          <sup key={idx} title={run.text}>
            [fn]
          </sup>
        );
      case "insertion":
        return (
          <ins key={idx} className="mw-ins" title={`${run.author} (${run.timestamp})`}>
            {run.text}
          </ins>
        );
      case "deletion":
        return (
          <del key={idx} className="mw-del" title={`${run.author} (${run.timestamp})`}>
            {run.text}
          </del>
        );
      case "comment":
        return (
          <mark key={idx} className="mw-comment-anchor" title={`${run.author}: ${run.body}`}>
            {run.anchor_text}
          </mark>
        );
    }
  };

  return (
    <section className="mw-dual-editor" aria-label="Unified Dual-Mode Editor">
      <div className="mw-editor-toolbar">
        <div className="mw-segmented" role="group" aria-label="Target Emitter Format">
          <button
            type="button"
            className={`mw-btn mw-touch-target ${targetFormat === "typst" ? "is-active" : ""}`}
            onClick={() => setTargetFormat("typst")}
          >
            Typst (In-Process)
          </button>
          <button
            type="button"
            className={`mw-btn mw-touch-target ${targetFormat === "latex" ? "is-active" : ""}`}
            onClick={() => setTargetFormat("latex")}
          >
            LaTeX (Overleaf)
          </button>
          <button
            type="button"
            className={`mw-btn mw-touch-target ${targetFormat === "ooxml" ? "is-active" : ""}`}
            onClick={() => setTargetFormat("ooxml")}
          >
            ISO-29500 OOXML
          </button>
        </div>

        <label className="mw-checkbox-label mw-touch-target">
          <input
            type="checkbox"
            checked={includeSceneMeta}
            onChange={(e) => setIncludeSceneMeta(e.target.checked)}
          />
          <span>Include SceneMeta</span>
        </label>

        <button
          type="button"
          className={`mw-btn mw-touch-target ${showPdfPreview ? "is-active" : ""}`}
          onClick={() => setShowPdfPreview((v) => !v)}
        >
          {showPdfPreview ? "Hide PDF Pane" : "PDF.js Preview"}
        </button>
      </div>

      <div className="mw-editor-grid">
        <article className="mw-pane mw-wysiwyg-pane" aria-label="WYSIWYG Structured IR Canvas">
          <h1 className="mw-doc-title" dir="auto">
            {document.title}
          </h1>
          <div className="mw-ir-blocks">
            {document.blocks.map((block, index) => {
              if (block.type === "heading") {
                return (
                  <h2 key={block.id ?? index} className={`mw-h-lvl-${block.level}`} dir="auto">
                    {block.runs.map(renderInlineRun)}
                  </h2>
                );
              }
              if (block.type === "paragraph") {
                return (
                  <p key={block.id ?? index} dir="auto">
                    {block.runs.map(renderInlineRun)}
                  </p>
                );
              }
              if (block.type === "math_display") {
                return (
                  <div key={block.id ?? index} className="mw-math-display">
                    <code>{block.latex}</code>
                    <span className="mw-eq-num">({block.equation_number || "auto"})</span>
                  </div>
                );
              }
              if (block.type === "table") {
                return (
                  <figure key={block.id ?? index} className="mw-table-figure">
                    <figcaption>{block.caption}</figcaption>
                    <table className="mw-table">
                      <tbody>
                        {block.rows.map((row, rIdx) => (
                          <tr key={rIdx}>
                            {row.cells.map((cell, cIdx) => {
                              const Tag = rIdx < block.header_rows ? "th" : "td";
                              return (
                                <Tag
                                  key={cIdx}
                                  colSpan={cell.colspan}
                                  rowSpan={cell.rowspan}
                                  style={{ textAlign: cell.align }}
                                >
                                  {cell.runs.map(renderInlineRun)}
                                </Tag>
                              );
                            })}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </figure>
                );
              }
              if (block.type === "figure") {
                return (
                  <figure key={block.id ?? index} className="mw-figure-card">
                    <div className="mw-figure-placeholder">
                      Asset: <code>{block.src}</code> ({Math.round(block.width_fraction * 100)}%)
                    </div>
                    <figcaption>
                      {block.caption} — <em>{block.alt}</em>
                    </figcaption>
                  </figure>
                );
              }
              if (block.type === "callout") {
                return (
                  <aside key={block.id ?? index} className={`mw-callout mw-callout-${block.kind}`}>
                    <strong>{block.title}</strong>
                    <p>{block.runs.map(renderInlineRun)}</p>
                  </aside>
                );
              }
              if (block.type === "code_block") {
                return (
                  <pre key={block.id ?? index} className="mw-code-block">
                    <code>{block.code}</code>
                  </pre>
                );
              }
              return (
                <div key={block.id ?? index} className="mw-scene-meta-pill">
                  <strong>SceneMeta:</strong> {block.scene_title} | POV: {block.pov_character} |
                  Tension: {block.tension}/10
                </div>
              );
            })}
          </div>

          <div className="mw-quick-compose">
            <label htmlFor="mw-new-paragraph" className="sr-only">
              Append paragraph to DocumentIR
            </label>
            <textarea
              id="mw-new-paragraph"
              dir="auto"
              rows={3}
              value={draftNote}
              onChange={(e) => setDraftNote(e.target.value)}
              placeholder="Write a paragraph (immediately synced to LaTeX, Typst, and ISO-29500 OOXML)..."
            />
            <button
              type="button"
              className="mw-btn mw-btn-primary mw-touch-target"
              onClick={handleAppendParagraph}
            >
              Add Paragraph to IR
            </button>
          </div>
        </article>

        <section className="mw-pane mw-source-pane" aria-label="Deterministic Source Output">
          <div className="mw-pane-header">
            <span>Single-Source Output ({targetFormat.toUpperCase()})</span>
            <span>CodeMirror 6 Ready</span>
          </div>
          <pre className="mw-source-pre" tabIndex={0}>
            <code>{emittedSource}</code>
          </pre>

          {showPdfPreview && (
            <div className="mw-pdf-pane" aria-label="Offline PDF.js Preview">
              <strong>PDF.js / Typst Live Preview Surface</strong>
              <p>
                Compiles in-process via Typst (Apache-2.0) or BusyTeX-WASM with zero external
                subprocesses and renders pages locally via Apache-2.0 <code>pdfjs-dist</code>.
              </p>
            </div>
          )}
        </section>

        <aside className="mw-pane mw-track-margin" aria-label="Track Changes and Comments">
          <div className="mw-pane-header">
            <span>Track Changes &amp; Comments ({trackedChanges.length})</span>
          </div>
          {trackedChanges.map((item) => (
            <div key={item.id} className={`mw-rev-card mw-rev-${item.kind}`}>
              <div className="mw-rev-meta">
                <strong>{item.kind.toUpperCase()}</strong> · {item.author}
              </div>
              <div className="mw-rev-time">{item.timestamp}</div>
              <p>{item.summary}</p>
            </div>
          ))}
        </aside>
      </div>

      <footer className="mw-metrics-bar" aria-label="AST Document Telemetry">
        <span>Words: {metrics?.words ?? 0}</span>
        <span>Headings: {metrics?.headings ?? 0}</span>
        <span>Tables: {metrics?.tables ?? 0}</span>
        <span>Figures: {metrics?.figures ?? 0}</span>
        <span>Equations: {(metrics?.display_equations ?? 0) + (metrics?.inline_equations ?? 0)}</span>
        <span>Citations: {metrics?.citations ?? 0}</span>
        <span>
          Track Changes: +{metrics?.tracked_insertions ?? 0} / -{metrics?.tracked_deletions ?? 0}
        </span>
      </footer>
    </section>
  );
};
