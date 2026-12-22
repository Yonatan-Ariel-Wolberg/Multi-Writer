import React, { useState } from "react";

interface BeatCard {
  id: string;
  chapterId: string;
  plotlineId: string;
  title: string;
  summary: string;
}

const CHAPTERS = [
  { id: "ch-1", title: "Ch. 1: Problem & Framing" },
  { id: "ch-2", title: "Ch. 2: Core C++20 IR" },
  { id: "ch-3", title: "Ch. 3: Cross-Platform Sync" },
];

const PLOTLINES = [
  { id: "pl-main", name: "Main Thesis Spine", color: "#2563eb" },
  { id: "pl-clinical", name: "Clinical Validation Arc", color: "#059669" },
  { id: "pl-mobile", name: "iPadOS & Android Parity", color: "#d97706" },
];

const INITIAL_BEATS: BeatCard[] = [
  {
    id: "beat-1",
    chapterId: "ch-1",
    plotlineId: "pl-main",
    title: "Establish Single-Source IR",
    summary: "Replace split-brain markdown/LaTeX/DOCX pipelines with one canonical AST.",
  },
  {
    id: "beat-2",
    chapterId: "ch-2",
    plotlineId: "pl-clinical",
    title: "DDD-Africa Validation Table",
    summary: "Lock exact sensitivity, precision, and CI bounds via verified SQLite assets.",
  },
  {
    id: "beat-3",
    chapterId: "ch-3",
    plotlineId: "pl-mobile",
    title: "Zero-Subprocess Typst on iPad",
    summary: "Compile full manuscripts in-process inside WKWebView + XCFramework.",
  },
];

export const PlottrMatrix: React.FC = () => {
  const [beats, setBeats] = useState<BeatCard[]>(INITIAL_BEATS);
  const [selectedBook, setSelectedBook] = useState<string>("Book 1: Monograph / Thesis");
  const [showEntityGraph, setShowEntityGraph] = useState<boolean>(false);

  const handleAddBeat = (chapterId: string, plotlineId: string) => {
    const id = `beat-${Date.now()}`;
    setBeats((prev) => [
      ...prev,
      {
        id,
        chapterId,
        plotlineId,
        title: "New Beat Card",
        summary: "Drag-and-drop enabled via @dnd-kit/core & persisted in SQLite plottr_beats.",
      },
    ]);
  };

  return (
    <section className="mw-plottr" aria-label="Plottr Multi-Book Swimlane Matrix">
      <div className="mw-editor-toolbar">
        <label>
          <span className="sr-only">Select Series Book</span>
          <select
            className="mw-input mw-touch-target"
            value={selectedBook}
            onChange={(e) => setSelectedBook(e.target.value)}
          >
            <option>Book 1: Monograph / Thesis</option>
            <option>Book 2: Companion Methods Manual</option>
          </select>
        </label>

        <button
          type="button"
          className={`mw-btn mw-touch-target ${showEntityGraph ? "is-active" : ""}`}
          onClick={() => setShowEntityGraph((v) => !v)}
        >
          {showEntityGraph ? "Show Swimlane Matrix" : "Entity Bible Graph (@xyflow/react)"}
        </button>
      </div>

      {showEntityGraph ? (
        <div className="mw-entity-graph-card">
          <h3>Unified Entity Bible &amp; Relationship Graph</h3>
          <p>
            Backed by SQLite <code>entities</code> &amp; <code>entity_relationships</code> tables
            and rendered interactively via MIT-licensed <code>@xyflow/react</code>.
          </p>
          <ul>
            <li>
              <strong>Dr. Aria Ndlovu</strong> —[collaborates_with]→ <strong>Prof. Mokoena</strong>
            </li>
            <li>
              <strong>Johannesburg Genomics Lab</strong> —[houses]→ <strong>Encrypted Vault</strong>
            </li>
          </ul>
        </div>
      ) : (
        <div className="mw-matrix-scroll">
          <table className="mw-matrix-table">
            <thead>
              <tr>
                <th scope="col">Plotline \ Chapter</th>
                {CHAPTERS.map((ch) => (
                  <th key={ch.id} scope="col">
                    {ch.title}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {PLOTLINES.map((pl) => (
                <tr key={pl.id}>
                  <th scope="row" style={{ borderInlineStart: `4px solid ${pl.color}` }}>
                    {pl.name}
                  </th>
                  {CHAPTERS.map((ch) => {
                    const cellBeats = beats.filter(
                      (b) => b.chapterId === ch.id && b.plotlineId === pl.id
                    );
                    return (
                      <td key={ch.id} className="mw-matrix-cell">
                        {cellBeats.map((b) => (
                          <article key={b.id} className="mw-beat-card">
                            <h4>{b.title}</h4>
                            <p>{b.summary}</p>
                          </article>
                        ))}
                        <button
                          type="button"
                          className="mw-btn mw-btn-ghost mw-touch-target"
                          onClick={() => handleAddBeat(ch.id, pl.id)}
                        >
                          + Beat
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
};
