//! Safe Rust FFI wrapper over `core-cpp/include/multiwriter_core.h`.
//!
//! Guarantees zero C++ ABI leakage across language boundaries and deterministic
//! heap cleanup via RAII (`Drop`) even on early error returns or panics.

use std::ffi::{CStr, CString};
use std::os::raw::c_char;
use thiserror::Error;

pub const EXPECTED_ABI_VERSION: u32 = 1;

#[repr(C)]
pub struct MwStringResult {
    pub status_code: i32,
    pub data: *mut c_char,
    pub length: usize,
    pub error_message: *mut c_char,
}

extern "C" {
    fn mw_core_version() -> *const c_char;
    fn mw_core_abi_version() -> u32;
    fn mw_ir_normalize_json(ir_json: *const c_char) -> MwStringResult;
    fn mw_emit_latex(
        ir_json: *const c_char,
        standalone: i32,
        include_scene_meta: i32,
    ) -> MwStringResult;
    fn mw_emit_typst(
        ir_json: *const c_char,
        standalone: i32,
        include_scene_meta: i32,
    ) -> MwStringResult;
    fn mw_emit_ooxml_document_xml(
        ir_json: *const c_char,
        include_scene_meta: i32,
    ) -> MwStringResult;
    fn mw_compute_word_count_json(ir_json: *const c_char) -> MwStringResult;
    fn mw_free_result(result: *mut MwStringResult);
}

#[derive(Debug, Error)]
pub enum CoreFfiError {
    #[error("input string contains interior NUL byte")]
    InteriorNul(#[from] std::ffi::NulError),
    #[error("core-cpp returned non-UTF-8 output: {0}")]
    InvalidUtf8(#[from] std::str::Utf8Error),
    #[error("core-cpp ABI mismatch: expected {expected}, found {actual}")]
    AbiMismatch { expected: u32, actual: u32 },
    #[error("core-cpp error (status={status_code}): {message}")]
    CoreError { status_code: i32, message: String },
}

struct OwnedMwResult(MwStringResult);

impl Drop for OwnedMwResult {
    fn drop(&mut self) {
        // SAFETY: `mw_free_result` safely releases heap buffers allocated by core-cpp.
        unsafe {
            mw_free_result(&mut self.0);
        }
    }
}

impl OwnedMwResult {
    fn into_string(self) -> Result<String, CoreFfiError> {
        if self.0.status_code != 0 {
            let message = if self.0.error_message.is_null() {
                "unknown core-cpp failure".to_string()
            } else {
                // SAFETY: `error_message` is a valid NUL-terminated UTF-8 buffer owned by `self`.
                unsafe { CStr::from_ptr(self.0.error_message) }
                    .to_string_lossy()
                    .into_owned()
            };
            return Err(CoreFfiError::CoreError {
                status_code: self.0.status_code,
                message,
            });
        }

        if self.0.data.is_null() {
            return Ok(String::new());
        }

        // SAFETY: `data` is a valid NUL-terminated UTF-8 buffer of length `self.0.length`.
        let slice = unsafe {
            std::slice::from_raw_parts(self.0.data as *const u8, self.0.length)
        };
        let text = std::str::from_utf8(slice)?.to_owned();
        Ok(text)
    }
}

pub fn verify_abi() -> Result<(), CoreFfiError> {
    let actual = core_abi_version();
    if actual != EXPECTED_ABI_VERSION {
        return Err(CoreFfiError::AbiMismatch {
            expected: EXPECTED_ABI_VERSION,
            actual,
        });
    }
    Ok(())
}

pub fn core_version() -> String {
    // SAFETY: `mw_core_version` returns a static NUL-terminated ASCII string.
    unsafe { CStr::from_ptr(mw_core_version()) }
        .to_string_lossy()
        .into_owned()
}

pub fn core_abi_version() -> u32 {
    // SAFETY: pure C function returning constant uint32_t.
    unsafe { mw_core_abi_version() }
}

pub fn ir_normalize_json(ir_json: &str) -> Result<String, CoreFfiError> {
    let c_in = CString::new(ir_json)?;
    // SAFETY: `c_in` is valid for the duration of the FFI call.
    let owned = OwnedMwResult(unsafe { mw_ir_normalize_json(c_in.as_ptr()) });
    owned.into_string()
}

pub fn emit_latex(
    ir_json: &str,
    standalone: bool,
    include_scene_meta: bool,
) -> Result<String, CoreFfiError> {
    let c_in = CString::new(ir_json)?;
    // SAFETY: `c_in` is valid for the duration of the FFI call.
    let owned = OwnedMwResult(unsafe {
        mw_emit_latex(
            c_in.as_ptr(),
            i32::from(standalone),
            i32::from(include_scene_meta),
        )
    });
    owned.into_string()
}

pub fn emit_typst(
    ir_json: &str,
    standalone: bool,
    include_scene_meta: bool,
) -> Result<String, CoreFfiError> {
    let c_in = CString::new(ir_json)?;
    // SAFETY: `c_in` is valid for the duration of the FFI call.
    let owned = OwnedMwResult(unsafe {
        mw_emit_typst(
            c_in.as_ptr(),
            i32::from(standalone),
            i32::from(include_scene_meta),
        )
    });
    owned.into_string()
}

pub fn emit_ooxml_document_xml(
    ir_json: &str,
    include_scene_meta: bool,
) -> Result<String, CoreFfiError> {
    let c_in = CString::new(ir_json)?;
    // SAFETY: `c_in` is valid for the duration of the FFI call.
    let owned = OwnedMwResult(unsafe {
        mw_emit_ooxml_document_xml(c_in.as_ptr(), i32::from(include_scene_meta))
    });
    owned.into_string()
}

pub fn compute_word_count_json(ir_json: &str) -> Result<String, CoreFfiError> {
    let c_in = CString::new(ir_json)?;
    // SAFETY: `c_in` is valid for the duration of the FFI call.
    let owned = OwnedMwResult(unsafe { mw_compute_word_count_json(c_in.as_ptr()) });
    owned.into_string()
}
