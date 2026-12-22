#pragma once

/*
 * Self-contained, strict RFC 8259 JSON parser and deterministic serializer (MIT).
 * Zero third-party dependencies so core-cpp builds identically on macOS, Linux,
 * Windows, Android NDK, iOS XCFramework, and Emscripten WASM without network fetch.
 */

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <iomanip>
#include <limits>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <variant>
#include <vector>

namespace multiwriter::json {

class JsonParseError : public std::runtime_error {
public:
    explicit JsonParseError(const std::string& msg) : std::runtime_error(msg) {}
};

struct Value {
    using Array = std::vector<Value>;
    using Object = std::map<std::string, Value>;
    using Storage = std::variant<std::nullptr_t, bool, int64_t, double, std::string, Array, Object>;

    Storage data{nullptr};

    Value() = default;
    Value(std::nullptr_t) : data(nullptr) {}
    Value(bool b) : data(b) {}
    Value(int i) : data(static_cast<int64_t>(i)) {}
    Value(int64_t i) : data(i) {}
    Value(double d) : data(d) {}
    Value(const char* s) : data(std::string(s ? s : "")) {}
    Value(std::string s) : data(std::move(s)) {}
    Value(Array a) : data(std::move(a)) {}
    Value(Object o) : data(std::move(o)) {}

    bool is_null() const { return std::holds_alternative<std::nullptr_t>(data); }
    bool is_bool() const { return std::holds_alternative<bool>(data); }
    bool is_int() const { return std::holds_alternative<int64_t>(data); }
    bool is_double() const { return std::holds_alternative<double>(data); }
    bool is_number() const { return is_int() || is_double(); }
    bool is_string() const { return std::holds_alternative<std::string>(data); }
    bool is_array() const { return std::holds_alternative<Array>(data); }
    bool is_object() const { return std::holds_alternative<Object>(data); }

    bool as_bool(bool fallback = false) const {
        return is_bool() ? std::get<bool>(data) : fallback;
    }

    int64_t as_int(int64_t fallback = 0) const {
        if (is_int()) return std::get<int64_t>(data);
        if (is_double()) return static_cast<int64_t>(std::get<double>(data));
        return fallback;
    }

    double as_double(double fallback = 0.0) const {
        if (is_double()) return std::get<double>(data);
        if (is_int()) return static_cast<double>(std::get<int64_t>(data));
        return fallback;
    }

    const std::string& as_string() const {
        if (!is_string()) throw JsonParseError("Expected JSON string");
        return std::get<std::string>(data);
    }

    std::string as_string_or(const std::string& fallback = "") const {
        return is_string() ? std::get<std::string>(data) : fallback;
    }

    const Array& as_array() const {
        if (!is_array()) throw JsonParseError("Expected JSON array");
        return std::get<Array>(data);
    }

    const Object& as_object() const {
        if (!is_object()) throw JsonParseError("Expected JSON object");
        return std::get<Object>(data);
    }

    const Value* get(const std::string& key) const {
        if (!is_object()) return nullptr;
        const auto& obj = std::get<Object>(data);
        auto it = obj.find(key);
        return (it == obj.end()) ? nullptr : &it->second;
    }
};

namespace detail {

inline void append_utf8(std::string& out, uint32_t cp) {
    if (cp <= 0x7F) {
        out.push_back(static_cast<char>(cp));
    } else if (cp <= 0x7FF) {
        out.push_back(static_cast<char>(0xC0 | ((cp >> 6) & 0x1F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else if (cp <= 0xFFFF) {
        out.push_back(static_cast<char>(0xE0 | ((cp >> 12) & 0x0F)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else if (cp <= 0x10FFFF) {
        out.push_back(static_cast<char>(0xF0 | ((cp >> 18) & 0x07)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
    } else {
        throw JsonParseError("Invalid Unicode code point");
    }
}

class Parser {
public:
    explicit Parser(std::string_view src) : src_(src), pos_(0), depth_(0) {}

    Value parse_root() {
        skip_ws();
        Value v = parse_value();
        skip_ws();
        if (pos_ != src_.size()) {
            throw JsonParseError("Trailing characters after JSON document");
        }
        return v;
    }

private:
    static constexpr int kMaxDepth = 128;

    void skip_ws() {
        while (pos_ < src_.size()) {
            char c = src_[pos_];
            if (c == ' ' || c == '\t' || c == '\n' || c == '\r') {
                ++pos_;
            } else {
                break;
            }
        }
    }

    char peek() const {
        if (pos_ >= src_.size()) throw JsonParseError("Unexpected end of JSON input");
        return src_[pos_];
    }

    char consume() {
        char c = peek();
        ++pos_;
        return c;
    }

    Value parse_value() {
        if (++depth_ > kMaxDepth) {
            throw JsonParseError("Maximum JSON nesting depth exceeded");
        }
        struct DepthGuard {
            int& d;
            ~DepthGuard() { --d; }
        } guard{depth_};

        skip_ws();
        char c = peek();
        switch (c) {
            case '{': return parse_object();
            case '[': return parse_array();
            case '"': return Value(parse_string());
            case 't': return parse_literal("true", Value(true));
            case 'f': return parse_literal("false", Value(false));
            case 'n': return parse_literal("null", Value(nullptr));
            default:
                if (c == '-' || (c >= '0' && c <= '9')) {
                    return parse_number();
                }
                throw JsonParseError(std::string("Unexpected token in JSON: ") + c);
        }
    }

    Value parse_literal(std::string_view lit, Value result) {
        if (src_.substr(pos_, lit.size()) != lit) {
            throw JsonParseError(std::string("Expected literal ") + std::string(lit));
        }
        pos_ += lit.size();
        return result;
    }

    uint32_t parse_hex4() {
        if (pos_ + 4 > src_.size()) throw JsonParseError("Incomplete \\uXXXX escape");
        uint32_t val = 0;
        for (int i = 0; i < 4; ++i) {
            char c = src_[pos_++];
            val <<= 4;
            if (c >= '0' && c <= '9') val |= static_cast<uint32_t>(c - '0');
            else if (c >= 'a' && c <= 'f') val |= static_cast<uint32_t>(10 + (c - 'a'));
            else if (c >= 'A' && c <= 'F') val |= static_cast<uint32_t>(10 + (c - 'A'));
            else throw JsonParseError("Invalid hex digit in \\uXXXX escape");
        }
        return val;
    }

    std::string parse_string() {
        if (consume() != '"') throw JsonParseError("Expected '\"'");
        std::string out;
        while (pos_ < src_.size()) {
            char c = consume();
            if (c == '"') return out;
            if (static_cast<unsigned char>(c) < 0x20) {
                throw JsonParseError("Unescaped control character in JSON string");
            }
            if (c == '\\') {
                char esc = consume();
                switch (esc) {
                    case '"': out.push_back('"'); break;
                    case '\\': out.push_back('\\'); break;
                    case '/': out.push_back('/'); break;
                    case 'b': out.push_back('\b'); break;
                    case 'f': out.push_back('\f'); break;
                    case 'n': out.push_back('\n'); break;
                    case 'r': out.push_back('\r'); break;
                    case 't': out.push_back('\t'); break;
                    case 'u': {
                        uint32_t cp = parse_hex4();
                        if (cp >= 0xD800 && cp <= 0xDBFF) {
                            if (pos_ + 2 > src_.size() || src_[pos_] != '\\' || src_[pos_ + 1] != 'u') {
                                throw JsonParseError("Unpaired high surrogate in JSON string");
                            }
                            pos_ += 2;
                            uint32_t low = parse_hex4();
                            if (low < 0xDC00 || low > 0xDFFF) {
                                throw JsonParseError("Invalid low surrogate in JSON string");
                            }
                            cp = 0x10000 + (((cp - 0xD800) << 10) | (low - 0xDC00));
                        } else if (cp >= 0xDC00 && cp <= 0xDFFF) {
                            throw JsonParseError("Unexpected low surrogate in JSON string");
                        }
                        append_utf8(out, cp);
                        break;
                    }
                    default:
                        throw JsonParseError(std::string("Invalid JSON escape: \\") + esc);
                }
            } else {
                out.push_back(c);
            }
        }
        throw JsonParseError("Unterminated JSON string");
    }

    Value parse_number() {
        size_t start = pos_;
        if (src_[pos_] == '-') ++pos_;
        if (pos_ >= src_.size()) throw JsonParseError("Invalid JSON number");

        if (src_[pos_] == '0') {
            ++pos_;
        } else if (src_[pos_] >= '1' && src_[pos_] <= '9') {
            while (pos_ < src_.size() && src_[pos_] >= '0' && src_[pos_] <= '9') ++pos_;
        } else {
            throw JsonParseError("Invalid leading digit in JSON number");
        }

        bool is_float = false;
        if (pos_ < src_.size() && src_[pos_] == '.') {
            is_float = true;
            ++pos_;
            if (pos_ >= src_.size() || src_[pos_] < '0' || src_[pos_] > '9') {
                throw JsonParseError("Missing fractional digits in JSON number");
            }
            while (pos_ < src_.size() && src_[pos_] >= '0' && src_[pos_] <= '9') ++pos_;
        }
        if (pos_ < src_.size() && (src_[pos_] == 'e' || src_[pos_] == 'E')) {
            is_float = true;
            ++pos_;
            if (pos_ < src_.size() && (src_[pos_] == '+' || src_[pos_] == '-')) ++pos_;
            if (pos_ >= src_.size() || src_[pos_] < '0' || src_[pos_] > '9') {
                throw JsonParseError("Missing exponent digits in JSON number");
            }
            while (pos_ < src_.size() && src_[pos_] >= '0' && src_[pos_] <= '9') ++pos_;
        }

        std::string token(src_.substr(start, pos_ - start));
        if (!is_float) {
            try {
                size_t idx = 0;
                long long v = std::stoll(token, &idx, 10);
                if (idx == token.size()) return Value(static_cast<int64_t>(v));
            } catch (...) {
                // Fall through to double if out of int64 range
            }
        }
        try {
            size_t idx = 0;
            double d = std::stod(token, &idx);
            if (idx != token.size() || !std::isfinite(d)) {
                throw JsonParseError("Non-finite JSON number");
            }
            return Value(d);
        } catch (const JsonParseError&) {
            throw;
        } catch (...) {
            throw JsonParseError("Out-of-range JSON number: " + token);
        }
    }

    Value parse_array() {
        consume(); // '['
        Value::Array arr;
        skip_ws();
        if (peek() == ']') {
            ++pos_;
            return Value(std::move(arr));
        }
        while (true) {
            arr.push_back(parse_value());
            skip_ws();
            char c = consume();
            if (c == ']') break;
            if (c != ',') throw JsonParseError("Expected ',' or ']' in JSON array");
        }
        return Value(std::move(arr));
    }

    Value parse_object() {
        consume(); // '{'
        Value::Object obj;
        skip_ws();
        if (peek() == '}') {
            ++pos_;
            return Value(std::move(obj));
        }
        while (true) {
            skip_ws();
            std::string key = parse_string();
            skip_ws();
            if (consume() != ':') throw JsonParseError("Expected ':' after JSON object key");
            Value val = parse_value();
            obj[std::move(key)] = std::move(val);
            skip_ws();
            char c = consume();
            if (c == '}') break;
            if (c != ',') throw JsonParseError("Expected ',' or '}' in JSON object");
        }
        return Value(std::move(obj));
    }

    std::string_view src_;
    size_t pos_;
    int depth_;
};

inline void serialize_string(std::ostringstream& os, std::string_view s) {
    os.put('"');
    for (unsigned char c : s) {
        switch (c) {
            case '"':  os << "\\\""; break;
            case '\\': os << "\\\\"; break;
            case '\b': os << "\\b"; break;
            case '\f': os << "\\f"; break;
            case '\n': os << "\\n"; break;
            case '\r': os << "\\r"; break;
            case '\t': os << "\\t"; break;
            default:
                if (c < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", static_cast<unsigned int>(c));
                    os << buf;
                } else {
                    os.put(static_cast<char>(c));
                }
                break;
        }
    }
    os.put('"');
}

inline void serialize_value(std::ostringstream& os, const Value& v) {
    if (v.is_null()) {
        os << "null";
    } else if (v.is_bool()) {
        os << (std::get<bool>(v.data) ? "true" : "false");
    } else if (v.is_int()) {
        os << std::get<int64_t>(v.data);
    } else if (v.is_double()) {
        double d = std::get<double>(v.data);
        if (!std::isfinite(d)) {
            os << "null";
        } else {
            std::ostringstream num;
            num << std::setprecision(15) << d;
            os << num.str();
        }
    } else if (v.is_string()) {
        serialize_string(os, std::get<std::string>(v.data));
    } else if (v.is_array()) {
        const auto& arr = std::get<Value::Array>(v.data);
        os.put('[');
        for (size_t i = 0; i < arr.size(); ++i) {
            if (i > 0) os.put(',');
            serialize_value(os, arr[i]);
        }
        os.put(']');
    } else if (v.is_object()) {
        const auto& obj = std::get<Value::Object>(v.data);
        os.put('{');
        bool first = true;
        for (const auto& [k, val] : obj) {
            if (!first) os.put(',');
            first = false;
            serialize_string(os, k);
            os.put(':');
            serialize_value(os, val);
        }
        os.put('}');
    }
}

} // namespace detail

inline Value parse(std::string_view input) {
    detail::Parser p(input);
    return p.parse_root();
}

inline std::string stringify(const Value& value) {
    std::ostringstream os;
    detail::serialize_value(os, value);
    return os.str();
}

} // namespace multiwriter::json
