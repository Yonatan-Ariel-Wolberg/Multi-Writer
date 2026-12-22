use std::env;
use std::path::PathBuf;

fn main() {
    let manifest_dir = PathBuf::from(env::var("CARGO_MANIFEST_DIR").expect("CARGO_MANIFEST_DIR"));
    let core_dir = manifest_dir.join("../core-cpp");

    println!("cargo:rerun-if-env-changed=MULTIWRITER_CORE_LIB_DIR");
    println!(
        "cargo:rerun-if-changed={}",
        core_dir.join("include/multiwriter_core.h").display()
    );
    println!(
        "cargo:rerun-if-changed={}",
        core_dir.join("include/multiwriter/ir.hpp").display()
    );
    println!(
        "cargo:rerun-if-changed={}",
        core_dir.join("include/multiwriter/json.hpp").display()
    );
    println!(
        "cargo:rerun-if-changed={}",
        core_dir.join("src/ir.cpp").display()
    );
    println!(
        "cargo:rerun-if-changed={}",
        core_dir.join("src/emitters.cpp").display()
    );
    println!(
        "cargo:rerun-if-changed={}",
        core_dir.join("src/c_api.cpp").display()
    );

    // Allow linking a prebuilt static library (e.g., iOS .xcframework slice or Android NDK build)
    if let Ok(prebuilt_dir) = env::var("MULTIWRITER_CORE_LIB_DIR") {
        println!("cargo:rustc-link-search=native={prebuilt_dir}");
        println!("cargo:rustc-link-lib=static=multiwriter_core");
        let target_os = env::var("CARGO_CFG_TARGET_OS").unwrap_or_default();
        if target_os == "macos" || target_os == "ios" {
            println!("cargo:rustc-link-lib=dylib=c++");
        } else if target_os == "linux" {
            println!("cargo:rustc-link-lib=dylib=stdc++");
        } else if target_os == "android" {
            println!("cargo:rustc-link-lib=dylib=c++_shared");
        }
    } else {
        // Compile portable C++20 core-cpp directly into static libmultiwriter_core.a
        let mut build = cc::Build::new();
        build
            .cpp(true)
            .std("c++20")
            .include(core_dir.join("include"))
            .define("MW_STATIC_LIB", None)
            .file(core_dir.join("src/ir.cpp"))
            .file(core_dir.join("src/emitters.cpp"))
            .file(core_dir.join("src/c_api.cpp"));

        if cfg!(not(target_env = "msvc")) {
            build.flag_if_supported("-Wall").flag_if_supported("-Wextra");
        }
        build.compile("multiwriter_core");
    }

    tauri_build::build();
}
