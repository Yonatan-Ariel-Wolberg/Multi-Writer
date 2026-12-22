cmake_minimum_required(VERSION 3.20)
project(multiwriter_core
    VERSION 0.1.0
    DESCRIPTION "Multi-Writer NextGen Portable C++20 Document IR & Emitter Core (MIT)"
    LANGUAGES CXX
)

# Strictly C++20, zero compiler extensions, zero copyleft dependencies
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

option(MW_BUILD_STATIC "Build static library (Tauri Rust FFI, iOS XCFramework)" ON)
option(MW_BUILD_SHARED "Build shared library (Desktop .so/.dylib/.dll, Android NDK .so)" OFF)
option(MW_BUILD_TESTS  "Build and register native CTest unit tests" ON)
option(MW_BUILD_WASM   "Configure Emscripten WASM module build" OFF)

if(EMSCRIPTEN)
    set(MW_BUILD_WASM ON CACHE BOOL "Emscripten detected" FORCE)
    set(MW_BUILD_TESTS OFF CACHE BOOL "Disable host CTest under Emscripten" FORCE)
    set(MW_BUILD_SHARED OFF CACHE BOOL "Disable shared lib under Emscripten" FORCE)
endif()

set(MW_CORE_SOURCES
    src/ir.cpp
    src/emitters.cpp
    src/c_api.cpp
)

set(MW_CORE_HEADERS
    include/multiwriter_core.h
    include/multiwriter/json.hpp
    include/multiwriter/ir.hpp
)

function(mw_apply_target_options target_name)
    target_include_directories(${target_name}
        PUBLIC
            $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
            $<INSTALL_INTERFACE:include>
    )
    target_compile_features(${target_name} PUBLIC cxx_std_20)

    if(MSVC)
        target_compile_options(${target_name} PRIVATE /W4 /utf-8)
    else()
        target_compile_options(${target_name} PRIVATE -Wall -Wextra -Wpedantic)
    endif()

    if(ANDROID)
        # Android 15+ (API 35+) 16 KB ELF page-size alignment compliance
        target_link_options(${target_name} PRIVATE "-Wl,-z,max-page-size=16384")
    endif()
endfunction()

# Static library target (default for Tauri v2 FFI & iOS static .xcframework)
if(MW_BUILD_STATIC)
    add_library(multiwriter_core_static STATIC ${MW_CORE_SOURCES} ${MW_CORE_HEADERS})
    set_target_properties(multiwriter_core_static PROPERTIES
        OUTPUT_NAME multiwriter_core
        PUBLIC_HEADER "${CMAKE_CURRENT_SOURCE_DIR}/include/multiwriter_core.h"
    )
    target_compile_definitions(multiwriter_core_static PUBLIC MW_STATIC_LIB)
    mw_apply_target_options(multiwriter_core_static)

    if(APPLE AND IOS)
        set_target_properties(multiwriter_core_static PROPERTIES
            XCODE_ATTRIBUTE_ENABLE_BITCODE "NO"
            XCODE_ATTRIBUTE_SKIP_INSTALL "NO"
        )
    endif()
endif()

# Shared library target (Desktop .so/.dylib/.dll & Android NDK libmultiwriter_core.so)
if(MW_BUILD_SHARED)
    add_library(multiwriter_core_shared SHARED ${MW_CORE_SOURCES} ${MW_CORE_HEADERS})
    set_target_properties(multiwriter_core_shared PROPERTIES
        OUTPUT_NAME multiwriter_core
        VERSION ${PROJECT_VERSION}
        SOVERSION 0
        CXX_VISIBILITY_PRESET hidden
        VISIBILITY_INLINES_HIDDEN ON
    )
    target_compile_definitions(multiwriter_core_shared PRIVATE MW_BUILDING_SHARED)
    mw_apply_target_options(multiwriter_core_shared)
endif()

# Emscripten WebAssembly target (Offline Web PWA WebWorker runtime)
if(MW_BUILD_WASM)
    add_executable(multiwriter_core_wasm ${MW_CORE_SOURCES} ${MW_CORE_HEADERS})
    mw_apply_target_options(multiwriter_core_wasm)
    target_compile_definitions(multiwriter_core_wasm PRIVATE MW_BUILDING_WASM)
    set_target_properties(multiwriter_core_wasm PROPERTIES
        OUTPUT_NAME "multiwriter_core"
        SUFFIX ".mjs"
    )
    target_link_options(multiwriter_core_wasm PRIVATE
        "-sMODULARIZE=1"
        "-sEXPORT_ES6=1"
        "-sENVIRONMENT=web,worker"
        "-sALLOW_MEMORY_GROWTH=1"
        "-sFILESYSTEM=0"
        "-sNO_EXIT_RUNTIME=1"
        "-sEXPORTED_FUNCTIONS=['_mw_core_version','_mw_core_abi_version','_mw_ir_normalize_json','_mw_emit_latex','_mw_emit_typst','_mw_emit_ooxml_document_xml','_mw_compute_word_count_json','_mw_free_string','_mw_free_result','_malloc','_free']"
        "-sEXPORTED_RUNTIME_METHODS=['ccall','cwrap','UTF8ToString','stringToUTF8','lengthBytesUTF8','getValue']"
    )
endif()

# Native CTest verification suite
if(MW_BUILD_TESTS AND NOT EMSCRIPTEN)
    enable_testing()
    add_executable(test_core_cpp tests/test_core_cpp.cpp)
    if(TARGET multiwriter_core_static)
        target_link_libraries(test_core_cpp PRIVATE multiwriter_core_static)
    elseif(TARGET multiwriter_core_shared)
        target_link_libraries(test_core_cpp PRIVATE multiwriter_core_shared)
    else()
        message(FATAL_ERROR "Enable MW_BUILD_STATIC or MW_BUILD_SHARED to build tests")
    endif()
    mw_apply_target_options(test_core_cpp)
    add_test(NAME core_cpp_unit_tests COMMAND test_core_cpp)
endif()
