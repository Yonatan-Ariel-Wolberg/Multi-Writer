#include "multiwriter_core.h"
#include "multiwriter/ir.hpp"
#include "multiwriter/json.hpp"

#include <cstdlib>
#include <cstring>
#include <exception>
#include <string>

namespace {

char* alloc_c_string(const std::string& src) {
    char* buf = static_cast<char*>(std::malloc(src.size() + 1));
    if (!buf) return nullptr;
    std::memcpy(buf, src.data(), src.size());
    buf[src.size()] = '\0';
    return buf;
}

MwStringResult make_ok(const std::string& payload) {
    MwStringResult res{};
    res.data = alloc_c_string(payload);
    if (!res.data) {
        res.status_code = MW_ERR_INTERNAL;
        res.length = 0;
        res.error_message = alloc_c_string("Out of memory allocating output buffer");
        return res;
    }
    res.status_code = MW_OK;
    res.length = payload.size();
    res.error_message = nullptr;
    return res;
}

MwStringResult make_err(MwStatusCode code, const std::string& message) {
    MwStringResult res{};
    res.status_code = static_cast<int32_t>(code);
    res.data = nullptr;
    res.length = 0;
    res.error_message = alloc_c_string(message);
    return res;
}

template <typename Fn>
MwStringResult run_guarded(const char* ir_json, Fn&& fn) {
    if (!ir_json) {
        return make_err(MW_ERR_NULL_ARG, "ir_json pointer must not be NULL");
    }
    try {
        multiwriter::Document doc = multiwriter::document_from_json(ir_json);
        return make_ok(fn(doc));
    } catch (const multiwriter::json::JsonParseError& e) {
        return make_err(MW_ERR_INVALID_JSON, e.what());
    } catch (const multiwriter::IrValidationError& e) {
        return make_err(MW_ERR_VALIDATION, e.what());
    } catch (const std::exception& e) {
        return make_err(MW_ERR_INTERNAL, e.what());
    } catch (...) {
        return make_err(MW_ERR_INTERNAL, "Unknown non-standard C++ exception");
    }
}

} // namespace

extern "C" {

MW_API const char* mw_core_version(void) {
    return "0.1.0-nextgen";
}

MW_API uint32_t mw_core_abi_version(void) {
    return MW_CORE_ABI_VERSION;
}

MW_API MwStringResult mw_ir_normalize_json(const char* ir_json) {
    return run_guarded(ir_json, [](const multiwriter::Document& doc) {
        return multiwriter::document_to_json(doc);
    });
}

MW_API MwStringResult mw_emit_latex(
    const char* ir_json,
    int32_t standalone,
    int32_t include_scene_meta
) {
    return run_guarded(ir_json, [=](const multiwriter::Document& doc) {
        multiwriter::EmitOptions opts;
        opts.standalone = (standalone != 0);
        opts.include_scene_meta = (include_scene_meta != 0);
        return multiwriter::emit_latex(doc, opts);
    });
}

MW_API MwStringResult mw_emit_typst(
    const char* ir_json,
    int32_t standalone,
    int32_t include_scene_meta
) {
    return run_guarded(ir_json, [=](const multiwriter::Document& doc) {
        multiwriter::EmitOptions opts;
        opts.standalone = (standalone != 0);
        opts.include_scene_meta = (include_scene_meta != 0);
        return multiwriter::emit_typst(doc, opts);
    });
}

MW_API MwStringResult mw_emit_ooxml_document_xml(
    const char* ir_json,
    int32_t include_scene_meta
) {
    return run_guarded(ir_json, [=](const multiwriter::Document& doc) {
        multiwriter::EmitOptions opts;
        opts.standalone = true;
        opts.include_scene_meta = (include_scene_meta != 0);
        return multiwriter::emit_ooxml_document_xml(doc, opts);
    });
}

MW_API MwStringResult mw_compute_word_count_json(const char* ir_json) {
    return run_guarded(ir_json, [](const multiwriter::Document& doc) {
        auto metrics = multiwriter::compute_document_metrics(doc);
        return multiwriter::metrics_to_json(metrics);
    });
}

MW_API void mw_free_string(char* ptr) {
    std::free(ptr);
}

MW_API void mw_free_result(MwStringResult* result) {
    if (!result) return;
    mw_free_string(result->data);
    mw_free_string(result->error_message);
    result->data = nullptr;
    result->error_message = nullptr;
    result->length = 0;
}

} // extern "C"
