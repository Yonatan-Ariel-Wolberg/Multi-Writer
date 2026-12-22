#pragma once

/*
 * Multi-Writer NextGen Canonical Structured Document IR (MIT License)
 *
 * Single source of truth mirrored identically in:
 *   - C++20: nextgen/core-cpp/include/multiwriter/ir.hpp
 *   - Rust:  nextgen/src-tauri/src/ffi.rs
 *   - TS:    nextgen/ui/src/ir/schema.ts
 */

#include <cstdint>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace multiwriter {

class IrValidationError : public std::runtime_error {
public:
    explicit IrValidationError(const std::string& msg) : std::runtime_error(msg) {}
};

enum class InlineRunKind {
    Text,
    Bold,
    Italic,
    Code,
    MathInline,
    Citation,
    CrossRef,
    Footnote,
    Insertion,
    Deletion,
    Comment
};

struct InlineRun {
    InlineRunKind kind{InlineRunKind::Text};
    std::string text;                        // Text, Bold, Italic, Code, Footnote, Insertion, Deletion
    std::string latex;                       // MathInline
    std::vector<std::string> citation_keys;  // Citation
    std::string locator;                     // Citation (e.g. "p. 42")
    std::string prefix;                      // Citation / CrossRef (e.g. "see", "Table")
    std::string target;                      // CrossRef target label
    std::string revision_id;                 // Insertion, Deletion, Comment
    std::string author;                      // Insertion, Deletion, Comment
    std::string timestamp;                   // ISO-8601 UTC timestamp (Insertion, Deletion, Comment)
    std::string anchor_text;                 // Comment anchored prose
    std::string comment_body;                // Comment note body
};

enum class CellAlign {
    Left,
    Center,
    Right
};

struct TableCell {
    std::vector<InlineRun> runs;
    int colspan{1};
    int rowspan{1};
    CellAlign align{CellAlign::Left};
    bool is_header{false};
};

struct TableRow {
    std::vector<TableCell> cells;
};

enum class CalloutKind {
    Note,
    Tip,
    Important,
    Warning,
    Caution
};

enum class SceneStatus {
    Outline,
    Draft,
    Revised,
    Final
};

struct SceneMeta {
    std::string scene_title;
    SceneStatus status{SceneStatus::Draft};
    std::string pov_character;
    std::string goal;                // yWriter 7 <Goal>
    std::string conflict;            // yWriter 7 <Conflict>
    std::string outcome;             // yWriter 7 <Outcome>
    std::vector<std::string> characters;
    std::vector<std::string> locations;
    std::vector<std::string> items;
    std::string plotline;            // Plottr swimlane
    std::string beat_summary;        // Plottr beat card summary
    int relevance{5};                // yWriter 7 <Relevance> (1..10)
    int tension{5};                  // yWriter 7 <Tension> (1..10)
    int humor{1};                    // yWriter 7 <Humor> (1..10)
    int quality{5};                  // yWriter 7 <Quality> (1..10)
    int duration_minutes{30};        // yWriter 7 <LastsMinutes>
    bool unused{false};              // yWriter 7 <Unused>
    int word_target{1500};           // Scrivener/yWriter target
};

enum class BlockKind {
    Heading,
    Paragraph,
    Table,
    Figure,
    MathDisplay,
    Callout,
    CodeBlock,
    SceneMeta
};

struct Block {
    BlockKind kind{BlockKind::Paragraph};
    std::string id;

    // Heading
    int level{1};

    // Shared label (Heading, Table, Figure, MathDisplay)
    std::string label;

    // Inline runs (Heading, Paragraph, Callout)
    std::vector<InlineRun> runs;

    // Table
    std::string caption;
    int header_rows{1};
    std::vector<TableRow> rows;

    // Figure
    std::string src;
    std::string alt;
    double width_fraction{0.85};

    // MathDisplay
    std::string latex;
    std::string equation_number;

    // Callout
    CalloutKind callout_kind{CalloutKind::Note};
    std::string callout_title;

    // CodeBlock
    std::string code_language;
    std::string code;

    // SceneMeta
    SceneMeta scene_meta;
};

struct Document {
    std::string schema_version{"1.0.0"};
    std::string id;
    std::string title;
    std::string subtitle;
    std::vector<std::string> authors;
    std::string language{"en-GB"};
    std::string bibliography_file;
    std::vector<Block> blocks;
};

struct EmitOptions {
    bool standalone{true};
    bool include_scene_meta{false};
};

struct DocumentMetrics {
    int64_t words{0};
    int64_t characters{0};
    int64_t headings{0};
    int64_t paragraphs{0};
    int64_t tables{0};
    int64_t figures{0};
    int64_t display_equations{0};
    int64_t inline_equations{0};
    int64_t citations{0};
    int64_t tracked_insertions{0};
    int64_t tracked_deletions{0};
    int64_t comments{0};
    int64_t scenes{0};
};

// Deterministic escaping & identifier sanitization
std::string escape_xml(std::string_view input);
std::string escape_xml_comment(std::string_view input);
std::string escape_latex(std::string_view input);
std::string escape_typst_markup(std::string_view input);
std::string escape_typst_string(std::string_view input);
std::string sanitize_identifier(std::string_view input);

// Canonical DocumentIR JSON roundtrip & validation
Document document_from_json(std::string_view json_str);
std::string document_to_json(const Document& doc);
void validate_document(const Document& doc);

// Deterministic AST-aware metrics
DocumentMetrics compute_document_metrics(const Document& doc);
std::string metrics_to_json(const DocumentMetrics& metrics);

// Single-source deterministic emitters
std::string emit_latex(const Document& doc, const EmitOptions& options = {});
std::string emit_typst(const Document& doc, const EmitOptions& options = {});
std::string emit_ooxml_document_xml(const Document& doc, const EmitOptions& options = {});

} // namespace multiwriter
