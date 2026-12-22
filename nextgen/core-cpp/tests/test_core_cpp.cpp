#include "multiwriter/ir.hpp"
#include "multiwriter_core.h"

#include <cstring>
#include <iostream>
#include <string>
#include <utility>
#include <vector>

namespace {

int g_passed = 0;
int g_failed = 0;

void expect(bool cond, const std::string& label, const std::string& detail = "") {
    if (cond) {
        ++g_passed;
    } else {
        ++g_failed;
        std::cerr << "[FAIL] " << label;
        if (!detail.empty()) std::cerr << " -> " << detail;
        std::cerr << "\n";
    }
}

bool contains(const std::string& haystack, const std::string& needle) {
    return haystack.find(needle) != std::string::npos;
}

multiwriter::InlineRun make_text_run(multiwriter::InlineRunKind kind, std::string text) {
    multiwriter::InlineRun r;
    r.kind = kind;
    r.text = std::move(text);
    return r;
}

multiwriter::InlineRun make_math_run(std::string latex) {
    multiwriter::InlineRun r;
    r.kind = multiwriter::InlineRunKind::MathInline;
    r.latex = std::move(latex);
    return r;
}

multiwriter::InlineRun make_citation_run(
    std::vector<std::string> keys,
    std::string prefix,
    std::string locator
) {
    multiwriter::InlineRun r;
    r.kind = multiwriter::InlineRunKind::Citation;
    r.citation_keys = std::move(keys);
    r.prefix = std::move(prefix);
    r.locator = std::move(locator);
    return r;
}

multiwriter::InlineRun make_crossref_run(std::string prefix, std::string target) {
    multiwriter::InlineRun r;
    r.kind = multiwriter::InlineRunKind::CrossRef;
    r.prefix = std::move(prefix);
    r.target = std::move(target);
    return r;
}

multiwriter::InlineRun make_tracked_run(
    multiwriter::InlineRunKind kind,
    std::string rev_id,
    std::string author,
    std::string timestamp,
    std::string text
) {
    multiwriter::InlineRun r;
    r.kind = kind;
    r.revision_id = std::move(rev_id);
    r.author = std::move(author);
    r.timestamp = std::move(timestamp);
    r.text = std::move(text);
    return r;
}

multiwriter::InlineRun make_comment_run(
    std::string rev_id,
    std::string author,
    std::string timestamp,
    std::string anchor,
    std::string body
) {
    multiwriter::InlineRun r;
    r.kind = multiwriter::InlineRunKind::Comment;
    r.revision_id = std::move(rev_id);
    r.author = std::move(author);
    r.timestamp = std::move(timestamp);
    r.anchor_text = std::move(anchor);
    r.comment_body = std::move(body);
    return r;
}

multiwriter::TableCell make_cell(
    std::vector<multiwriter::InlineRun> runs,
    int colspan,
    int rowspan,
    multiwriter::CellAlign align,
    bool is_header
) {
    multiwriter::TableCell c;
    c.runs = std::move(runs);
    c.colspan = colspan;
    c.rowspan = rowspan;
    c.align = align;
    c.is_header = is_header;
    return c;
}

multiwriter::Document build_comprehensive_document() {
    using namespace multiwriter;
    Document doc;
    doc.schema_version = "1.0.0";
    doc.id = "doc-thesis-ch4";
    doc.title = "Cross-Platform Exome CNV Analysis & Verification";
    doc.subtitle = "Unified IR Benchmark";
    doc.authors = {"Yonatan Ariel Wolberg", "Prof Zan'e Lombard"};
    doc.language = "en-GB";
    doc.bibliography_file = "references.bib";

    // 1. Heading
    Block h1;
    h1.kind = BlockKind::Heading;
    h1.id = "blk-h1";
    h1.level = 1;
    h1.label = "sec:methods";
    h1.runs = {make_text_run(InlineRunKind::Text, "Methods & Escaping (100% R&D_Test)")};
    doc.blocks.push_back(std::move(h1));

    // 2. Rich paragraph exercising every InlineRunKind
    Block p1;
    p1.kind = BlockKind::Paragraph;
    p1.id = "blk-p1";
    p1.runs = {
        make_text_run(InlineRunKind::Text, "We evaluate "),
        make_text_run(InlineRunKind::Bold, "multi-caller consensus"),
        make_text_run(InlineRunKind::Text, " using "),
        make_text_run(InlineRunKind::Italic, "in silico"),
        make_text_run(InlineRunKind::Text, " validation in "),
        make_text_run(InlineRunKind::Code, "core_cpp::emit"),
        make_text_run(InlineRunKind::Text, " with integral "),
        make_math_run("\\int_0^\\infty f(x) \\ge 0, x \\le 1, y \\ne 2"),
        make_text_run(InlineRunKind::Text, " "),
        make_citation_run({"wolberg2026", "lombard2025"}, "see", "p. 42"),
        make_text_run(InlineRunKind::Text, " as shown in "),
        make_crossref_run("Table", "tab:benchmarks"),
        make_text_run(InlineRunKind::Footnote, "All analyses run 100% offline under POPIA."),
        make_text_run(InlineRunKind::Text, " "),
        make_tracked_run(InlineRunKind::Insertion, "rev-ins-1", "Prof Zan'e Lombard", "2026-12-22T10:15:00Z", "Confirmed on DDD-Africa."),
        make_tracked_run(InlineRunKind::Deletion, "rev-del-1", "Prof Scott Hazelhurst", "2026-12-22T10:20:00Z", "Draft placeholder text."),
        make_comment_run("cmt-1", "Supervisor", "2026-12-22T10:25:00Z", "high-confidence calls", "Add CI bounds here.")
    };
    doc.blocks.push_back(std::move(p1));

    // 3. Table with colspan, rowspan, and repeating header_rows
    Block tbl;
    tbl.kind = BlockKind::Table;
    tbl.id = "blk-tab1";
    tbl.label = "tab:benchmarks";
    tbl.caption = "Caller Sensitivity & Precision Benchmark";
    tbl.header_rows = 1;

    TableRow hdr;
    hdr.cells.push_back(make_cell({make_text_run(InlineRunKind::Text, "Method")}, 1, 1, CellAlign::Left, true));
    hdr.cells.push_back(make_cell({make_text_run(InlineRunKind::Text, "Metrics (DDD-UK)")}, 2, 1, CellAlign::Center, true));
    tbl.rows.push_back(std::move(hdr));

    TableRow r1;
    r1.cells.push_back(make_cell({make_text_run(InlineRunKind::Bold, "Ensemble")}, 1, 2, CellAlign::Left, false));
    r1.cells.push_back(make_cell({make_text_run(InlineRunKind::Text, "Recall")}, 1, 1, CellAlign::Center, false));
    r1.cells.push_back(make_cell({make_text_run(InlineRunKind::Text, "94.2%")}, 1, 1, CellAlign::Right, false));
    tbl.rows.push_back(std::move(r1));

    TableRow r2;
    r2.cells.push_back(make_cell({make_text_run(InlineRunKind::Text, "Precision")}, 1, 1, CellAlign::Center, false));
    r2.cells.push_back(make_cell({make_text_run(InlineRunKind::Text, "91.8%")}, 1, 1, CellAlign::Right, false));
    tbl.rows.push_back(std::move(r2));
    doc.blocks.push_back(std::move(tbl));

    // 4. Figure
    Block fig;
    fig.kind = BlockKind::Figure;
    fig.id = "blk-fig1";
    fig.label = "fig:architecture";
    fig.src = "assets/architecture.svg";
    fig.caption = "Unified Cross-Platform NextGen Architecture";
    fig.alt = "Block diagram of C++20 core, Tauri v2 host, and responsive UI";
    fig.width_fraction = 0.85;
    doc.blocks.push_back(std::move(fig));

    // 5. Display Math with equation number
    Block eq;
    eq.kind = BlockKind::MathDisplay;
    eq.id = "blk-eq1";
    eq.label = "eq:f1";
    eq.latex = "F_1 = \\frac{2 \\cdot TP}{2 \\cdot TP + FP + FN} + \\sqrt{\\partial x + \\nabla y}";
    eq.equation_number = "4.1";
    doc.blocks.push_back(std::move(eq));

    // 6. Callout
    Block cal;
    cal.kind = BlockKind::Callout;
    cal.id = "blk-cal1";
    cal.callout_kind = CalloutKind::Important;
    cal.callout_title = "App Store & POPIA Compliance";
    cal.runs = {make_text_run(InlineRunKind::Text, "Zero GPL/LGPL dependencies and zero external CDNs.")};
    doc.blocks.push_back(std::move(cal));

    // 7. CodeBlock
    Block cb;
    cb.kind = BlockKind::CodeBlock;
    cb.id = "blk-code1";
    cb.code_language = "cpp";
    cb.caption = "C-ABI invocation example";
    cb.code = "MwStringResult r = mw_emit_typst(json, 1, 0);\nmw_free_result(&r);";
    doc.blocks.push_back(std::move(cb));

    // 8. SceneMeta (Scrivener / Plottr / yWriter 7 fields)
    Block sc;
    sc.kind = BlockKind::SceneMeta;
    sc.id = "blk-scene1";
    sc.scene_meta.scene_title = "Chapter 1: The Discovery";
    sc.scene_meta.status = SceneStatus::Revised;
    sc.scene_meta.pov_character = "Dr. Aria Ndlovu";
    sc.scene_meta.goal = "Validate the de novo exon deletion before board review";
    sc.scene_meta.conflict = "Corrupted reference panel introduces false positives";
    sc.scene_meta.outcome = "Multi-caller consensus isolates the true pathogenic CNV";
    sc.scene_meta.characters = {"Dr. Aria Ndlovu", "Prof. Mokoena"};
    sc.scene_meta.locations = {"Johannesburg Genomics Lab"};
    sc.scene_meta.items = {"Encrypted Vault USB"};
    sc.scene_meta.plotline = "Main Research Arc";
    sc.scene_meta.beat_summary = "Inciting incident in the bioinformatics suite";
    sc.scene_meta.relevance = 9;
    sc.scene_meta.tension = 8;
    sc.scene_meta.humor = 2;
    sc.scene_meta.quality = 9;
    sc.scene_meta.duration_minutes = 45;
    sc.scene_meta.unused = false;
    sc.scene_meta.word_target = 2200;
    doc.blocks.push_back(std::move(sc));

    return doc;
}

void test_json_roundtrip() {
    using namespace multiwriter;
    Document orig = build_comprehensive_document();
    std::string j1 = document_to_json(orig);
    Document parsed = document_from_json(j1);
    std::string j2 = document_to_json(parsed);

    expect(j1 == j2, "JSON roundtrip canonical identity");
    expect(parsed.blocks.size() == 8, "JSON roundtrip preserves all 8 block types");
    expect(parsed.title == orig.title, "JSON roundtrip preserves title");
    expect(parsed.authors.size() == 2, "JSON roundtrip preserves authors");

    const auto& sm = parsed.blocks[7].scene_meta;
    expect(sm.pov_character == "Dr. Aria Ndlovu", "SceneMeta preserves POV");
    expect(contains(sm.goal, "de novo"), "SceneMeta preserves yWriter 7 Goal");
    expect(sm.tension == 8 && sm.relevance == 9 && sm.duration_minutes == 45,
           "SceneMeta preserves yWriter 7 ratings & duration");
    expect(sm.plotline == "Main Research Arc", "SceneMeta preserves Plottr plotline");
}

void test_escaping_and_security() {
    using namespace multiwriter;

    std::string xml_esc = escape_xml("<script>alert(\"x\" & 'y')</script>\x01");
    expect(xml_esc == "&lt;script&gt;alert(&quot;x&quot; &amp; &apos;y&apos;)&lt;/script&gt;",
           "XML escaping neutralizes XSS & strips control chars");

    std::string tex_esc = escape_latex("C:\\data\\100%_test & {a}^~#");
    expect(contains(tex_esc, "\\textbackslash{}data\\textbackslash{}100\\%\\_test \\& \\{a\\}\\textasciicircum{}\\textasciitilde{}\\#"),
           "LaTeX escaping single-pass without backslash corruption", tex_esc);

    std::string typ_esc = escape_typst_markup("Use #set *bold* _italic_ <lbl> @ref $x$");
    expect(contains(typ_esc, "\\#set \\*bold\\* \\_italic\\_ \\<lbl\\> \\@ref \\$x\\$"),
           "Typst markup escaping neutralizes control characters", typ_esc);

    std::string id_safe = sanitize_identifier("sec:my_label;\\write18{id}");
    expect(!contains(id_safe, "\\") && !contains(id_safe, ";") && !contains(id_safe, "{"),
           "Identifier sanitizer strips injection characters", id_safe);
}

void test_single_source_emitters() {
    using namespace multiwriter;
    Document doc = build_comprehensive_document();
    EmitOptions opts;
    opts.standalone = true;
    opts.include_scene_meta = true;

    // 1. LaTeX Emitter
    std::string tex = emit_latex(doc, opts);
    expect(contains(tex, "\\section{Methods \\& Escaping (100\\% R\\&D\\_Test)}\\label{sec:methods}"),
           "LaTeX emits escaped section + label");
    expect(contains(tex, "\\parencite[see][p. 42]{wolberg2026,lombard2025}"),
           "LaTeX emits biblatex parencite with prefix & locator");
    expect(contains(tex, "Table~\\ref{tab:benchmarks}"), "LaTeX emits cross-ref");
    expect(contains(tex, "\\toprule") && contains(tex, "\\midrule") && contains(tex, "\\bottomrule"),
           "LaTeX emits booktabs table rules");
    expect(contains(tex, "\\multicolumn{2}{c}{Metrics (DDD-UK)}"), "LaTeX emits multicolumn");
    expect(contains(tex, "\\multirow{2}{*}{\\textbf{Ensemble}}"), "LaTeX emits multirow");
    expect(contains(tex, "\\begin{figure}[htbp]") && contains(tex, "\\label{fig:architecture}"),
           "LaTeX emits figure environment");
    expect(contains(tex, "\\begin{equation}") && contains(tex, "\\tag{4.1}"),
           "LaTeX emits numbered display equation");
    expect(contains(tex, "\\begin{tcolorbox}[title={App Store \\& POPIA Compliance}]"),
           "LaTeX emits tcolorbox callout");
    expect(contains(tex, "\\begin{verbatim}") && contains(tex, "mw_emit_typst"),
           "LaTeX preserves verbatim code block");
    expect(contains(tex, "$\\int_0^\\infty f(x) \\ge 0, x \\le 1, y \\ne 2$"),
           "LaTeX preserves inline math symbols intact");

    // 2. Typst Emitter
    std::string typ = emit_typst(doc, opts);
    expect(contains(typ, "= Methods & Escaping") && contains(typ, "<sec:methods>"),
           "Typst emits heading & label");
    expect(contains(typ, "table.header(") && contains(typ, "colspan: 2") && contains(typ, "rowspan: 2"),
           "Typst emits native table.header + colspan/rowspan");
    expect(contains(typ, "image(\"assets/architecture.svg\"") && contains(typ, "alt: \"Block diagram"),
           "Typst emits figure image with alt text");
    expect(contains(typ, "integral_0^infinity") && contains(typ, ">=") && contains(typ, "<=") && contains(typ, "!="),
           "Typst converts inline math tokens without prefix corruption", typ);
    expect(contains(typ, "(2 dot.c TP)/(2 dot.c TP + FP + FN)"),
           "Typst converts display fraction to Typst math", typ);
    expect(contains(typ, "#underline(stroke: blue)") && contains(typ, "#strike(stroke: red)"),
           "Typst renders tracked insertions & deletions");

    // 3. ISO/IEC 29500 OpenXML WordprocessingML Emitter
    std::string xml = emit_ooxml_document_xml(doc, opts);
    expect(contains(xml, "<w:pStyle w:val=\"Heading1\"/><w:keepNext/><w:keepLines/><w:widowControl/><w:outlineLvl w:val=\"0\"/>"),
           "OOXML emits Heading1 with keepNext + outlineLvl + widowControl");
    expect(contains(xml, "<w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>"),
           "OOXML emits repeating w:tblHeader + w:cantSplit on header rows");
    expect(contains(xml, "<w:gridSpan w:val=\"2\"/>"),
           "OOXML emits w:gridSpan for colspan");
    expect(contains(xml, "<w:vMerge w:val=\"restart\"/>") && contains(xml, "<w:vMerge/>"),
           "OOXML emits w:vMerge restart + continuation cell for rowspan");
    expect(contains(xml, "<w:ins w:id=\"1\" w:author=\"Prof Zan&apos;e Lombard\" w:date=\"2026-12-22T10:15:00Z\">"),
           "OOXML emits native w:ins Track Changes with author & ISO-8601 timestamp");
    expect(contains(xml, "<w:del w:id=\"2\" w:author=\"Prof Scott Hazelhurst\" w:date=\"2026-12-22T10:20:00Z\">") &&
           contains(xml, "<w:delText xml:space=\"preserve\">Draft placeholder text.</w:delText>"),
           "OOXML emits native w:del + w:delText Track Changes");
    expect(contains(xml, "<w:commentRangeStart w:id=\"1\"/>") && contains(xml, "<w:commentReference w:id=\"1\"/>"),
           "OOXML emits native Word comment range markers");
    expect(contains(xml, "<m:oMathPara><m:oMath>") && contains(xml, "<m:f><m:num>") && contains(xml, "<m:rad>"),
           "OOXML emits native OMML display equation with fraction and radical");
    expect(contains(xml, "\xE2\x88\xAB") && contains(xml, "\xE2\x88\x9E") &&
           contains(xml, "\xE2\x89\xA5") && contains(xml, "\xE2\x89\xA4") &&
           contains(xml, "\xE2\x89\xA0") && contains(xml, "\xE2\x88\x82") &&
           contains(xml, "\xE2\x88\x87"),
           "OOXML OMML accurately encodes integral, infty, ge, le, ne, partial, nabla");
    expect(!contains(xml, "\xE2\x88\x88""fty") && !contains(xml, "\xE2\x88\x88""t"),
           "OOXML OMML strictly immune to \\in prefix corruption");
}

void test_c_abi_and_memory_safety() {
    expect(std::strcmp(mw_core_version(), "0.1.0-nextgen") == 0, "C-ABI version string");
    expect(mw_core_abi_version() == MW_CORE_ABI_VERSION, "C-ABI numeric ABI version");

    MwStringResult null_res = mw_emit_latex(nullptr, 1, 0);
    expect(null_res.status_code == MW_ERR_NULL_ARG && null_res.data == nullptr && null_res.error_message != nullptr,
           "C-ABI rejects NULL input safely");
    mw_free_result(&null_res);
    expect(null_res.error_message == nullptr, "mw_free_result clears pointers");
    mw_free_result(nullptr);
    mw_free_string(nullptr);

    MwStringResult bad_json = mw_ir_normalize_json("{not valid json");
    expect(bad_json.status_code == MW_ERR_INVALID_JSON && bad_json.data == nullptr && bad_json.error_message != nullptr,
           "C-ABI catches JSON parse error without C++ exception unwinding");
    mw_free_result(&bad_json);

    const char* bad_heading = R"({"schema_version":"1.0.0","title":"T","blocks":[{"type":"heading","level":9,"runs":[]}]})";
    MwStringResult bad_val = mw_emit_typst(bad_heading, 1, 0);
    expect(bad_val.status_code == MW_ERR_VALIDATION && bad_val.data == nullptr,
           "C-ABI catches IR validation error safely");
    mw_free_result(&bad_val);

    std::string json_in = multiwriter::document_to_json(build_comprehensive_document());

    MwStringResult norm = mw_ir_normalize_json(json_in.c_str());
    expect(norm.status_code == MW_OK && norm.data != nullptr && std::string(norm.data) == json_in,
           "C-ABI mw_ir_normalize_json exact roundtrip");

    MwStringResult tex = mw_emit_latex(norm.data, 1, 0);
    expect(tex.status_code == MW_OK && tex.length > 200 && contains(tex.data, "\\toprule"),
           "C-ABI mw_emit_latex succeeds");

    MwStringResult typ = mw_emit_typst(norm.data, 1, 0);
    expect(typ.status_code == MW_OK && typ.length > 200 && contains(typ.data, "table.header("),
           "C-ABI mw_emit_typst succeeds");

    MwStringResult ooxml = mw_emit_ooxml_document_xml(norm.data, 0);
    expect(ooxml.status_code == MW_OK && ooxml.length > 500 && contains(ooxml.data, "<m:oMathPara>"),
           "C-ABI mw_emit_ooxml_document_xml succeeds");

    MwStringResult stats = mw_compute_word_count_json(norm.data);
    expect(stats.status_code == MW_OK && contains(stats.data, "\"headings\":1") &&
           contains(stats.data, "\"tables\":1") && contains(stats.data, "\"figures\":1") &&
           contains(stats.data, "\"display_equations\":1") && contains(stats.data, "\"citations\":2") &&
           contains(stats.data, "\"tracked_insertions\":1") && contains(stats.data, "\"tracked_deletions\":1") &&
           contains(stats.data, "\"scenes\":1"),
           "C-ABI mw_compute_word_count_json accurate AST metrics",
           stats.data ? stats.data : "NULL");

    mw_free_result(&norm);
    mw_free_result(&tex);
    mw_free_result(&typ);
    mw_free_result(&ooxml);
    mw_free_result(&stats);
}

} // namespace

int main() {
    test_json_roundtrip();
    test_escaping_and_security();
    test_single_source_emitters();
    test_c_abi_and_memory_safety();

    std::cout << "Multi-Writer NextGen core-cpp tests: "
              << g_passed << " passed, " << g_failed << " failed.\n";
    return (g_failed == 0) ? 0 : 1;
}
