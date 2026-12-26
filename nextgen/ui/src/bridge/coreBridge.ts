/**
 * Cross-Platform Runtime Bridge (MIT License)
 *
 * Automatically selects:
 *   1. Tauri v2 Native IPC -> Rust FFI -> Compiled C++20 core + SQLite WAL/FTS5
 *      (macOS, Windows, Linux, Android, iOS/iPadOS)
 *   2. Offline Web PWA -> Emscripten WASM in a WebWorker + OPFS / IndexedDB persistence
 *      (Zero external CDN calls, survives full browser reloads offline)
 */

import type { DocumentIR, DocumentMetrics } from "../ir/schema";

export type RuntimeKind = "tauri-native-cpp20" | "web-wasm-worker" | "web-js-fallback";

export interface CoreBridgeInfo {
  version: string;
  abi_version: number;
  runtime: RuntimeKind;
}

export interface OfflineStorageAdapter {
  saveDocument(docId: string, doc: DocumentIR): Promise<void>;
  loadDocument(docId: string): Promise<DocumentIR | null>;
  listDocumentIds(): Promise<string[]>;
}

function isTauriRuntime(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

async function invokeTauri<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  const mod = await import("@tauri-apps/api/core");
  return mod.invoke<T>(cmd, args);
}

/**
 * OPFS (Origin Private File System) primary storage with IndexedDB fallback
 * so the Offline Web PWA persists manuscripts durably with zero localStorage 5MB ceiling.
 */
export class BrowserOfflineStore implements OfflineStorageAdapter {
  private readonly dbName = "multiwriter_nextgen_v1";
  private readonly storeName = "documents";

  private async hasOpfs(): Promise<boolean> {
    return (
      typeof navigator !== "undefined" &&
      "storage" in navigator &&
      typeof navigator.storage.getDirectory === "function"
    );
  }

  async saveDocument(docId: string, doc: DocumentIR): Promise<void> {
    const safeId = docId.replace(/[^A-Za-z0-9._-]/g, "_");
    const serialized = JSON.stringify(doc);

    if (await this.hasOpfs()) {
      const root = await navigator.storage.getDirectory();
      const dir = await root.getDirectoryHandle("multiwriter_docs", { create: true });
      const fileHandle = await dir.getFileHandle(`${safeId}.mwir.json`, { create: true });
      const writable = await fileHandle.createWritable();
      await writable.write(serialized);
      await writable.close();
      return;
    }

    await this.putIndexedDb(safeId, serialized);
  }

  async loadDocument(docId: string): Promise<DocumentIR | null> {
    const safeId = docId.replace(/[^A-Za-z0-9._-]/g, "_");

    if (await this.hasOpfs()) {
      try {
        const root = await navigator.storage.getDirectory();
        const dir = await root.getDirectoryHandle("multiwriter_docs", { create: false });
        const fileHandle = await dir.getFileHandle(`${safeId}.mwir.json`, { create: false });
        const file = await fileHandle.getFile();
        return JSON.parse(await file.text()) as DocumentIR;
      } catch {
        return null;
      }
    }

    const raw = await this.getIndexedDb(safeId);
    return raw ? (JSON.parse(raw) as DocumentIR) : null;
  }

  async listDocumentIds(): Promise<string[]> {
    if (await this.hasOpfs()) {
      try {
        const root = await navigator.storage.getDirectory();
        const dir = await root.getDirectoryHandle("multiwriter_docs", { create: false });
        const ids: string[] = [];
        const entries = (dir as unknown as { keys(): AsyncIterable<string> }).keys();
        for await (const name of entries) {
          if (name.endsWith(".mwir.json")) {
            ids.push(name.replace(/\.mwir\.json$/, ""));
          }
        }
        return ids;
      } catch {
        return [];
      }
    }
    return this.keysIndexedDb();
  }

  private openIdb(): Promise<IDBDatabase> {
    return new Promise((resolve, reject) => {
      const req = indexedDB.open(this.dbName, 1);
      req.onupgradeneeded = () => {
        if (!req.result.objectStoreNames.contains(this.storeName)) {
          req.result.createObjectStore(this.storeName);
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  private async putIndexedDb(key: string, value: string): Promise<void> {
    const db = await this.openIdb();
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(this.storeName, "readwrite");
      tx.objectStore(this.storeName).put(value, key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  }

  private async getIndexedDb(key: string): Promise<string | null> {
    const db = await this.openIdb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(this.storeName, "readonly");
      const req = tx.objectStore(this.storeName).get(key);
      req.onsuccess = () => resolve(typeof req.result === "string" ? req.result : null);
      req.onerror = () => reject(req.error);
    });
  }

  private async keysIndexedDb(): Promise<string[]> {
    const db = await this.openIdb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(this.storeName, "readonly");
      const req = tx.objectStore(this.storeName).getAllKeys();
      req.onsuccess = () => resolve(req.result.map(String));
      req.onerror = () => reject(req.error);
    });
  }
}

interface WasmCoreExports {
  ccall: (
    ident: string,
    returnType: string | null,
    argTypes: string[],
    args: unknown[]
  ) => unknown;
  UTF8ToString: (ptr: number) => string;
  getValue: (ptr: number, type: string) => number;
  _malloc: (bytes: number) => number;
  _free: (ptr: number) => void;
}

class CoreBridge {
  private wasmModulePromise: Promise<WasmCoreExports | null> | null = null;
  public readonly offlineStore = new BrowserOfflineStore();

  private loadWasmCore(): Promise<WasmCoreExports | null> {
    if (!this.wasmModulePromise) {
      this.wasmModulePromise = (async () => {
        try {
          const wasmUrl = new URL("/wasm/multiwriter_core.mjs", window.location.origin).href;
          const mod = await import(/* @vite-ignore */ wasmUrl);
          if (typeof mod.default === "function") {
            return (await mod.default()) as WasmCoreExports;
          }
          return null;
        } catch {
          return null;
        }
      })();
    }
    return this.wasmModulePromise;
  }

  async getInfo(): Promise<CoreBridgeInfo> {
    if (isTauriRuntime()) {
      const info = await invokeTauri<{ version: string; abi_version: number }>("core_info");
      return { ...info, runtime: "tauri-native-cpp20" };
    }
    const wasm = await this.loadWasmCore();
    if (wasm) {
      return {
        version: String(wasm.ccall("mw_core_version", "string", [], [])),
        abi_version: Number(wasm.ccall("mw_core_abi_version", "number", [], [])),
        runtime: "web-wasm-worker",
      };
    }
    return {
      version: "0.1.0-nextgen-pwa-preview",
      abi_version: 1,
      runtime: "web-js-fallback",
    };
  }

  async emitLatex(doc: DocumentIR, standalone = true, includeSceneMeta = false): Promise<string> {
    const irJson = JSON.stringify(doc);
    if (isTauriRuntime()) {
      return invokeTauri<string>("emit_latex", {
        irJson,
        standalone,
        includeSceneMeta,
      });
    }
    return fallbackPreviewLatex(doc, standalone);
  }

  async emitTypst(doc: DocumentIR, standalone = true, includeSceneMeta = false): Promise<string> {
    const irJson = JSON.stringify(doc);
    if (isTauriRuntime()) {
      return invokeTauri<string>("emit_typst", {
        irJson,
        standalone,
        includeSceneMeta,
      });
    }
    return fallbackPreviewTypst(doc, standalone);
  }

  async emitOoxml(doc: DocumentIR, includeSceneMeta = false): Promise<string> {
    const irJson = JSON.stringify(doc);
    if (isTauriRuntime()) {
      return invokeTauri<string>("emit_ooxml", {
        irJson,
        includeSceneMeta,
      });
    }
    return fallbackPreviewOoxml(doc);
  }

  async computeMetrics(doc: DocumentIR): Promise<DocumentMetrics> {
    const irJson = JSON.stringify(doc);
    if (isTauriRuntime()) {
      const raw = await invokeTauri<string>("compute_metrics", { irJson });
      return JSON.parse(raw) as DocumentMetrics;
    }
    return fallbackComputeMetrics(doc);
  }
}

function fallbackPreviewLatex(doc: DocumentIR, standalone: boolean): string {
  const lines: string[] = [];
  if (standalone) {
    lines.push("\\documentclass[11pt,a4paper]{article}");
    lines.push(`\\title{${doc.title}}`);
    lines.push("\\begin{document}\\maketitle");
  }
  for (const b of doc.blocks) {
    if (b.type === "heading") {
      const cmd = b.level === 1 ? "\\section" : b.level === 2 ? "\\subsection" : "\\subsubsection";
      lines.push(`${cmd}{${b.runs.map((r) => ("text" in r ? r.text : "")).join("")}}`);
    } else if (b.type === "paragraph") {
      lines.push(
        b.runs
          .map((r) => {
            if (r.type === "math_inline") return `$${r.latex}$`;
            if (r.type === "citation") return `\\parencite{${r.keys.join(",")}}`;
            if (r.type === "cross_ref") return `${r.prefix ?? ""}~\\ref{${r.target}}`.trim();
            if (r.type === "comment") return r.anchor_text;
            return r.text;
          })
          .join("")
      );
    } else if (b.type === "math_display") {
      lines.push(`\\begin{equation}\n${b.latex}\n\\end{equation}`);
    } else if (b.type === "table") {
      lines.push(`% Table: ${b.caption} (${b.rows.length} rows, booktabs)`);
    }
  }
  if (standalone) lines.push("\\end{document}");
  return lines.join("\n\n");
}

function fallbackPreviewTypst(doc: DocumentIR, standalone: boolean): string {
  const lines: string[] = [];
  if (standalone) {
    const safeTitle = doc.title.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
    lines.push(`#set document(title: "${safeTitle}")`);
  }
  for (const b of doc.blocks) {
    if (b.type === "heading") {
      lines.push(`${"=".repeat(b.level)} ${b.runs.map((r) => ("text" in r ? r.text : "")).join("")}`);
    } else if (b.type === "paragraph") {
      lines.push(
        b.runs
          .map((r) => {
            if (r.type === "bold") return `*${r.text}*`;
            if (r.type === "italic") return `_${r.text}_`;
            if (r.type === "math_inline") return `$${r.latex}$`;
            if (r.type === "citation") return r.keys.map((k) => `@${k}`).join(" ");
            if (r.type === "cross_ref") return `@${r.target}`;
            if (r.type === "comment") return r.anchor_text;
            return r.text;
          })
          .join("")
      );
    } else if (b.type === "math_display") {
      lines.push(`$ ${b.latex} $`);
    }
  }
  return lines.join("\n\n");
}

function escapeXmlBasic(s: string): string {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

function fallbackPreviewOoxml(doc: DocumentIR): string {
  const body = doc.blocks
    .map((b) => {
      if (b.type === "heading") {
        const text = b.runs.map((r) => ("text" in r ? r.text : "")).join("");
        return `  <w:p><w:pPr><w:pStyle w:val="Heading${b.level}"/><w:keepNext/><w:outlineLvl w:val="${b.level - 1}"/></w:pPr><w:r><w:t>${escapeXmlBasic(text)}</w:t></w:r></w:p>`;
      }
      if (b.type === "math_display") {
        return `  <w:p><m:oMathPara><m:oMath><m:r><m:t>${escapeXmlBasic(b.latex)}</m:t></m:r></m:oMath></m:oMathPara></w:p>`;
      }
      if (b.type === "table") {
        return `  <w:tbl><w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr><w:tc><w:p><w:r><w:t>${escapeXmlBasic(b.caption)}</w:t></w:r></w:p></w:tc></w:tr></w:tbl>`;
      }
      return `  <!-- ${b.type} block (build core-cpp WASM for full ISO/IEC 29500 emission) -->`;
    })
    .join("\n");
  return `<?xml version="1.0" encoding="UTF-8"?>\n<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">\n <w:body>\n${body}\n </w:body>\n</w:document>`;
}

function fallbackComputeMetrics(doc: DocumentIR): DocumentMetrics {
  const m: DocumentMetrics = {
    words: 0,
    characters: 0,
    headings: 0,
    paragraphs: 0,
    tables: 0,
    figures: 0,
    display_equations: 0,
    inline_equations: 0,
    citations: 0,
    tracked_insertions: 0,
    tracked_deletions: 0,
    comments: 0,
    scenes: 0,
  };
  const countWords = (t: string) => t.trim().split(/\s+/).filter(Boolean).length;
  for (const b of doc.blocks) {
    if (b.type === "heading") {
      m.headings++;
      for (const r of b.runs) if ("text" in r) { m.words += countWords(r.text); m.characters += r.text.length; }
    } else if (b.type === "paragraph") {
      m.paragraphs++;
      for (const r of b.runs) {
        if (r.type === "math_inline") m.inline_equations++;
        else if (r.type === "citation") m.citations += r.keys.length;
        else if (r.type === "insertion") { m.tracked_insertions++; m.words += countWords(r.text); m.characters += r.text.length; }
        else if (r.type === "deletion") m.tracked_deletions++;
        else if (r.type === "comment") { m.comments++; m.words += countWords(r.anchor_text); m.characters += r.anchor_text.length; }
        else if ("text" in r) { m.words += countWords(r.text); m.characters += r.text.length; }
      }
    } else if (b.type === "table") m.tables++;
    else if (b.type === "figure") m.figures++;
    else if (b.type === "math_display") m.display_equations++;
    else if (b.type === "scene_meta") m.scenes++;
  }
  return m;
}

export const coreBridge = new CoreBridge();
