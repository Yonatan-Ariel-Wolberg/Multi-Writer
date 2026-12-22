//! Multi-Writer NextGen Tauri v2 host library (macOS, Windows, Linux, iOS, Android).
//!
//! Bridges the unified responsive TypeScript UI to:
//!   1. `core-cpp` portable C++20 DocumentIR & deterministic LaTeX/Typst/OOXML emitters
//!   2. Local-first SQLite WAL + FTS5 project persistence (`storage.rs`)

pub mod ffi;
pub mod storage;

use serde::Serialize;
use std::sync::Mutex;
use storage::{BinderNodeRecord, CslReferenceRecord, PlottrBeatRecord, SearchHit, SnapshotRecord, StorageEngine};
use tauri::State;

pub struct AppState {
    pub storage: Mutex<StorageEngine>,
}

#[derive(Debug, Serialize)]
pub struct CoreInfo {
    pub version: String,
    pub abi_version: u32,
    pub runtime: &'static str,
}

#[tauri::command]
fn core_info() -> Result<CoreInfo, String> {
    ffi::verify_abi().map_err(|e| e.to_string())?;
    Ok(CoreInfo {
        version: ffi::core_version(),
        abi_version: ffi::core_abi_version(),
        runtime: "tauri-v2-native-cpp20",
    })
}

#[tauri::command]
fn normalize_ir(ir_json: String) -> Result<String, String> {
    ffi::ir_normalize_json(&ir_json).map_err(|e| e.to_string())
}

#[tauri::command]
fn emit_latex(ir_json: String, standalone: bool, include_scene_meta: bool) -> Result<String, String> {
    ffi::emit_latex(&ir_json, standalone, include_scene_meta).map_err(|e| e.to_string())
}

#[tauri::command]
fn emit_typst(ir_json: String, standalone: bool, include_scene_meta: bool) -> Result<String, String> {
    ffi::emit_typst(&ir_json, standalone, include_scene_meta).map_err(|e| e.to_string())
}

#[tauri::command]
fn emit_ooxml(ir_json: String, include_scene_meta: bool) -> Result<String, String> {
    ffi::emit_ooxml_document_xml(&ir_json, include_scene_meta).map_err(|e| e.to_string())
}

#[tauri::command]
fn compute_metrics(ir_json: String) -> Result<String, String> {
    ffi::compute_word_count_json(&ir_json).map_err(|e| e.to_string())
}

#[tauri::command]
fn ensure_project(
    state: State<'_, AppState>,
    id: String,
    title: String,
    language: String,
) -> Result<(), String> {
    let guard = state.storage.lock().map_err(|_| "storage lock poisoned".to_string())?;
    guard.ensure_project(&id, &title, &language).map_err(|e| e.to_string())
}

#[tauri::command]
fn save_binder_node(state: State<'_, AppState>, node: BinderNodeRecord) -> Result<(), String> {
    // Validate canonical IR before persisting to SQLite WAL
    let _ = ffi::ir_normalize_json(&node.ir_json).map_err(|e| e.to_string())?;
    let guard = state.storage.lock().map_err(|_| "storage lock poisoned".to_string())?;
    guard.upsert_binder_node(&node).map_err(|e| e.to_string())
}

#[tauri::command]
fn search_binder(
    state: State<'_, AppState>,
    project_id: String,
    query: String,
    limit: Option<i64>,
) -> Result<Vec<SearchHit>, String> {
    let guard = state.storage.lock().map_err(|_| "storage lock poisoned".to_string())?;
    guard
        .search_binder_fts(&project_id, &query, limit.unwrap_or(50).clamp(1, 200))
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn create_snapshot(
    state: State<'_, AppState>,
    node_id: String,
    label: String,
    sha256: String,
    ir_json: String,
    word_count: i64,
) -> Result<SnapshotRecord, String> {
    let snapshot_id = uuid::Uuid::new_v4().to_string();
    let guard = state.storage.lock().map_err(|_| "storage lock poisoned".to_string())?;
    guard
        .create_snapshot(&snapshot_id, &node_id, &label, &sha256, &ir_json, word_count)
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn record_word_log(
    state: State<'_, AppState>,
    project_id: String,
    log_date: String,
    word_count: i64,
    delta_words: i64,
    session_minutes: i64,
) -> Result<(), String> {
    let guard = state.storage.lock().map_err(|_| "storage lock poisoned".to_string())?;
    guard
        .record_daily_word_count(&project_id, &log_date, word_count, delta_words, session_minutes)
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn upsert_reference(state: State<'_, AppState>, reference: CslReferenceRecord) -> Result<(), String> {
    let guard = state.storage.lock().map_err(|_| "storage lock poisoned".to_string())?;
    guard.upsert_csl_reference(&reference).map_err(|e| e.to_string())
}

#[tauri::command]
fn list_plottr_beats(state: State<'_, AppState>, book_id: String) -> Result<Vec<PlottrBeatRecord>, String> {
    let guard = state.storage.lock().map_err(|_| "storage lock poisoned".to_string())?;
    guard.list_plottr_beats(&book_id).map_err(|e| e.to_string())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    ffi::verify_abi().expect("multiwriter_core C-ABI version mismatch");

    let db_path = std::env::var("MULTIWRITER_DB_PATH").ok();
    let storage = match db_path {
        Some(path) => StorageEngine::open(path).expect("failed to open Multi-Writer SQLite WAL"),
        None => StorageEngine::open_in_memory().expect("failed to initialize in-memory SQLite WAL"),
    };

    tauri::Builder::default()
        .manage(AppState {
            storage: Mutex::new(storage),
        })
        .invoke_handler(tauri::generate_handler![
            core_info,
            normalize_ir,
            emit_latex,
            emit_typst,
            emit_ooxml,
            compute_metrics,
            ensure_project,
            save_binder_node,
            search_binder,
            create_snapshot,
            record_word_log,
            upsert_reference,
            list_plottr_beats,
        ])
        .run(tauri::generate_context!())
        .expect("error while running Multi-Writer NextGen Tauri application");
}
