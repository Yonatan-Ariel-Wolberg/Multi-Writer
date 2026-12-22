#include "multiwriter/ir.hpp"
#include "multiwriter/json.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <sstream>

namespace multiwriter {

namespace {

std::string inline_kind_to_string(InlineRunKind k) {
    switch (k) {
        case InlineRunKind::Text:       return "text";
        case InlineRunKind::Bold:       return "bold";
        case InlineRunKind::Italic:     return "italic";
        case InlineRunKind::Code:       return "code";
        case InlineRunKind::MathInline: return "math_inline";
        case InlineRunKind::Citation:   return "citation";
        case InlineRunKind::CrossRef:   return "cross_ref";
        case InlineRunKind::Footnote:   return "footnote";
        case InlineRunKind::Insertion:  return "insertion";
        case InlineRunKind::Deletion:   return "deletion";
        case InlineRunKind::Comment:    return "comment";
    }
    return "text";
}

InlineRunKind inline_kind_from_string(const std::string& s) {
    if (s == "text")        return InlineRunKind::Text;
    if (s == "bold")        return InlineRunKind::Bold;
    if (s == "italic")      return InlineRunKind::Italic;
    if (s == "code")        return InlineRunKind::Code;
    if (s == "math_inline") return InlineRunKind::MathInline;
    if (s == "citation")    return InlineRunKind::Citation;
    if (s == "cross_ref")   return InlineRunKind::CrossRef;
    if (s == "footnote")    return InlineRunKind::Footnote;
    if (s == "insertion")   return InlineRunKind::Insertion;
    if (s == "deletion")    return InlineRunKind::Deletion;
    if (s == "comment")     return InlineRunKind::Comment;
    throw IrValidationError("Unknown inline run type: " + s);
}

std::string cell_align_to_string(CellAlign a) {
    switch (a) {
        case CellAlign::Left:   return "left";
        case CellAlign::Center: return "center";
        case CellAlign::Right:  return "right";
    }
    return "left";
}

CellAlign cell_align_from_string(const std::string& s) {
    if (s == "left" || s.empty()) return CellAlign::Left;
    if (s == "center")            return CellAlign::Center;
    if (s == "right")             return CellAlign::Right;
    throw IrValidationError("Unknown cell align: " + s);
}

std::string callout_kind_to_string(CalloutKind k) {
    switch (k) {
        case CalloutKind::Note:      return "note";
        case CalloutKind::Tip:       return "tip";
        case CalloutKind::Important: return "important";
        case CalloutKind::Warning:   return "warning";
        case CalloutKind::Caution:   return "caution";
    }
    return "note";
}

CalloutKind callout_kind_from_string(const std::string& s) {
    if (s == "note" || s.empty()) return CalloutKind::Note;
    if (s == "tip")               return CalloutKind::Tip;
    if (s == "important")         return CalloutKind::Important;
    if (s == "warning")           return CalloutKind::Warning;
    if (s == "caution")           return CalloutKind::Caution;
    throw IrValidationError("Unknown callout kind: " + s);
}

std::string scene_status_to_string(SceneStatus st) {
    switch (st) {
        case SceneStatus::Outline: return "outline";
        case SceneStatus::Draft:   return "draft";
        case SceneStatus::Revised: return "revised";
        case SceneStatus::Final:   return "final";
    }
    return "draft";
}

SceneStatus scene_status_from_string(const std::string& s) {
    if (s == "outline")            return SceneStatus::Outline;
    if (s == "draft" || s.empty()) return SceneStatus::Draft;
    if (s == "revised")            return SceneStatus::Revised;
    if (s == "final")              return SceneStatus::Final;
    throw IrValidationError("Unknown scene status: " + s);
}

std::string block_kind_to_string(BlockKind k) {
    switch (k) {
        case BlockKind::Heading:     return "heading";
        case BlockKind::Paragraph:   return "paragraph";
        case BlockKind::Table:       return "table";
        case BlockKind::Figure:      return "figure";
        case BlockKind::MathDisplay: return "math_display";
        case BlockKind::Callout:     return "callout";
        case BlockKind::CodeBlock:   return "code_block";
        case BlockKind::SceneMeta:   return "scene_meta";
    }
    return "paragraph";
}

BlockKind block_kind_from_string(const std::string& s) {
    if (s == "heading")      return BlockKind::Heading;
    if (s == "paragraph")    return BlockKind::Paragraph;
    if (s == "table")        return BlockKind::Table;
    if (s == "figure")       return BlockKind::Figure;
    if (s == "math_display") return BlockKind::MathDisplay;
    if (s == "callout")      return BlockKind::Callout;
    if (s == "code_block")   return BlockKind::CodeBlock;
    if (s == "scene_meta")   return BlockKind::SceneMeta;
    throw IrValidationError("Unknown block type: " + s);
}

std::vector<std::string> parse_string_array(const json::Value* val) {
    std::vector<std::string> out;
    if (!val || val->is_null()) return out;
    const auto& arr = val->as_array();
    out.reserve(arr.size());
    for (const auto& item : arr) {
        out.push_back(item.as_string());
    }
    return out;
}

json::Value serialize_string_array(const std::vector<std::string>& items) {
    json::Value::Array arr;
    arr.reserve(items.size());
    for (const auto& s : items) {
        arr.emplace_back(s);
    }
    return json::Value(std::move(arr));
}

InlineRun parse_inline_run(const json::Value& v) {
    if (!v.is_object()) throw IrValidationError("InlineRun must be a JSON object");
    const auto* type_val = v.get("type");
    if (!type_val || !type_val->is_string()) {
        throw IrValidationError("InlineRun missing string 'type'");
    }

    InlineRun run;
    run.kind = inline_kind_from_string(type_val->as_string());
    if (const auto* x = v.get("text"))        run.text = x->as_string_or();
    if (const auto* x = v.get("latex"))       run.latex = x->as_string_or();
    if (const auto* x = v.get("keys"))        run.citation_keys = parse_string_array(x);
    if (const auto* x = v.get("locator"))     run.locator = x->as_string_or();
    if (const auto* x = v.get("prefix"))      run.prefix = x->as_string_or();
    if (const auto* x = v.get("target"))      run.target = x->as_string_or();
    if (const auto* x = v.get("id"))          run.revision_id = x->as_string_or();
    if (const auto* x = v.get("author"))      run.author = x->as_string_or();
    if (const auto* x = v.get("timestamp"))   run.timestamp = x->as_string_or();
    if (const auto* x = v.get("anchor_text")) run.anchor_text = x->as_string_or();
    if (const auto* x = v.get("body"))        run.comment_body = x->as_string_or();
    return run;
}

json::Value serialize_inline_run(const InlineRun& run) {
    json::Value::Object obj;
    obj["type"] = inline_kind_to_string(run.kind);
    switch (run.kind) {
        case InlineRunKind::Text:
        case InlineRunKind::Bold:
        case InlineRunKind::Italic:
        case InlineRunKind::Code:
        case InlineRunKind::Footnote:
            obj["text"] = run.text;
            break;
        case InlineRunKind::MathInline:
            obj["latex"] = run.latex;
            break;
        case InlineRunKind::Citation:
            obj["keys"] = serialize_string_array(run.citation_keys);
            if (!run.locator.empty()) obj["locator"] = run.locator;
            if (!run.prefix.empty())  obj["prefix"] = run.prefix;
            break;
        case InlineRunKind::CrossRef:
            obj["target"] = run.target;
            if (!run.prefix.empty()) obj["prefix"] = run.prefix;
            break;
        case InlineRunKind::Insertion:
        case InlineRunKind::Deletion:
            obj["id"] = run.revision_id;
            obj["author"] = run.author;
            obj["timestamp"] = run.timestamp;
            obj["text"] = run.text;
            break;
        case InlineRunKind::Comment:
            obj["id"] = run.revision_id;
            obj["author"] = run.author;
            obj["timestamp"] = run.timestamp;
            obj["anchor_text"] = run.anchor_text;
            obj["body"] = run.comment_body;
            break;
    }
    return json::Value(std::move(obj));
}

std::vector<InlineRun> parse_runs(const json::Value* val) {
    std::vector<InlineRun> runs;
    if (!val || val->is_null()) return runs;
    const auto& arr = val->as_array();
    runs.reserve(arr.size());
    for (const auto& item : arr) {
        runs.push_back(parse_inline_run(item));
    }
    return runs;
}

json::Value serialize_runs(const std::vector<InlineRun>& runs) {
    json::Value::Array arr;
    arr.reserve(runs.size());
    for (const auto& r : runs) {
        arr.push_back(serialize_inline_run(r));
    }
    return json::Value(std::move(arr));
}

TableCell parse_table_cell(const json::Value& v) {
    if (!v.is_object()) throw IrValidationError("TableCell must be a JSON object");
    TableCell c;
    c.runs = parse_runs(v.get("runs"));
    if (const auto* x = v.get("colspan"))   c.colspan = static_cast<int>(x->as_int(1));
    if (const auto* x = v.get("rowspan"))   c.rowspan = static_cast<int>(x->as_int(1));
    if (const auto* x = v.get("align"))     c.align = cell_align_from_string(x->as_string_or("left"));
    if (const auto* x = v.get("is_header")) c.is_header = x->as_bool(false);
    return c;
}

json::Value serialize_table_cell(const TableCell& c) {
    json::Value::Object obj;
    obj["runs"] = serialize_runs(c.runs);
    obj["colspan"] = c.colspan;
    obj["rowspan"] = c.rowspan;
    obj["align"] = cell_align_to_string(c.align);
    obj["is_header"] = c.is_header;
    return json::Value(std::move(obj));
}

Block parse_block(const json::Value& v) {
    if (!v.is_object()) throw IrValidationError("Block must be a JSON object");
    const auto* type_val = v.get("type");
    if (!type_val || !type_val->is_string()) {
        throw IrValidationError("Block missing string 'type'");
    }

    Block b;
    b.kind = block_kind_from_string(type_val->as_string());
    if (const auto* x = v.get("id"))    b.id = x->as_string_or();
    if (const auto* x = v.get("label")) b.label = x->as_string_or();

    switch (b.kind) {
        case BlockKind::Heading:
            if (const auto* x = v.get("level")) b.level = static_cast<int>(x->as_int(1));
            b.runs = parse_runs(v.get("runs"));
            break;
        case BlockKind::Paragraph:
            b.runs = parse_runs(v.get("runs"));
            break;
        case BlockKind::Table:
            if (const auto* x = v.get("caption"))     b.caption = x->as_string_or();
            if (const auto* x = v.get("header_rows")) b.header_rows = static_cast<int>(x->as_int(1));
            if (const auto* rows_val = v.get("rows")) {
                for (const auto& rv : rows_val->as_array()) {
                    TableRow row;
                    if (rv.is_object()) {
                        if (const auto* cells_val = rv.get("cells")) {
                            for (const auto& cv : cells_val->as_array()) {
                                row.cells.push_back(parse_table_cell(cv));
                            }
                        }
                    } else if (rv.is_array()) {
                        for (const auto& cv : rv.as_array()) {
                            row.cells.push_back(parse_table_cell(cv));
                        }
                    } else {
                        throw IrValidationError("TableRow must be object with 'cells' or array");
                    }
                    b.rows.push_back(std::move(row));
                }
            }
            break;
        case BlockKind::Figure:
            if (const auto* x = v.get("src"))            b.src = x->as_string_or();
            if (const auto* x = v.get("caption"))        b.caption = x->as_string_or();
            if (const auto* x = v.get("alt"))            b.alt = x->as_string_or();
            if (const auto* x = v.get("width_fraction")) b.width_fraction = x->as_double(0.85);
            break;
        case BlockKind::MathDisplay:
            if (const auto* x = v.get("latex"))           b.latex = x->as_string_or();
            if (const auto* x = v.get("equation_number")) b.equation_number = x->as_string_or();
            break;
        case BlockKind::Callout:
            if (const auto* x = v.get("kind"))  b.callout_kind = callout_kind_from_string(x->as_string_or("note"));
            if (const auto* x = v.get("title")) b.callout_title = x->as_string_or();
            b.runs = parse_runs(v.get("runs"));
            break;
        case BlockKind::CodeBlock:
            if (const auto* x = v.get("language")) b.code_language = x->as_string_or();
            if (const auto* x = v.get("caption"))  b.caption = x->as_string_or();
            if (const auto* x = v.get("code"))     b.code = x->as_string_or();
            break;
        case BlockKind::SceneMeta: {
            SceneMeta& sm = b.scene_meta;
            if (const auto* x = v.get("scene_title"))      sm.scene_title = x->as_string_or();
            if (const auto* x = v.get("status"))           sm.status = scene_status_from_string(x->as_string_or("draft"));
            if (const auto* x = v.get("pov_character"))    sm.pov_character = x->as_string_or();
            if (const auto* x = v.get("goal"))             sm.goal = x->as_string_or();
            if (const auto* x = v.get("conflict"))         sm.conflict = x->as_string_or();
            if (const auto* x = v.get("outcome"))          sm.outcome = x->as_string_or();
            if (const auto* x = v.get("characters"))       sm.characters = parse_string_array(x);
            if (const auto* x = v.get("locations"))        sm.locations = parse_string_array(x);
            if (const auto* x = v.get("items"))            sm.items = parse_string_array(x);
            if (const auto* x = v.get("plotline"))         sm.plotline = x->as_string_or();
            if (const auto* x = v.get("beat_summary"))     sm.beat_summary = x->as_string_or();
            if (const auto* x = v.get("relevance"))        sm.relevance = static_cast<int>(x->as_int(5));
            if (const auto* x = v.get("tension"))          sm.tension = static_cast<int>(x->as_int(5));
            if (const auto* x = v.get("humor"))            sm.humor = static_cast<int>(x->as_int(1));
            if (const auto* x = v.get("quality"))          sm.quality = static_cast<int>(x->as_int(5));
            if (const auto* x = v.get("duration_minutes")) sm.duration_minutes = static_cast<int>(x->as_int(30));
            if (const auto* x = v.get("unused"))           sm.unused = x->as_bool(false);
            if (const auto* x = v.get("word_target"))      sm.word_target = static_cast<int>(x->as_int(1500));
            break;
        }
    }
    return b;
}

json::Value serialize_block(const Block& b) {
    json::Value::Object obj;
    obj["type"] = block_kind_to_string(b.kind);
    if (!b.id.empty()) obj["id"] = b.id;

    switch (b.kind) {
        case BlockKind::Heading:
            obj["level"] = b.level;
            if (!b.label.empty()) obj["label"] = b.label;
            obj["runs"] = serialize_runs(b.runs);
            break;
        case BlockKind::Paragraph:
            obj["runs"] = serialize_runs(b.runs);
            break;
        case BlockKind::Table: {
            if (!b.label.empty()) obj["label"] = b.label;
            obj["caption"] = b.caption;
            obj["header_rows"] = b.header_rows;
            json::Value::Array rows_arr;
            rows_arr.reserve(b.rows.size());
            for (const auto& r : b.rows) {
                json::Value::Object row_obj;
                json::Value::Array cells_arr;
                cells_arr.reserve(r.cells.size());
                for (const auto& c : r.cells) {
                    cells_arr.push_back(serialize_table_cell(c));
                }
                row_obj["cells"] = json::Value(std::move(cells_arr));
                rows_arr.emplace_back(std::move(row_obj));
            }
            obj["rows"] = json::Value(std::move(rows_arr));
            break;
        }
        case BlockKind::Figure:
            if (!b.label.empty()) obj["label"] = b.label;
            obj["src"] = b.src;
            obj["caption"] = b.caption;
            obj["alt"] = b.alt;
            obj["width_fraction"] = b.width_fraction;
            break;
        case BlockKind::MathDisplay:
            if (!b.label.empty()) obj["label"] = b.label;
            obj["latex"] = b.latex;
            obj["equation_number"] = b.equation_number;
            break;
        case BlockKind::Callout:
            obj["kind"] = callout_kind_to_string(b.callout_kind);
            obj["title"] = b.callout_title;
            obj["runs"] = serialize_runs(b.runs);
            break;
        case BlockKind::CodeBlock:
            obj["language"] = b.code_language;
            if (!b.caption.empty()) obj["caption"] = b.caption;
            obj["code"] = b.code;
            break;
        case BlockKind::SceneMeta: {
            const SceneMeta& sm = b.scene_meta;
            obj["scene_title"] = sm.scene_title;
            obj["status"] = scene_status_to_string(sm.status);
            obj["pov_character"] = sm.pov_character;
            obj["goal"] = sm.goal;
            obj["conflict"] = sm.conflict;
            obj["outcome"] = sm.outcome;
            obj["characters"] = serialize_string_array(sm.characters);
            obj["locations"] = serialize_string_array(sm.locations);
            obj["items"] = serialize_string_array(sm.items);
            obj["plotline"] = sm.plotline;
            obj["beat_summary"] = sm.beat_summary;
            obj["relevance"] = sm.relevance;
            obj["tension"] = sm.tension;
            obj["humor"] = sm.humor;
            obj["quality"] = sm.quality;
            obj["duration_minutes"] = sm.duration_minutes;
            obj["unused"] = sm.unused;
            obj["word_target"] = sm.word_target;
            break;
        }
    }
    return json::Value(std::move(obj));
}

int64_t count_words_in_text(std::string_view sv) {
    int64_t words = 0;
    bool in_word = false;
    for (unsigned char c : sv) {
        if (std::isspace(c)) {
            in_word = false;
        } else {
            if (!in_word) {
                ++words;
                in_word = true;
            }
        }
    }
    return words;
}

void accumulate_run_metrics(const std::vector<InlineRun>& runs, DocumentMetrics& m) {
    for (const auto& r : runs) {
        switch (r.kind) {
            case InlineRunKind::Text:
            case InlineRunKind::Bold:
            case InlineRunKind::Italic:
            case InlineRunKind::Code:
            case InlineRunKind::Footnote:
                m.words += count_words_in_text(r.text);
                m.characters += static_cast<int64_t>(r.text.size());
                break;
            case InlineRunKind::MathInline:
                ++m.inline_equations;
                break;
            case InlineRunKind::Citation:
                m.citations += static_cast<int64_t>(r.citation_keys.size());
                break;
            case InlineRunKind::CrossRef:
                break;
            case InlineRunKind::Insertion:
                ++m.tracked_insertions;
                m.words += count_words_in_text(r.text);
                m.characters += static_cast<int64_t>(r.text.size());
                break;
            case InlineRunKind::Deletion:
                ++m.tracked_deletions;
                break;
            case InlineRunKind::Comment:
                ++m.comments;
                m.words += count_words_in_text(r.anchor_text);
                m.characters += static_cast<int64_t>(r.anchor_text.size());
                break;
        }
    }
}

} // namespace

std::string escape_xml(std::string_view input) {
    std::string out;
    out.reserve(input.size() + 16);
    for (unsigned char c : input) {
        if (c < 0x20 && c != '\t' && c != '\n' && c != '\r') {
            continue; // Strip illegal XML 1.0 control characters
        }
        switch (c) {
            case '&':  out += "&amp;";  break;
            case '<':  out += "&lt;";   break;
            case '>':  out += "&gt;";   break;
            case '"':  out += "&quot;"; break;
            case '\'': out += "&apos;"; break;
            default:   out.push_back(static_cast<char>(c)); break;
        }
    }
    return out;
}

std::string escape_xml_comment(std::string_view input) {
    std::string out;
    out.reserve(input.size());
    for (size_t i = 0; i < input.size(); ++i) {
        char c = input[i];
        if (static_cast<unsigned char>(c) < 0x20 && c != '\t' && c != '\n' && c != '\r') {
            continue;
        }
        if (c == '-' && i + 1 < input.size() && input[i + 1] == '-') {
            out += "- -";
            ++i;
        } else {
            out.push_back(c);
        }
    }
    if (!out.empty() && out.back() == '-') {
        out.push_back(' ');
    }
    return out;
}

std::string escape_latex(std::string_view input) {
    // Single-pass escaping guarantees backslashes are NEVER double-escaped.
    std::string out;
    out.reserve(input.size() + 16);
    for (char c : input) {
        switch (c) {
            case '\\': out += "\\textbackslash{}"; break;
            case '{':  out += "\\{"; break;
            case '}':  out += "\\}"; break;
            case '$':  out += "\\$"; break;
            case '&':  out += "\\&"; break;
            case '#':  out += "\\#"; break;
            case '%':  out += "\\%"; break;
            case '_':  out += "\\_"; break;
            case '~':  out += "\\textasciitilde{}"; break;
            case '^':  out += "\\textasciicircum{}"; break;
            default:   out.push_back(c); break;
        }
    }
    return out;
}

std::string escape_typst_markup(std::string_view input) {
    std::string out;
    out.reserve(input.size() + 16);
    for (char c : input) {
        switch (c) {
            case '\\':
            case '#':
            case '*':
            case '_':
            case '`':
            case '$':
            case '<':
            case '>':
            case '@':
            case '[':
            case ']':
            case '~':
                out.push_back('\\');
                out.push_back(c);
                break;
            default:
                out.push_back(c);
                break;
        }
    }
    return out;
}

std::string escape_typst_string(std::string_view input) {
    std::string out;
    out.reserve(input.size() + 8);
    for (char c : input) {
        switch (c) {
            case '\\': out += "\\\\"; break;
            case '"':  out += "\\\""; break;
            case '\n': out += "\\n";  break;
            case '\r': out += "\\r";  break;
            case '\t': out += "\\t";  break;
            default:   out.push_back(c); break;
        }
    }
    return out;
}

std::string sanitize_identifier(std::string_view input) {
    std::string out;
    out.reserve(input.size());
    for (unsigned char c : input) {
        if (std::isalnum(c) || c == ':' || c == '_' || c == '-' || c == '.') {
            out.push_back(static_cast<char>(c));
        } else if (std::isspace(c)) {
            out.push_back('-');
        }
    }
    return out;
}

void validate_document(const Document& doc) {
    if (doc.schema_version.empty()) {
        throw IrValidationError("Document.schema_version must not be empty");
    }
    for (size_t i = 0; i < doc.blocks.size(); ++i) {
        const auto& b = doc.blocks[i];
        if (b.kind == BlockKind::Heading) {
            if (b.level < 1 || b.level > 6) {
                throw IrValidationError("Heading level out of range [1..6] at block " + std::to_string(i));
            }
        } else if (b.kind == BlockKind::Table) {
            if (b.header_rows < 0) {
                throw IrValidationError("Table header_rows must be >= 0 at block " + std::to_string(i));
            }
            for (const auto& row : b.rows) {
                for (const auto& cell : row.cells) {
                    if (cell.colspan < 1 || cell.rowspan < 1) {
                        throw IrValidationError("Table cell colspan/rowspan must be >= 1 at block " + std::to_string(i));
                    }
                }
            }
        } else if (b.kind == BlockKind::Figure) {
            if (!std::isfinite(b.width_fraction) || b.width_fraction <= 0.0 || b.width_fraction > 1.0) {
                throw IrValidationError("Figure width_fraction must be in (0, 1] at block " + std::to_string(i));
            }
        } else if (b.kind == BlockKind::SceneMeta) {
            const auto& sm = b.scene_meta;
            auto check_rating = [&](int v, const char* field) {
                if (v < 0 || v > 10) {
                    throw IrValidationError(std::string("SceneMeta.") + field + " out of range [0..10]");
                }
            };
            check_rating(sm.relevance, "relevance");
            check_rating(sm.tension, "tension");
            check_rating(sm.humor, "humor");
            check_rating(sm.quality, "quality");
            if (sm.duration_minutes < 0 || sm.word_target < 0) {
                throw IrValidationError("SceneMeta duration_minutes and word_target must be >= 0");
            }
        }
    }
}

Document document_from_json(std::string_view json_str) {
    json::Value root = json::parse(json_str);
    if (!root.is_object()) {
        throw IrValidationError("Document root must be a JSON object");
    }

    Document doc;
    if (const auto* x = root.get("schema_version"))    doc.schema_version = x->as_string_or("1.0.0");
    if (const auto* x = root.get("id"))                doc.id = x->as_string_or();
    if (const auto* x = root.get("title"))             doc.title = x->as_string_or();
    if (const auto* x = root.get("subtitle"))          doc.subtitle = x->as_string_or();
    if (const auto* x = root.get("authors"))           doc.authors = parse_string_array(x);
    if (const auto* x = root.get("language"))          doc.language = x->as_string_or("en-GB");
    if (const auto* x = root.get("bibliography_file")) doc.bibliography_file = x->as_string_or();

    if (const auto* blocks_val = root.get("blocks")) {
        const auto& arr = blocks_val->as_array();
        doc.blocks.reserve(arr.size());
        for (const auto& bv : arr) {
            doc.blocks.push_back(parse_block(bv));
        }
    }

    validate_document(doc);
    return doc;
}

std::string document_to_json(const Document& doc) {
    validate_document(doc);
    json::Value::Object root;
    root["schema_version"] = doc.schema_version;
    root["id"] = doc.id;
    root["title"] = doc.title;
    if (!doc.subtitle.empty()) root["subtitle"] = doc.subtitle;
    root["authors"] = serialize_string_array(doc.authors);
    root["language"] = doc.language;
    if (!doc.bibliography_file.empty()) root["bibliography_file"] = doc.bibliography_file;

    json::Value::Array blocks_arr;
    blocks_arr.reserve(doc.blocks.size());
    for (const auto& b : doc.blocks) {
        blocks_arr.push_back(serialize_block(b));
    }
    root["blocks"] = json::Value(std::move(blocks_arr));
    return json::stringify(json::Value(std::move(root)));
}

DocumentMetrics compute_document_metrics(const Document& doc) {
    DocumentMetrics m;
    for (const auto& b : doc.blocks) {
        switch (b.kind) {
            case BlockKind::Heading:
                ++m.headings;
                accumulate_run_metrics(b.runs, m);
                break;
            case BlockKind::Paragraph:
                ++m.paragraphs;
                accumulate_run_metrics(b.runs, m);
                break;
            case BlockKind::Table:
                ++m.tables;
                m.words += count_words_in_text(b.caption);
                for (const auto& r : b.rows) {
                    for (const auto& c : r.cells) {
                        accumulate_run_metrics(c.runs, m);
                    }
                }
                break;
            case BlockKind::Figure:
                ++m.figures;
                m.words += count_words_in_text(b.caption);
                break;
            case BlockKind::MathDisplay:
                ++m.display_equations;
                break;
            case BlockKind::Callout:
                m.words += count_words_in_text(b.callout_title);
                accumulate_run_metrics(b.runs, m);
                break;
            case BlockKind::CodeBlock:
                m.words += count_words_in_text(b.caption);
                break;
            case BlockKind::SceneMeta:
                ++m.scenes;
                break;
        }
    }
    return m;
}

std::string metrics_to_json(const DocumentMetrics& m) {
    json::Value::Object obj;
    obj["words"] = m.words;
    obj["characters"] = m.characters;
    obj["headings"] = m.headings;
    obj["paragraphs"] = m.paragraphs;
    obj["tables"] = m.tables;
    obj["figures"] = m.figures;
    obj["display_equations"] = m.display_equations;
    obj["inline_equations"] = m.inline_equations;
    obj["citations"] = m.citations;
    obj["tracked_insertions"] = m.tracked_insertions;
    obj["tracked_deletions"] = m.tracked_deletions;
    obj["comments"] = m.comments;
    obj["scenes"] = m.scenes;
    return json::stringify(json::Value(std::move(obj)));
}

} // namespace multiwriter
