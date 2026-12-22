import React, { useEffect, useState } from "react";
import { coreBridge, type CoreBridgeInfo } from "../bridge/coreBridge";
import {
  createSampleDocumentIR,
  type DocumentBlock,
  type DocumentIR,
  type DocumentMetrics,
} from "../ir/schema";
import { DataBridgePane } from "./DataBridgePane";
import { DualModeEditor } from "./DualModeEditor";
import { PlottrMatrix } from "./PlottrMatrix";
import { ScrivenerBinder, type BinderItem } from "./ScrivenerBinder";

export type StudioWorkspace = "editor" | "plottr" | "data";

const INITIAL_BINDER: BinderItem[] = [
  {
    id: "folder-draft",
    parentId: null,
    kind: "folder",
    title: "Manuscript Draft",
    wordCount: 4120,
    status: "revised",
    synopsis: "Root doctoral & book manuscript hierarchy",
  },
  {
    id: "doc-ch4-sample",
    parentId: "folder-draft",
    kind: "chapter",
    title: "Chapter 4: Cross-Platform Dual-Engine Parity",
    wordCount: 1650,
    status: "revised",
    synopsis: "Single-source C++20 IR emitting LaTeX, Typst, and ISO-29500 DOCX",
  },
  {
    id: "sc-1",
    parentId: "doc-ch4-sample",
    kind: "scene",
    title: "Scene 1: Opening Benchmark",
    wordCount: 840,
    status: "draft",
    synopsis: "Establishes deterministic LaTeX/Typst/OOXML emission on all 5 OSes",
  },
  {
    id: "folder-research",
    parentId: null,
    kind: "research",
    title: "Research & Verified Assets",
    wordCount: 0,
    status: "final",
    synopsis: "PDF literature, CSL 1.0.2 library, SHA-256 verified plots",
  },
];

export const UnifiedStudio: React.FC = () => {
  const [workspace, setWorkspace] = useState<StudioWorkspace>("editor");
  const [binderOpen, setBinderOpen] = useState<boolean>(true);
  const [activeNodeId, setActiveNodeId] = useState<string>("doc-ch4-sample");
  const [doc, setDoc] = useState<DocumentIR>(() => createSampleDocumentIR());
  const [metrics, setMetrics] = useState<DocumentMetrics | null>(null);
  const [coreInfo, setCoreInfo] = useState<CoreBridgeInfo | null>(null);
  const [saveNotice, setSaveNotice] = useState<string>("Offline-ready");

  useEffect(() => {
    let active = true;
    (async () => {
      const info = await coreBridge.getInfo();
      const restored = await coreBridge.offlineStore.loadDocument("doc-ch4-sample");
      if (!active) return;
      setCoreInfo(info);
      if (restored) {
        setDoc(restored);
        setSaveNotice("Restored from OPFS/IndexedDB");
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      const m = await coreBridge.computeMetrics(doc);
      if (active) setMetrics(m);
    })();
    return () => {
      active = false;
    };
  }, [doc]);

  const handleSaveOffline = async () => {
    await coreBridge.offlineStore.saveDocument(doc.id, doc);
    setSaveNotice(`Saved ${new Date().toLocaleTimeString()}`);
  };

  const handleInsertVerifiedBlock = (block: DocumentBlock) => {
    setDoc((prev) => ({
      ...prev,
      blocks: [...prev.blocks, block],
    }));
    setWorkspace("editor");
    setSaveNotice("Inserted verified asset into DocumentIR");
  };

  return (
    <div className="mw-shell" dir="auto">
      <header className="mw-topbar" role="banner">
        <div className="mw-topbar-left">
          <button
            type="button"
            className="mw-btn mw-touch-target"
            aria-expanded={binderOpen}
            aria-controls="mw-binder-drawer"
            onClick={() => setBinderOpen((v) => !v)}
          >
            Binder
          </button>
          <span className="mw-brand">Multi-Writer NextGen</span>
          <span className="mw-badge" aria-live="polite">
            {coreInfo ? `${coreInfo.runtime} v${coreInfo.version}` : "Initialising core..."}
          </span>
        </div>

        <nav className="mw-workspace-tabs" aria-label="Studio Workspaces">
          <button
            type="button"
            className={`mw-tab mw-touch-target ${workspace === "editor" ? "is-active" : ""}`}
            aria-current={workspace === "editor" ? "page" : undefined}
            onClick={() => setWorkspace("editor")}
          >
            Dual-Mode Editor
          </button>
          <button
            type="button"
            className={`mw-tab mw-touch-target ${workspace === "plottr" ? "is-active" : ""}`}
            aria-current={workspace === "plottr" ? "page" : undefined}
            onClick={() => setWorkspace("plottr")}
          >
            Plottr Matrix
          </button>
          <button
            type="button"
            className={`mw-tab mw-touch-target ${workspace === "data" ? "is-active" : ""}`}
            aria-current={workspace === "data" ? "page" : undefined}
            onClick={() => setWorkspace("data")}
          >
            Data Bridge
          </button>
        </nav>

        <div className="mw-topbar-right">
          <span className="mw-status-text">{saveNotice}</span>
          <button
            type="button"
            className="mw-btn mw-btn-primary mw-touch-target"
            onClick={() => void handleSaveOffline()}
          >
            Save Snapshot
          </button>
        </div>
      </header>

      <div className={`mw-layout ${binderOpen ? "has-binder" : "no-binder"}`}>
        {binderOpen && (
          <aside id="mw-binder-drawer" className="mw-sidebar" aria-label="Scrivener Binder">
            <ScrivenerBinder
              items={INITIAL_BINDER}
              activeNodeId={activeNodeId}
              document={doc}
              onSelectNode={setActiveNodeId}
              onUpdateDocument={setDoc}
            />
          </aside>
        )}

        <main className="mw-main" role="main">
          {workspace === "editor" && (
            <DualModeEditor document={doc} metrics={metrics} onUpdateDocument={setDoc} />
          )}
          {workspace === "plottr" && <PlottrMatrix />}
          {workspace === "data" && <DataBridgePane onInsertBlock={handleInsertVerifiedBlock} />}
        </main>
      </div>
    </div>
  );
};
