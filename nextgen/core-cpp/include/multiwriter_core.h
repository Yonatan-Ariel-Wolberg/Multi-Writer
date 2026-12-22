#ifndef MULTIWRITER_CORE_H
#define MULTIWRITER_CORE_H

/*
 * Multi-Writer NextGen C-ABI Foreign Function Interface (MIT License)
 *
 * Strictly C99/C11-compatible ABI boundary shared across:
 *   - Rust / Tauri v2 host (macOS, Windows, Linux, iOS, Android)
 *   - Swift / Objective-C++ bridge (iOS / iPadOS static .xcframework)
 *   - Android JNI / Kotlin host bridge (Android NDK .so)
 *   - Emscripten WebAssembly module (Offline Web PWA WebWorker)
 *
 * Guarantees:
 *   - Zero C++ types, templates, std::string, or exceptions cross this boundary.
 *   - All returned strings are UTF-8, null-terminated, heap-allocated by core-cpp,
 *     and MUST be released by calling mw_free_string() or mw_free_result().
 */

#include <stddef.h>
#include <stdint.h>

#if defined(__EMSCRIPTEN__)
  #include <emscripten/emscripten.h>
  #define MW_API EMSCRIPTEN_KEEPALIVE
#elif defined(_WIN32) || defined(__CYGWIN__)
  #if defined(MW_STATIC_LIB)
    #define MW_API
  #elif defined(MW_BUILDING_SHARED)
    #define MW_API __declspec(dllexport)
  #else
    #define MW_API __declspec(dllimport)
  #endif
#else
  #if defined(__GNUC__) || defined(__clang__)
    #define MW_API __attribute__((visibility("default")))
  #else
    #define MW_API
  #endif
#endif

#ifdef __cplusplus
extern "C" {
#endif

#define MW_CORE_ABI_VERSION 1u

typedef enum MwStatusCode {
    MW_OK = 0,
    MW_ERR_NULL_ARG = 1,
    MW_ERR_INVALID_JSON = 2,
    MW_ERR_VALIDATION = 3,
    MW_ERR_INTERNAL = 4
} MwStatusCode;

typedef struct MwStringResult {
    int32_t status_code;    /* MwStatusCode value (0 == MW_OK) */
    char* data;             /* UTF-8 payload on success, NULL on failure */
    size_t length;          /* Byte length of data excluding trailing NUL */
    char* error_message;    /* UTF-8 diagnostic on failure, NULL on success */
} MwStringResult;

/* Static version metadata (do NOT pass to mw_free_string). */
MW_API const char* mw_core_version(void);
MW_API uint32_t mw_core_abi_version(void);

/*
 * Parse, validate, and re-serialize a canonical DocumentIR JSON payload.
 * Guarantees deterministic schema normalization across all hosts.
 */
MW_API MwStringResult mw_ir_normalize_json(const char* ir_json);

/*
 * Emit deterministic LaTeX source from canonical DocumentIR JSON.
 * standalone != 0 emits full preamble + \begin{document}...\end{document}.
 * include_scene_meta != 0 emits scene metadata callouts in addition to comments.
 */
MW_API MwStringResult mw_emit_latex(
    const char* ir_json,
    int32_t standalone,
    int32_t include_scene_meta
);

/*
 * Emit deterministic Typst source from canonical DocumentIR JSON.
 * Runs fully in-process with zero external TeX binaries on iOS/Android/Web.
 */
MW_API MwStringResult mw_emit_typst(
    const char* ir_json,
    int32_t standalone,
    int32_t include_scene_meta
);

/*
 * Emit deterministic ISO/IEC 29500 OpenXML WordprocessingML (word/document.xml)
 * with native heading keepNext/outlineLvl, widowControl, repeating table headers
 * (w:tblHeader), w:cantSplit, w:gridSpan/w:vMerge, native Track Changes
 * (w:ins / w:del), comment range markers, and OMML (m:oMathPara / m:oMath).
 */
MW_API MwStringResult mw_emit_ooxml_document_xml(
    const char* ir_json,
    int32_t include_scene_meta
);

/*
 * Compute AST-aware document metrics (words, characters, headings, paragraphs,
 * tables, figures, equations, citations, tracked_changes, comments, scenes)
 * as a JSON object string.
 */
MW_API MwStringResult mw_compute_word_count_json(const char* ir_json);

/*
 * Release a heap string allocated by core-cpp (NULL-safe no-op).
 */
MW_API void mw_free_string(char* ptr);

/*
 * Release both data and error_message buffers inside a MwStringResult and
 * zero out its pointers (NULL-safe no-op).
 */
MW_API void mw_free_result(MwStringResult* result);

#ifdef __cplusplus
}
#endif

#endif /* MULTIWRITER_CORE_H */
