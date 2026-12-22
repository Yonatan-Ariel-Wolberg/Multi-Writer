import React, { useMemo, useState } from "react";
import type { DocumentIR, SceneMetaBlock } from "../ir/schema";

export interface BinderItem {
  id: string;
  parentId: string | null;
  kind: "folder" | "chapter" | "scene" | "research" | "frontmatter" | "trash";
  title: string;
  wordCount: number;
  status: "outline" | "draft" | "revised" | "final";
  synopsis: string;
}

interface ScrivenerBinderProps {
  items: BinderItem[];
  activeNodeId: string;
  document: DocumentIR;
  onSelectNode: (id: string) => void;
  onUpdateDocument: (next: DocumentIR) => void;
}

export const ScrivenerBinder: React.FC<ScrivenerBinderProps> = ({
  items,
  activeNodeId,
  document,
  onSelectNode,
  onUpdateDocument,
}) => {
  const [searchQuery, setSearchQuery] = useState<string>("");

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (i) => i.title.toLowerCase().includes(q) || i.synopsis.toLowerCase().includes(q)
    );
  }, [items, searchQuery]);

  const activeSceneMeta = useMemo<SceneMetaBlock | undefined>(() => {
    return document.blocks.find((b): b is SceneMetaBlock => b.type === "scene_meta");
  }, [document]);

  const handleTensionChange = (tension: number) => {
    onUpdateDocument({
      ...document,
      blocks: document.blocks.map((b) =>
        b.type === "scene_meta" ? { ...b, tension } : b
      ),
    });
  };

  return (
    <div className="mw-binder">
      <div className="mw-binder-search">
        <label htmlFor="mw-binder-filter" className="sr-only">
          Search binder via FTS5
        </label>
        <input
          id="mw-binder-filter"
          type="search"
          className="mw-input mw-touch-target"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Search binder (SQLite FTS5)..."
        />
      </div>

      <ul className="mw-binder-tree" role="tree" aria-label="Manuscript Hierarchy">
        {filteredItems.map((item) => {
          const indented = item.parentId !== null;
          return (
            <li key={item.id} role="treeitem" aria-selected={item.id === activeNodeId}>
              <button
                type="button"
                className={`mw-binder-node mw-touch-target ${indented ? "is-child" : ""} ${
                  item.id === activeNodeId ? "is-selected" : ""
                }`}
                onClick={() => onSelectNode(item.id)}
              >
                <span className="mw-node-kind">{item.kind.toUpperCase()}</span>
                <span className="mw-node-title" dir="auto">
                  {item.title}
                </span>
                <span className="mw-node-wc">{item.wordCount}w</span>
              </button>
            </li>
          );
        })}
      </ul>

      {activeSceneMeta && (
        <section className="mw-inspector-card" aria-label="yWriter 7 Scene Metadata">
          <h3>yWriter 7 Scene Inspector</h3>
          <dl className="mw-meta-list">
            <dt>POV</dt>
            <dd>{activeSceneMeta.pov_character}</dd>
            <dt>Goal</dt>
            <dd>{activeSceneMeta.goal}</dd>
            <dt>Conflict</dt>
            <dd>{activeSceneMeta.conflict}</dd>
            <dt>Outcome</dt>
            <dd>{activeSceneMeta.outcome}</dd>
            <dt>Plotline</dt>
            <dd>{activeSceneMeta.plotline}</dd>
          </dl>
          <label className="mw-slider-label">
            <span>Tension: {activeSceneMeta.tension}/10</span>
            <input
              type="range"
              min={0}
              max={10}
              value={activeSceneMeta.tension}
              onChange={(e) => handleTensionChange(Number(e.target.value))}
            />
          </label>
        </section>
      )}
    </div>
  );
};
