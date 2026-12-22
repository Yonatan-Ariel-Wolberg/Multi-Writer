#include "multiwriter/ir.hpp"

#include <algorithm>
#include <cctype>
#include <iomanip>
#include <map>
#include <sstream>
#include <unordered_map>

namespace multiwriter {

namespace {

// ---------------------------------------------------------------------------
// Shared Math Tokenizer (LaTeX -> OMML and LaTeX -> Typst)
// Matches full \command tokens so \in NEVER corrupts \infty or \int.
// ---------------------------------------------------------------------------

const std::unordered_map<std::string, std::string>& latex_to_unicode_symbols() {
    static const std::unordered_map<std::string, std::string> kMap = {
        {"alpha", "\xCE\xB1"}, {"beta", "\xCE\xB2"}, {"gamma", "\xCE\xB3"},
        {"delta", "\xCE\xB4"}, {"epsilon", "\xCE\xB5"}, {"varepsilon", "\xCE\xB5"},
        {"zeta", "\xCE\xB6"}, {"eta", "\xCE\xB7"}, {"theta", "\xCE\xB8"},
        {"iota", "\xCE\xB9"}, {"kappa", "\xCE\xBA"}, {"lambda", "\xCE\xBB"},
        {"mu", "\xCE\xBC"}, {"nu", "\xCE\xBD"}, {"xi", "\xCE\xBE"},
        {"pi", "\xCF\x80"}, {"rho", "\xCF\x81"}, {"sigma", "\xCF\x83"},
        {"tau", "\xCF\x84"}, {"upsilon", "\xCF\x85"}, {"phi", "\xCF\x86"},
        {"varphi", "\xCF\x95"}, {"chi", "\xCF\x87"}, {"psi", "\xCF\x88"},
        {"omega", "\xCF\x89"},
        {"Gamma", "\xCE\x93"}, {"Delta", "\xCE\x94"}, {"Theta", "\xCE\x98"},
        {"Lambda", "\xCE\x9B"}, {"Pi", "\xCE\xA0"}, {"Sigma", "\xCE\xA3"},
        {"Phi", "\xCE\xA6"}, {"Psi", "\xCE\xA8"}, {"Omega", "\xCE\xA9"},
        {"infty", "\xE2\x88\x9E"}, {"int", "\xE2\x88\xAB"},
        {"sum", "\xE2\x88\x91"}, {"prod", "\xE2\x88\x8F"},
        {"partial", "\xE2\x88\x82"}, {"nabla", "\xE2\x88\x87"},
        {"ge", "\xE2\x89\xA5"}, {"geq", "\xE2\x89\xA5"},
        {"le", "\xE2\x89\xA4"}, {"leq", "\xE2\x89\xA4"},
        {"ne", "\xE2\x89\xA0"}, {"neq", "\xE2\x89\xA0"},
        {"approx", "\xE2\x89\x88"}, {"simeq", "\xE2\x89\x83"},
        {"equiv", "\xE2\x89\xA1"}, {"pm", "\xC2\xB1"}, {"mp", "\xE2\x88\x93"},
        {"cdot", "\xC2\xB7"}, {"times", "\xC3\x97"}, {"div", "\xC3\xB7"},
        {"in", "\xE2\x88\x88"}, {"notin", "\xE2\x88\x89"},
        {"subset", "\xE2\x8A\x82"}, {"subseteq", "\xE2\x8A\x86"},
        {"cup", "\xE2\x88\xAA"}, {"cap", "\xE2\x88\xA9"},
        {"forall", "\xE2\x88\x80"}, {"exists", "\xE2\x88\x83"},
        {"to", "\xE2\x86\x92"}, {"rightarrow", "\xE2\x86\x92"},
        {"leftarrow", "\xE2\x86\x90"}, {"Rightarrow", "\xE2\x87\x92"},
        {"Leftrightarrow", "\xE2\x87\x94"}, {"ldots", "\xE2\x80\xA6"},
        {"cdots", "\xE2\x8B\xAF"}
    };
    return kMap;
}

const std::unordered_map<std::string, std::string>& latex_to_typst_symbols() {
    static const std::unordered_map<std::string, std::string> kMap = {
        {"infty", "infinity"}, {"int", "integral"}, {"sum", "sum"},
        {"prod", "product"}, {"partial", "diff"}, {"nabla", "nabla"},
        {"ge", ">="}, {"geq", ">="}, {"le", "<="}, {"leq", "<="},
        {"ne", "!="}, {"neq", "!="}, {"approx", "approx"}, {"simeq", "tilde.eq"},
        {"pm", "plus.minus"}, {"mp", "minus.plus"}, {"cdot", "dot.c"},
        {"times", "times"}, {"in", "in"}, {"notin", "in.not"},
        {"to", "->"}, {"rightarrow", "->"}, {"leftarrow", "<-"},
        {"Rightarrow", "=>"}, {"alpha", "alpha"}, {"beta", "beta"},
        {"gamma", "gamma"}, {"delta", "delta"}, {"epsilon", "epsilon"},
        {"lambda", "lambda"}, {"mu", "mu"}, {"pi", "pi"}, {"sigma", "sigma"},
        {"theta", "theta"}, {"omega", "omega"}, {"Gamma", "Gamma"},
        {"Delta", "Delta"}, {"Sigma", "Sigma"}, {"Omega", "Omega"},
        {"ldots", "dots.h"}, {"cdots", "dots.c"}
    };
    return kMap;
}

std::string extract_braced_group(std::string_view s, size_t& pos) {
    while (pos < s.size() && std::isspace(static_cast<unsigned char>(s[pos]))) ++pos;
    if (pos >= s.size()) return {};
    if (s[pos] != '{') {
        if (s[pos] == '\\') {
            size_t start = pos++;
            while (pos < s.size() && std::isalpha(static_cast<unsigned char>(s[pos]))) ++pos;
            return std::string(s.substr(start, pos - start));
        }
        return std::string(1, s[pos++]);
    }
    ++pos; // skip '{'
    int depth = 1;
    size_t start = pos;
    while (pos < s.size() && depth > 0) {
        if (s[pos] == '\\' && pos + 1 < s.size()) {
            pos += 2;
            continue;
        }
        if (s[pos] == '{') ++depth;
        else if (s[pos] == '}') --depth;
        if (depth > 0) ++pos;
    }
    std::string inner(s.substr(start, pos - start));
    if (pos < s.size() && s[pos] == '}') ++pos;
    return inner;
}

std::string latex_math_to_typst(std::string_view expr) {
    std::string out;
    size_t pos = 0;
    while (pos < expr.size()) {
        char c = expr[pos];
        if (c == '\\') {
            ++pos;
            size_t start = pos;
            while (pos < expr.size() && std::isalpha(static_cast<unsigned char>(expr[pos]))) ++pos;
            std::string cmd(expr.substr(start, pos - start));
            if (cmd == "frac") {
                std::string num = extract_braced_group(expr, pos);
                std::string den = extract_braced_group(expr, pos);
                out += "(" + latex_math_to_typst(num) + ")/(" + latex_math_to_typst(den) + ")";
            } else if (cmd == "sqrt") {
                std::string body = extract_braced_group(expr, pos);
                out += "sqrt(" + latex_math_to_typst(body) + ")";
            } else if (cmd == "text" || cmd == "mathrm" || cmd == "operatorname") {
                std::string txt = extract_braced_group(expr, pos);
                out += "\"" + escape_typst_string(txt) + "\"";
            } else if (cmd == "left" || cmd == "right") {
                // Skip sizing commands; delimiter follows immediately
            } else if (cmd.empty() && pos < expr.size()) {
                out.push_back(expr[pos++]);
            } else {
                const auto& m = latex_to_typst_symbols();
                auto it = m.find(cmd);
                if (it != m.end()) {
                    if (!out.empty() && std::isalnum(static_cast<unsigned char>(out.back()))) {
                        out.push_back(' ');
                    }
                    out += it->second;
                    if (pos < expr.size() && std::isalnum(static_cast<unsigned char>(expr[pos]))) {
                        out.push_back(' ');
                    }
                } else {
                    out += cmd;
                }
            }
        } else if (c == '{') {
            std::string grp = extract_braced_group(expr, pos);
            out += "(" + latex_math_to_typst(grp) + ")";
        } else {
            out.push_back(c);
            ++pos;
        }
    }
    return out;
}

std::string emit_omml_run(std::string_view text) {
    if (text.empty()) return {};
    return "<m:r><m:t xml:space=\"preserve\">" + escape_xml(text) + "</m:t></m:r>";
}

std::string latex_math_to_omml_inner(std::string_view expr);

std::string parse_omml_atom(std::string_view expr, size_t& pos) {
    while (pos < expr.size() && std::isspace(static_cast<unsigned char>(expr[pos]))) ++pos;
    if (pos >= expr.size()) return {};

    char c = expr[pos];
    if (c == '{') {
        std::string grp = extract_braced_group(expr, pos);
        return latex_math_to_omml_inner(grp);
    }
    if (c == '\\') {
        ++pos;
        if (pos < expr.size() && !std::isalpha(static_cast<unsigned char>(expr[pos]))) {
            std::string sym(1, expr[pos++]);
            return emit_omml_run(sym);
        }
        size_t start = pos;
        while (pos < expr.size() && std::isalpha(static_cast<unsigned char>(expr[pos]))) ++pos;
        std::string cmd(expr.substr(start, pos - start));

        if (cmd == "frac") {
            std::string num = extract_braced_group(expr, pos);
            std::string den = extract_braced_group(expr, pos);
            return "<m:f><m:num>" + latex_math_to_omml_inner(num) +
                   "</m:num><m:den>" + latex_math_to_omml_inner(den) + "</m:den></m:f>";
        }
        if (cmd == "sqrt") {
            std::string degree;
            while (pos < expr.size() && std::isspace(static_cast<unsigned char>(expr[pos]))) ++pos;
            if (pos < expr.size() && expr[pos] == '[') {
                ++pos;
                size_t dstart = pos;
                while (pos < expr.size() && expr[pos] != ']') ++pos;
                degree = std::string(expr.substr(dstart, pos - dstart));
                if (pos < expr.size() && expr[pos] == ']') ++pos;
            }
            std::string body = extract_braced_group(expr, pos);
            if (degree.empty()) {
                return "<m:rad><m:radPr><m:degHide m:val=\"1\"/></m:radPr><m:deg/><m:e>" +
                       latex_math_to_omml_inner(body) + "</m:e></m:rad>";
            }
            return "<m:rad><m:deg>" + latex_math_to_omml_inner(degree) + "</m:deg><m:e>" +
                   latex_math_to_omml_inner(body) + "</m:e></m:rad>";
        }
        if (cmd == "text" || cmd == "mathrm" || cmd == "operatorname") {
            std::string txt = extract_braced_group(expr, pos);
            return "<m:r><m:rPr><m:nor/></m:rPr><m:t xml:space=\"preserve\">" +
                   escape_xml(txt) + "</m:t></m:r>";
        }
        if (cmd == "left" || cmd == "right") {
            return {};
        }

        const auto& sym_map = latex_to_unicode_symbols();
        auto it = sym_map.find(cmd);
        if (it != sym_map.end()) {
            return emit_omml_run(it->second);
        }
        return emit_omml_run(cmd);
    }

    // Consume contiguous alphanumeric/operator run until special token
    if (std::isalnum(static_cast<unsigned char>(c))) {
        size_t start = pos++;
        // Keep single identifier/number short so scripts attach to immediate atom
        if (std::isdigit(static_cast<unsigned char>(c))) {
            while (pos < expr.size() && (std::isdigit(static_cast<unsigned char>(expr[pos])) || expr[pos] == '.')) {
                ++pos;
            }
        }
        return emit_omml_run(expr.substr(start, pos - start));
    }

    ++pos;
    return emit_omml_run(std::string_view(&c, 1));
}

std::string latex_math_to_omml_inner(std::string_view expr) {
    std::string out;
    size_t pos = 0;
    while (pos < expr.size()) {
        while (pos < expr.size() && std::isspace(static_cast<unsigned char>(expr[pos]))) ++pos;
        if (pos >= expr.size()) break;

        std::string atom = parse_omml_atom(expr, pos);
        if (atom.empty()) continue;

        std::string sub_xml;
        std::string sup_xml;
        while (pos < expr.size()) {
            size_t look = pos;
            while (look < expr.size() && std::isspace(static_cast<unsigned char>(expr[look]))) ++look;
            if (look < expr.size() && expr[look] == '_' && sub_xml.empty()) {
                pos = look + 1;
                std::string arg = extract_braced_group(expr, pos);
                sub_xml = latex_math_to_omml_inner(arg);
            } else if (look < expr.size() && expr[look] == '^' && sup_xml.empty()) {
                pos = look + 1;
                std::string arg = extract_braced_group(expr, pos);
                sup_xml = latex_math_to_omml_inner(arg);
            } else {
                break;
            }
        }

        if (!sub_xml.empty() && !sup_xml.empty()) {
            out += "<m:sSubSup><m:e>" + atom + "</m:e><m:sub>" + sub_xml +
                   "</m:sub><m:sup>" + sup_xml + "</m:sup></m:sSubSup>";
        } else if (!sub_xml.empty()) {
            out += "<m:sSub><m:e>" + atom + "</m:e><m:sub>" + sub_xml + "</m:sub></m:sSub>";
        } else if (!sup_xml.empty()) {
            out += "<m:sSup><m:e>" + atom + "</m:e><m:sup>" + sup_xml + "</m:sup></m:sSup>";
        } else {
            out += atom;
        }
    }
    return out;
}

// ---------------------------------------------------------------------------
// Table Column Count Helper
// ---------------------------------------------------------------------------

int compute_table_columns(const Block& b) {
    int max_cols = 0;
    for (const auto& row : b.rows) {
        int cols = 0;
        for (const auto& c : row.cells) {
            cols += std::max(1, c.colspan);
        }
        max_cols = std::max(max_cols, cols);
    }
    return std::max(1, max_cols);
}

// ---------------------------------------------------------------------------
// LaTeX Inline Emitter
// ---------------------------------------------------------------------------

std::string emit_latex_runs(const std::vector<InlineRun>& runs) {
    std::ostringstream os;
    for (const auto& r : runs) {
        switch (r.kind) {
            case InlineRunKind::Text:
                os << escape_latex(r.text);
                break;
            case InlineRunKind::Bold:
                os << "\\textbf{" << escape_latex(r.text) << "}";
                break;
            case InlineRunKind::Italic:
                os << "\\textit{" << escape_latex(r.text) << "}";
                break;
            case InlineRunKind::Code:
                os << "\\texttt{" << escape_latex(r.text) << "}";
                break;
            case InlineRunKind::MathInline:
                os << "$" << r.latex << "$";
                break;
            case InlineRunKind::Citation: {
                os << "\\parencite";
                if (!r.prefix.empty() || !r.locator.empty()) {
                    if (!r.prefix.empty()) {
                        os << "[" << escape_latex(r.prefix) << "]";
                    } else {
                        os << "[]";
                    }
                    os << "[" << escape_latex(r.locator) << "]";
                }
                os << "{";
                for (size_t i = 0; i < r.citation_keys.size(); ++i) {
                    if (i > 0) os << ",";
                    os << sanitize_identifier(r.citation_keys[i]);
                }
                os << "}";
                break;
            }
            case InlineRunKind::CrossRef:
                if (!r.prefix.empty()) {
                    os << escape_latex(r.prefix) << "~";
                }
                os << "\\ref{" << sanitize_identifier(r.target) << "}";
                break;
            case InlineRunKind::Footnote:
                os << "\\footnote{" << escape_latex(r.text) << "}";
                break;
            case InlineRunKind::Insertion:
                os << "\\textcolor{blue}{\\underline{" << escape_latex(r.text) << "}}"
                   << "% [MW-INS id=" << sanitize_identifier(r.revision_id)
                   << " author=" << escape_latex(r.author)
                   << " ts=" << sanitize_identifier(r.timestamp) << "]\n";
                break;
            case InlineRunKind::Deletion:
                os << "\\textcolor{red}{\\sout{" << escape_latex(r.text) << "}}"
                   << "% [MW-DEL id=" << sanitize_identifier(r.revision_id)
                   << " author=" << escape_latex(r.author)
                   << " ts=" << sanitize_identifier(r.timestamp) << "]\n";
                break;
            case InlineRunKind::Comment:
                os << escape_latex(r.anchor_text)
                   << "\\marginpar{\\footnotesize\\textbf{" << escape_latex(r.author)
                   << " (" << escape_latex(r.timestamp) << "):} "
                   << escape_latex(r.comment_body) << "}";
                break;
        }
    }
    return os.str();
}

char latex_align_char(CellAlign a) {
    switch (a) {
        case CellAlign::Left:   return 'l';
        case CellAlign::Center: return 'c';
        case CellAlign::Right:  return 'r';
    }
    return 'l';
}

// ---------------------------------------------------------------------------
// Typst Inline Emitter
// ---------------------------------------------------------------------------

std::string emit_typst_runs(const std::vector<InlineRun>& runs) {
    std::ostringstream os;
    for (const auto& r : runs) {
        switch (r.kind) {
            case InlineRunKind::Text:
                os << escape_typst_markup(r.text);
                break;
            case InlineRunKind::Bold:
                os << "*" << escape_typst_markup(r.text) << "*";
                break;
            case InlineRunKind::Italic:
                os << "_" << escape_typst_markup(r.text) << "_";
                break;
            case InlineRunKind::Code:
                os << "`" << r.text << "`";
                break;
            case InlineRunKind::MathInline:
                os << "$" << latex_math_to_typst(r.latex) << "$";
                break;
            case InlineRunKind::Citation:
                for (size_t i = 0; i < r.citation_keys.size(); ++i) {
                    if (i > 0) os << " ";
                    std::string k = sanitize_identifier(r.citation_keys[i]);
                    if (!r.locator.empty()) {
                        os << "#cite(<" << k << ">, supplement: ["
                           << escape_typst_markup(r.locator) << "])";
                    } else {
                        os << "@" << k;
                    }
                }
                break;
            case InlineRunKind::CrossRef:
                if (!r.prefix.empty()) {
                    os << escape_typst_markup(r.prefix) << "~";
                }
                os << "@" << sanitize_identifier(r.target);
                break;
            case InlineRunKind::Footnote:
                os << "#footnote[" << escape_typst_markup(r.text) << "]";
                break;
            case InlineRunKind::Insertion:
                os << "#underline(stroke: blue)[#text(fill: blue)["
                   << escape_typst_markup(r.text) << "]]"
                   << " /* MW-INS id=" << sanitize_identifier(r.revision_id)
                   << " author=" << escape_typst_string(r.author)
                   << " ts=" << escape_typst_string(r.timestamp) << " */";
                break;
            case InlineRunKind::Deletion:
                os << "#strike(stroke: red)[#text(fill: red)["
                   << escape_typst_markup(r.text) << "]]"
                   << " /* MW-DEL id=" << sanitize_identifier(r.revision_id)
                   << " author=" << escape_typst_string(r.author)
                   << " ts=" << escape_typst_string(r.timestamp) << " */";
                break;
            case InlineRunKind::Comment:
                os << escape_typst_markup(r.anchor_text)
                   << "#footnote[Comment by " << escape_typst_markup(r.author)
                   << " (" << escape_typst_markup(r.timestamp) << "): "
                   << escape_typst_markup(r.comment_body) << "]";
                break;
        }
    }
    return os.str();
}

std::string typst_align_str(CellAlign a) {
    switch (a) {
        case CellAlign::Left:   return "left";
        case CellAlign::Center: return "center";
        case CellAlign::Right:  return "right";
    }
    return "left";
}

// ---------------------------------------------------------------------------
// OOXML Inline Emitter
// ---------------------------------------------------------------------------

struct OoxmlState {
    int next_bookmark_id{1};
    int next_revision_id{1};
    int next_comment_id{1};
    int next_footnote_id{1};
    int next_drawing_id{1};
};

std::string ooxml_align_str(CellAlign a) {
    switch (a) {
        case CellAlign::Left:   return "left";
        case CellAlign::Center: return "center";
        case CellAlign::Right:  return "right";
    }
    return "left";
}

std::string emit_ooxml_runs(const std::vector<InlineRun>& runs, OoxmlState& st) {
    std::ostringstream os;
    for (const auto& r : runs) {
        switch (r.kind) {
            case InlineRunKind::Text:
                os << "<w:r><w:t xml:space=\"preserve\">" << escape_xml(r.text) << "</w:t></w:r>";
                break;
            case InlineRunKind::Bold:
                os << "<w:r><w:rPr><w:b/></w:rPr><w:t xml:space=\"preserve\">"
                   << escape_xml(r.text) << "</w:t></w:r>";
                break;
            case InlineRunKind::Italic:
                os << "<w:r><w:rPr><w:i/></w:rPr><w:t xml:space=\"preserve\">"
                   << escape_xml(r.text) << "</w:t></w:r>";
                break;
            case InlineRunKind::Code:
                os << "<w:r><w:rPr><w:rFonts w:ascii=\"Consolas\" w:hAnsi=\"Consolas\"/></w:rPr>"
                   << "<w:t xml:space=\"preserve\">" << escape_xml(r.text) << "</w:t></w:r>";
                break;
            case InlineRunKind::MathInline:
                os << "<m:oMath>" << latex_math_to_omml_inner(r.latex) << "</m:oMath>";
                break;
            case InlineRunKind::Citation: {
                std::ostringstream label;
                label << "(";
                if (!r.prefix.empty()) label << r.prefix << " ";
                for (size_t i = 0; i < r.citation_keys.size(); ++i) {
                    if (i > 0) label << "; ";
                    label << r.citation_keys[i];
                }
                if (!r.locator.empty()) label << ", " << r.locator;
                label << ")";
                os << "<w:r><w:t xml:space=\"preserve\">" << escape_xml(label.str()) << "</w:t></w:r>";
                break;
            }
            case InlineRunKind::CrossRef: {
                std::string target = sanitize_identifier(r.target);
                std::string display = r.prefix.empty() ? target : (r.prefix + " " + target);
                os << "<w:fldSimple w:instr=\" REF " << escape_xml(target) << " \\h \">"
                   << "<w:r><w:t xml:space=\"preserve\">" << escape_xml(display)
                   << "</w:t></w:r></w:fldSimple>";
                break;
            }
            case InlineRunKind::Footnote: {
                int fid = st.next_footnote_id++;
                os << "<w:r><w:rPr><w:rStyle w:val=\"FootnoteReference\"/></w:rPr>"
                   << "<w:footnoteReference w:id=\"" << fid << "\"/></w:r>"
                   << "<!-- MW-FOOTNOTE id=" << fid << " text=" << escape_xml_comment(r.text) << " -->";
                break;
            }
            case InlineRunKind::Insertion: {
                int rid = st.next_revision_id++;
                os << "<w:ins w:id=\"" << rid << "\" w:author=\"" << escape_xml(r.author)
                   << "\" w:date=\"" << escape_xml(r.timestamp) << "\">"
                   << "<w:r><w:t xml:space=\"preserve\">" << escape_xml(r.text) << "</w:t></w:r>"
                   << "</w:ins>";
                break;
            }
            case InlineRunKind::Deletion: {
                int rid = st.next_revision_id++;
                os << "<w:del w:id=\"" << rid << "\" w:author=\"" << escape_xml(r.author)
                   << "\" w:date=\"" << escape_xml(r.timestamp) << "\">"
                   << "<w:r><w:delText xml:space=\"preserve\">" << escape_xml(r.text)
                   << "</w:delText></w:r></w:del>";
                break;
            }
            case InlineRunKind::Comment: {
                int cid = st.next_comment_id++;
                os << "<w:commentRangeStart w:id=\"" << cid << "\"/>"
                   << "<w:r><w:t xml:space=\"preserve\">" << escape_xml(r.anchor_text) << "</w:t></w:r>"
                   << "<w:commentRangeEnd w:id=\"" << cid << "\"/>"
                   << "<w:r><w:commentReference w:id=\"" << cid << "\"/></w:r>"
                   << "<!-- MW-COMMENT id=" << cid
                   << " author=" << escape_xml_comment(r.author)
                   << " date=" << escape_xml_comment(r.timestamp)
                   << " body=" << escape_xml_comment(r.comment_body) << " -->";
                break;
            }
        }
    }
    return os.str();
}

} // namespace

// ---------------------------------------------------------------------------
// 1. LaTeX Emitter
// ---------------------------------------------------------------------------

std::string emit_latex(const Document& doc, const EmitOptions& options) {
    validate_document(doc);
    std::ostringstream os;

    if (options.standalone) {
        os << "% Generated deterministically by Multi-Writer NextGen C++20 Core (MIT)\n"
           << "\\documentclass[11pt,a4paper]{article}\n"
           << "\\usepackage[utf8]{inputenc}\n"
           << "\\usepackage[T1]{fontenc}\n"
           << "\\usepackage{amsmath,amssymb}\n"
           << "\\usepackage{booktabs,multirow}\n"
           << "\\usepackage{graphicx}\n"
           << "\\usepackage{xcolor}\n"
           << "\\usepackage[normalem]{ulem}\n"
           << "\\usepackage[most]{tcolorbox}\n"
           << "\\usepackage{hyperref}\n"
           << "\\usepackage[style=authoryear]{biblatex}\n";
        if (!doc.bibliography_file.empty()) {
            os << "\\addbibresource{" << escape_latex(doc.bibliography_file) << "}\n";
        }
        os << "\n\\title{" << escape_latex(doc.title) << "}\n";
        if (!doc.authors.empty()) {
            os << "\\author{";
            for (size_t i = 0; i < doc.authors.size(); ++i) {
                if (i > 0) os << " \\and ";
                os << escape_latex(doc.authors[i]);
            }
            os << "}\n";
        }
        os << "\\begin{document}\n\\maketitle\n\n";
    }

    for (const auto& b : doc.blocks) {
        switch (b.kind) {
            case BlockKind::Heading: {
                static const char* kCommands[] = {
                    "\\section", "\\subsection", "\\subsubsection",
                    "\\paragraph", "\\subparagraph", "\\subparagraph"
                };
                int idx = std::clamp(b.level, 1, 6) - 1;
                os << kCommands[idx] << "{" << emit_latex_runs(b.runs) << "}";
                if (!b.label.empty()) {
                    os << "\\label{" << sanitize_identifier(b.label) << "}";
                }
                os << "\n\n";
                break;
            }
            case BlockKind::Paragraph:
                os << emit_latex_runs(b.runs) << "\n\n";
                break;
            case BlockKind::Table: {
                int cols = compute_table_columns(b);
                std::string colspec;
                if (!b.rows.empty()) {
                    for (const auto& cell : b.rows.front().cells) {
                        char ch = latex_align_char(cell.align);
                        for (int k = 0; k < std::max(1, cell.colspan); ++k) colspec.push_back(ch);
                    }
                }
                while (static_cast<int>(colspec.size()) < cols) colspec.push_back('l');

                os << "\\begin{table}[htbp]\n\\centering\n";
                if (!b.caption.empty()) {
                    os << "\\caption{" << escape_latex(b.caption) << "}\n";
                }
                if (!b.label.empty()) {
                    os << "\\label{" << sanitize_identifier(b.label) << "}\n";
                }
                os << "\\begin{tabular}{" << colspec << "}\n\\toprule\n";
                for (size_t r = 0; r < b.rows.size(); ++r) {
                    const auto& row = b.rows[r];
                    for (size_t c = 0; c < row.cells.size(); ++c) {
                        if (c > 0) os << " & ";
                        const auto& cell = row.cells[c];
                        std::string content = emit_latex_runs(cell.runs);
                        if (cell.rowspan > 1) {
                            content = "\\multirow{" + std::to_string(cell.rowspan) + "}{*}{" + content + "}";
                        }
                        if (cell.colspan > 1) {
                            content = "\\multicolumn{" + std::to_string(cell.colspan) + "}{" +
                                      std::string(1, latex_align_char(cell.align)) + "}{" + content + "}";
                        }
                        os << content;
                    }
                    os << " \\\\\n";
                    if (b.header_rows > 0 && static_cast<int>(r) + 1 == b.header_rows) {
                        os << "\\midrule\n";
                    }
                }
                os << "\\bottomrule\n\\end{tabular}\n\\end{table}\n\n";
                break;
            }
            case BlockKind::Figure: {
                os << "\\begin{figure}[htbp]\n\\centering\n";
                if (!b.alt.empty()) {
                    os << "% alt: " << escape_latex(b.alt) << "\n";
                }
                os << "\\includegraphics[width=" << std::fixed << std::setprecision(2)
                   << b.width_fraction << "\\linewidth]{" << b.src << "}\n";
                if (!b.caption.empty()) {
                    os << "\\caption{" << escape_latex(b.caption) << "}\n";
                }
                if (!b.label.empty()) {
                    os << "\\label{" << sanitize_identifier(b.label) << "}\n";
                }
                os << "\\end{figure}\n\n";
                break;
            }
            case BlockKind::MathDisplay: {
                os << "\\begin{equation}\n";
                if (!b.label.empty()) {
                    os << "\\label{" << sanitize_identifier(b.label) << "}\n";
                }
                os << b.latex;
                if (!b.equation_number.empty() && b.equation_number != "auto") {
                    os << " \\tag{" << escape_latex(b.equation_number) << "}";
                }
                os << "\n\\end{equation}\n\n";
                break;
            }
            case BlockKind::Callout: {
                std::string title = b.callout_title.empty() ? "Note" : b.callout_title;
                os << "\\begin{tcolorbox}[title={" << escape_latex(title) << "}]\n"
                   << emit_latex_runs(b.runs)
                   << "\n\\end{tcolorbox}\n\n";
                break;
            }
            case BlockKind::CodeBlock: {
                if (!b.caption.empty()) {
                    os << "% Code listing: " << escape_latex(b.caption)
                       << " (" << sanitize_identifier(b.code_language) << ")\n";
                }
                // Avoid verbatim termination injection if payload contains \end{verbatim}
                if (b.code.find("\\end{verbatim}") == std::string::npos) {
                    os << "\\begin{verbatim}\n" << b.code;
                    if (!b.code.empty() && b.code.back() != '\n') os << "\n";
                    os << "\\end{verbatim}\n\n";
                } else {
                    os << "{\\ttfamily\\small\n" << escape_latex(b.code) << "\n}\n\n";
                }
                break;
            }
            case BlockKind::SceneMeta: {
                const auto& sm = b.scene_meta;
                os << "% [MW-SCENE title=\"" << escape_latex(sm.scene_title)
                   << "\" pov=\"" << escape_latex(sm.pov_character)
                   << "\" plotline=\"" << escape_latex(sm.plotline)
                   << "\" goal=\"" << escape_latex(sm.goal)
                   << "\" conflict=\"" << escape_latex(sm.conflict)
                   << "\" outcome=\"" << escape_latex(sm.outcome)
                   << "\" tension=" << sm.tension
                   << " relevance=" << sm.relevance
                   << " duration_min=" << sm.duration_minutes
                   << " unused=" << (sm.unused ? "true" : "false") << "]\n";
                if (options.include_scene_meta) {
                    os << "\\begin{tcolorbox}[title={Scene Metadata: "
                       << escape_latex(sm.scene_title) << "}]\n"
                       << "\\textbf{POV:} " << escape_latex(sm.pov_character)
                       << " \\quad \\textbf{Plotline:} " << escape_latex(sm.plotline) << " \\\\\n"
                       << "\\textbf{Goal:} " << escape_latex(sm.goal) << " \\\\\n"
                       << "\\textbf{Conflict:} " << escape_latex(sm.conflict) << " \\\\\n"
                       << "\\textbf{Outcome:} " << escape_latex(sm.outcome) << "\n"
                       << "\\end{tcolorbox}\n";
                }
                os << "\n";
                break;
            }
        }
    }

    if (options.standalone) {
        if (!doc.bibliography_file.empty()) {
            os << "\\printbibliography\n";
        }
        os << "\\end{document}\n";
    }
    return os.str();
}

// ---------------------------------------------------------------------------
// 2. Typst Emitter (In-Process Fast Typesetting across iOS/Android/Desktop/Web)
// ---------------------------------------------------------------------------

std::string emit_typst(const Document& doc, const EmitOptions& options) {
    validate_document(doc);
    std::ostringstream os;

    if (options.standalone) {
        os << "// Generated deterministically by Multi-Writer NextGen C++20 Core (MIT)\n"
           << "#set document(title: \"" << escape_typst_string(doc.title) << "\"";
        if (!doc.authors.empty()) {
            os << ", author: (";
            for (size_t i = 0; i < doc.authors.size(); ++i) {
                if (i > 0) os << ", ";
                os << "\"" << escape_typst_string(doc.authors[i]) << "\"";
            }
            os << ")";
        }
        os << ")\n"
           << "#set page(paper: \"a4\", margin: 2.5cm, numbering: \"1\")\n"
           << "#set text(lang: \"" << escape_typst_string(doc.language.substr(0, 2)) << "\", size: 11pt)\n"
           << "#set heading(numbering: \"1.1\")\n"
           << "#set math.equation(numbering: \"(1)\")\n\n"
           << "#align(center)[#text(size: 18pt, weight: \"bold\")["
           << escape_typst_markup(doc.title) << "]]\n\n";
    }

    for (const auto& b : doc.blocks) {
        switch (b.kind) {
            case BlockKind::Heading: {
                int lvl = std::clamp(b.level, 1, 6);
                os << std::string(static_cast<size_t>(lvl), '=') << " "
                   << emit_typst_runs(b.runs);
                if (!b.label.empty()) {
                    os << " <" << sanitize_identifier(b.label) << ">";
                }
                os << "\n\n";
                break;
            }
            case BlockKind::Paragraph:
                os << emit_typst_runs(b.runs) << "\n\n";
                break;
            case BlockKind::Table: {
                int cols = compute_table_columns(b);
                os << "#figure(\n  table(\n    columns: " << cols << ",\n    stroke: 0.5pt,\n";
                if (b.header_rows > 0 && !b.rows.empty()) {
                    os << "    table.header(\n";
                    int h_end = std::min(b.header_rows, static_cast<int>(b.rows.size()));
                    for (int r = 0; r < h_end; ++r) {
                        for (const auto& cell : b.rows[static_cast<size_t>(r)].cells) {
                            os << "      table.cell(colspan: " << cell.colspan
                               << ", rowspan: " << cell.rowspan
                               << ", align: " << typst_align_str(cell.align) << ")[*"
                               << emit_typst_runs(cell.runs) << "*],\n";
                        }
                    }
                    os << "    ),\n";
                }
                size_t start_row = static_cast<size_t>(std::max(0, b.header_rows));
                for (size_t r = start_row; r < b.rows.size(); ++r) {
                    for (const auto& cell : b.rows[r].cells) {
                        os << "    table.cell(colspan: " << cell.colspan
                           << ", rowspan: " << cell.rowspan
                           << ", align: " << typst_align_str(cell.align) << ")["
                           << emit_typst_runs(cell.runs) << "],\n";
                    }
                }
                os << "  ),\n  caption: [" << escape_typst_markup(b.caption) << "],\n)";
                if (!b.label.empty()) {
                    os << " <" << sanitize_identifier(b.label) << ">";
                }
                os << "\n\n";
                break;
            }
            case BlockKind::Figure: {
                int pct = static_cast<int>(b.width_fraction * 100.0 + 0.5);
                os << "#figure(\n  image(\"" << escape_typst_string(b.src)
                   << "\", width: " << pct << "%, alt: \"" << escape_typst_string(b.alt) << "\"),\n"
                   << "  caption: [" << escape_typst_markup(b.caption) << "],\n)";
                if (!b.label.empty()) {
                    os << " <" << sanitize_identifier(b.label) << ">";
                }
                os << "\n\n";
                break;
            }
            case BlockKind::MathDisplay: {
                os << "$ " << latex_math_to_typst(b.latex) << " $";
                if (!b.label.empty()) {
                    os << " <" << sanitize_identifier(b.label) << ">";
                }
                if (!b.equation_number.empty() && b.equation_number != "auto") {
                    os << " // eq:" << escape_typst_string(b.equation_number);
                }
                os << "\n\n";
                break;
            }
            case BlockKind::Callout: {
                std::string title = b.callout_title.empty() ? "Note" : b.callout_title;
                os << "#block(fill: luma(245), stroke: (left: 3pt + rgb(\"#2563eb\")), "
                   << "inset: 10pt, radius: 4pt, width: 100%)[\n"
                   << "  *" << escape_typst_markup(title) << "* \\\n  "
                   << emit_typst_runs(b.runs) << "\n]\n\n";
                break;
            }
            case BlockKind::CodeBlock: {
                std::string fence = "```";
                while (b.code.find(fence) != std::string::npos) fence.push_back('`');
                os << fence << sanitize_identifier(b.code_language) << "\n" << b.code;
                if (!b.code.empty() && b.code.back() != '\n') os << "\n";
                os << fence << "\n\n";
                break;
            }
            case BlockKind::SceneMeta: {
                const auto& sm = b.scene_meta;
                os << "// [MW-SCENE title=\"" << escape_typst_string(sm.scene_title)
                   << "\" pov=\"" << escape_typst_string(sm.pov_character)
                   << "\" plotline=\"" << escape_typst_string(sm.plotline)
                   << "\" tension=" << sm.tension
                   << " relevance=" << sm.relevance << "]\n";
                if (options.include_scene_meta) {
                    os << "#block(fill: luma(250), stroke: 0.5pt + luma(180), inset: 8pt)[\n"
                       << "  *Scene:* " << escape_typst_markup(sm.scene_title)
                       << " | *POV:* " << escape_typst_markup(sm.pov_character) << " \\\n"
                       << "  *Goal:* " << escape_typst_markup(sm.goal) << " \\\n"
                       << "  *Conflict:* " << escape_typst_markup(sm.conflict) << " \\\n"
                       << "  *Outcome:* " << escape_typst_markup(sm.outcome) << "\n]\n";
                }
                os << "\n";
                break;
            }
        }
    }

    if (options.standalone && !doc.bibliography_file.empty()) {
        os << "#bibliography(\"" << escape_typst_string(doc.bibliography_file) << "\")\n";
    }
    return os.str();
}

// ---------------------------------------------------------------------------
// 3. ISO/IEC 29500 OpenXML WordprocessingML Emitter (word/document.xml)
// ---------------------------------------------------------------------------

std::string emit_ooxml_document_xml(const Document& doc, const EmitOptions& options) {
    validate_document(doc);
    OoxmlState st;
    std::ostringstream os;

    os << "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n"
       << "<w:document"
       << " xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\""
       << " xmlns:m=\"http://schemas.openxmlformats.org/officeDocument/2006/math\""
       << " xmlns:r=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships\""
       << " xmlns:wp=\"http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing\">\n"
       << "  <w:body>\n";

    if (!doc.title.empty()) {
        os << "    <w:p>"
           << "<w:pPr><w:pStyle w:val=\"Title\"/><w:keepNext/><w:widowControl/></w:pPr>"
           << "<w:r><w:t xml:space=\"preserve\">" << escape_xml(doc.title) << "</w:t></w:r>"
           << "</w:p>\n";
    }

    for (const auto& b : doc.blocks) {
        switch (b.kind) {
            case BlockKind::Heading: {
                int lvl = std::clamp(b.level, 1, 6);
                int outline_lvl = lvl - 1;
                os << "    <w:p>"
                   << "<w:pPr>"
                   << "<w:pStyle w:val=\"Heading" << lvl << "\"/>"
                   << "<w:keepNext/><w:keepLines/><w:widowControl/>"
                   << "<w:outlineLvl w:val=\"" << outline_lvl << "\"/>"
                   << "</w:pPr>";
                int bmid = 0;
                if (!b.label.empty()) {
                    bmid = st.next_bookmark_id++;
                    os << "<w:bookmarkStart w:id=\"" << bmid << "\" w:name=\""
                       << escape_xml(sanitize_identifier(b.label)) << "\"/>";
                }
                os << emit_ooxml_runs(b.runs, st);
                if (bmid > 0) {
                    os << "<w:bookmarkEnd w:id=\"" << bmid << "\"/>";
                }
                os << "</w:p>\n";
                break;
            }
            case BlockKind::Paragraph:
                os << "    <w:p><w:pPr><w:widowControl/></w:pPr>"
                   << emit_ooxml_runs(b.runs, st) << "</w:p>\n";
                break;
            case BlockKind::Table: {
                if (!b.caption.empty()) {
                    int bmid = b.label.empty() ? 0 : st.next_bookmark_id++;
                    os << "    <w:p><w:pPr><w:pStyle w:val=\"Caption\"/><w:keepNext/><w:widowControl/></w:pPr>";
                    if (bmid > 0) {
                        os << "<w:bookmarkStart w:id=\"" << bmid << "\" w:name=\""
                           << escape_xml(sanitize_identifier(b.label)) << "\"/>";
                    }
                    os << "<w:r><w:t xml:space=\"preserve\">" << escape_xml(b.caption) << "</w:t></w:r>";
                    if (bmid > 0) {
                        os << "<w:bookmarkEnd w:id=\"" << bmid << "\"/>";
                    }
                    os << "</w:p>\n";
                }

                int total_cols = compute_table_columns(b);
                int col_width_dxa = 9360 / std::max(1, total_cols);

                os << "    <w:tbl>\n"
                   << "      <w:tblPr>"
                   << "<w:tblStyle w:val=\"TableGrid\"/>"
                   << "<w:tblW w:w=\"9360\" w:type=\"dxa\"/>"
                   << "<w:tblLayout w:type=\"fixed\"/>"
                   << "</w:tblPr>\n"
                   << "      <w:tblGrid>";
                for (int c = 0; c < total_cols; ++c) {
                    os << "<w:gridCol w:w=\"" << col_width_dxa << "\"/>";
                }
                os << "</w:tblGrid>\n";

                // Active vertical-span tracker per logical column: {remaining_rows, colspan_of_span}
                struct ActiveVSpan {
                    int remaining{0};
                    int span_cols{1};
                };
                std::vector<ActiveVSpan> vspans(static_cast<size_t>(total_cols));

                for (size_t r = 0; r < b.rows.size(); ++r) {
                    bool is_hdr = (static_cast<int>(r) < b.header_rows);
                    os << "      <w:tr><w:trPr><w:cantSplit/>";
                    if (is_hdr) os << "<w:tblHeader/>";
                    os << "</w:trPr>";

                    size_t cell_idx = 0;
                    int col = 0;
                    while (col < total_cols) {
                        if (vspans[static_cast<size_t>(col)].remaining > 0) {
                            int sc = vspans[static_cast<size_t>(col)].span_cols;
                            os << "<w:tc><w:tcPr>";
                            if (sc > 1) os << "<w:gridSpan w:val=\"" << sc << "\"/>";
                            os << "<w:vMerge/></w:tcPr><w:p/></w:tc>";
                            for (int k = 0; k < sc && (col + k) < total_cols; ++k) {
                                --vspans[static_cast<size_t>(col + k)].remaining;
                            }
                            col += sc;
                            continue;
                        }

                        if (cell_idx < b.rows[r].cells.size()) {
                            const auto& cell = b.rows[r].cells[cell_idx++];
                            int cs = std::max(1, cell.colspan);
                            int rs = std::max(1, cell.rowspan);
                            os << "<w:tc><w:tcPr>";
                            if (cs > 1) os << "<w:gridSpan w:val=\"" << cs << "\"/>";
                            if (rs > 1) {
                                os << "<w:vMerge w:val=\"restart\"/>";
                                for (int k = 0; k < cs && (col + k) < total_cols; ++k) {
                                    vspans[static_cast<size_t>(col + k)] = ActiveVSpan{rs - 1, cs};
                                }
                            }
                            os << "</w:tcPr>"
                               << "<w:p><w:pPr><w:jc w:val=\"" << ooxml_align_str(cell.align)
                               << "\"/><w:widowControl/></w:pPr>"
                               << emit_ooxml_runs(cell.runs, st)
                               << "</w:p></w:tc>";
                            col += cs;
                        } else {
                            os << "<w:tc><w:p/></w:tc>";
                            ++col;
                        }
                    }
                    os << "</w:tr>\n";
                }
                os << "    </w:tbl>\n";
                break;
            }
            case BlockKind::Figure: {
                int did = st.next_drawing_id++;
                int64_t cx = static_cast<int64_t>(b.width_fraction * 5943600.0); // EMU width (~6.5 in max)
                int64_t cy = static_cast<int64_t>(cx * 0.625);
                os << "    <w:p><w:pPr><w:keepNext/><w:jc w:val=\"center\"/><w:widowControl/></w:pPr>"
                   << "<w:r><w:drawing><wp:inline>"
                   << "<wp:extent cx=\"" << cx << "\" cy=\"" << cy << "\"/>"
                   << "<wp:docPr id=\"" << did << "\" name=\"" << escape_xml(b.src)
                   << "\" descr=\"" << escape_xml(b.alt) << "\"/>"
                   << "</wp:inline></w:drawing></w:r></w:p>\n";

                int bmid = b.label.empty() ? 0 : st.next_bookmark_id++;
                os << "    <w:p><w:pPr><w:pStyle w:val=\"Caption\"/><w:jc w:val=\"center\"/><w:widowControl/></w:pPr>";
                if (bmid > 0) {
                    os << "<w:bookmarkStart w:id=\"" << bmid << "\" w:name=\""
                       << escape_xml(sanitize_identifier(b.label)) << "\"/>";
                }
                os << "<w:r><w:t xml:space=\"preserve\">" << escape_xml(b.caption) << "</w:t></w:r>";
                if (bmid > 0) {
                    os << "<w:bookmarkEnd w:id=\"" << bmid << "\"/>";
                }
                os << "</w:p>\n";
                break;
            }
            case BlockKind::MathDisplay: {
                int bmid = b.label.empty() ? 0 : st.next_bookmark_id++;
                os << "    <w:p><w:pPr><w:jc w:val=\"center\"/><w:widowControl/></w:pPr>";
                if (bmid > 0) {
                    os << "<w:bookmarkStart w:id=\"" << bmid << "\" w:name=\""
                       << escape_xml(sanitize_identifier(b.label)) << "\"/>";
                }
                os << "<m:oMathPara><m:oMath>" << latex_math_to_omml_inner(b.latex)
                   << "</m:oMath></m:oMathPara>";
                if (!b.equation_number.empty() && b.equation_number != "auto") {
                    os << "<w:r><w:t xml:space=\"preserve\"> (" << escape_xml(b.equation_number)
                       << ")</w:t></w:r>";
                }
                if (bmid > 0) {
                    os << "<w:bookmarkEnd w:id=\"" << bmid << "\"/>";
                }
                os << "</w:p>\n";
                break;
            }
            case BlockKind::Callout: {
                std::string title = b.callout_title.empty() ? "Note" : b.callout_title;
                os << "    <w:p><w:pPr>"
                   << "<w:pBdr><w:left w:val=\"single\" w:sz=\"18\" w:space=\"8\" w:color=\"2563EB\"/></w:pBdr>"
                   << "<w:shd w:val=\"clear\" w:color=\"auto\" w:fill=\"F3F4F6\"/>"
                   << "<w:keepLines/><w:widowControl/>"
                   << "</w:pPr>"
                   << "<w:r><w:rPr><w:b/></w:rPr><w:t xml:space=\"preserve\">"
                   << escape_xml(title) << ": </w:t></w:r>"
                   << emit_ooxml_runs(b.runs, st) << "</w:p>\n";
                break;
            }
            case BlockKind::CodeBlock:
                os << "    <w:p><w:pPr><w:pStyle w:val=\"CodeBlock\"/><w:keepLines/><w:widowControl/></w:pPr>"
                   << "<w:r><w:rPr><w:rFonts w:ascii=\"Consolas\" w:hAnsi=\"Consolas\"/></w:rPr>"
                   << "<w:t xml:space=\"preserve\">" << escape_xml(b.code) << "</w:t></w:r></w:p>\n";
                break;
            case BlockKind::SceneMeta: {
                const auto& sm = b.scene_meta;
                os << "    <!-- MW-SCENE title=" << escape_xml_comment(sm.scene_title)
                   << " pov=" << escape_xml_comment(sm.pov_character)
                   << " plotline=" << escape_xml_comment(sm.plotline)
                   << " tension=" << sm.tension
                   << " relevance=" << sm.relevance << " -->\n";
                if (options.include_scene_meta) {
                    os << "    <w:p><w:pPr><w:pStyle w:val=\"IntenseQuote\"/><w:widowControl/></w:pPr>"
                       << "<w:r><w:rPr><w:b/></w:rPr><w:t xml:space=\"preserve\">Scene: "
                       << escape_xml(sm.scene_title) << " (POV: " << escape_xml(sm.pov_character)
                       << ") — </w:t></w:r>"
                       << "<w:r><w:t xml:space=\"preserve\">Goal: " << escape_xml(sm.goal)
                       << " | Conflict: " << escape_xml(sm.conflict)
                       << " | Outcome: " << escape_xml(sm.outcome) << "</w:t></w:r></w:p>\n";
                }
                break;
            }
        }
    }

    os << "    <w:sectPr>"
       << "<w:pgSz w:w=\"11906\" w:h=\"16838\"/>"
       << "<w:pgMar w:top=\"1440\" w:right=\"1440\" w:bottom=\"1440\" w:left=\"1440\"/>"
       << "</w:sectPr>\n"
       << "  </w:body>\n"
       << "</w:document>\n";
    return os.str();
}

} // namespace multiwriter
