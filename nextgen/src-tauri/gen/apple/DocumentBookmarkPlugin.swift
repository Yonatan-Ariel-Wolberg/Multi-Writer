import Foundation
import UIKit
import UniformTypeIdentifiers

/// Thin iOS / iPadOS platform bridge for Multi-Writer NextGen (MIT License).
///
/// Architectural guarantees for Apple App Store Guideline 2.5.2 compliance:
///   - ZERO JVM, ZERO dynamic JIT, ZERO fork/exec subprocesses
///   - 100% static C-ABI link against `multiwriter_core.xcframework` (MIT C++20)
///   - Persistent security-scoped bookmarks via `UIDocumentPickerViewController`
///     so iPadOS Split View / Stage Manager / Files.app folders remain accessible

// C-ABI declarations bridged via Objective-C / Swift bridging header (`multiwriter_core.h`)
@_silgen_name("mw_core_version")
private func mw_core_version() -> UnsafePointer<CChar>

@_silgen_name("mw_core_abi_version")
private func mw_core_abi_version() -> UInt32

@_silgen_name("mw_emit_typst")
private func mw_emit_typst(
    _ irJson: UnsafePointer<CChar>,
    _ standalone: Int32,
    _ includeSceneMeta: Int32
) -> MwStringResultC

@_silgen_name("mw_emit_ooxml_document_xml")
private func mw_emit_ooxml_document_xml(
    _ irJson: UnsafePointer<CChar>,
    _ includeSceneMeta: Int32
) -> MwStringResultC

@_silgen_name("mw_free_result")
private func mw_free_result(_ result: UnsafeMutablePointer<MwStringResultC>)

public struct MwStringResultC {
    public var status_code: Int32
    public var data: UnsafeMutablePointer<CChar>?
    public var length: Int
    public var error_message: UnsafeMutablePointer<CChar>?
}

public enum MultiWriterCoreError: Error, LocalizedError {
    case abiMismatch(expected: UInt32, actual: UInt32)
    case coreFailure(code: Int32, message: String)
    case securityScopedAccessDenied

    public var errorDescription: String? {
        switch self {
        case let .abiMismatch(expected, actual):
            return "multiwriter_core ABI mismatch: expected \(expected), found \(actual)"
        case let .coreFailure(code, message):
            return "multiwriter_core failed (\(code)): \(message)"
        case .securityScopedAccessDenied:
            return "iOS denied security-scoped access to the selected folder/document"
        }
    }
}

/// Safe Swift wrapper directly invoking the statically linked C++20 XCFramework.
public final class MultiWriterNativeCore {
    public static let expectedAbiVersion: UInt32 = 1

    public static func version() -> String {
        String(cString: mw_core_version())
    }

    public static func verifyAbi() throws {
        let actual = mw_core_abi_version()
        guard actual == expectedAbiVersion else {
            throw MultiWriterCoreError.abiMismatch(expected: expectedAbiVersion, actual: actual)
        }
    }

    public static func emitTypst(
        irJson: String,
        standalone: Bool = true,
        includeSceneMeta: Bool = false
    ) throws -> String {
        var result = irJson.withCString { cStr in
            mw_emit_typst(cStr, standalone ? 1 : 0, includeSceneMeta ? 1 : 0)
        }
        defer { mw_free_result(&result) }
        return try unwrap(result)
    }

    public static func emitOoxml(irJson: String, includeSceneMeta: Bool = false) throws -> String {
        var result = irJson.withCString { cStr in
            mw_emit_ooxml_document_xml(cStr, includeSceneMeta ? 1 : 0)
        }
        defer { mw_free_result(&result) }
        return try unwrap(result)
    }

    private static func unwrap(_ result: MwStringResultC) throws -> String {
        if result.status_code != 0 {
            let msg = result.error_message.map { String(cString: $0) } ?? "Unknown error"
            throw MultiWriterCoreError.coreFailure(code: result.status_code, message: msg)
        }
        guard let ptr = result.data else { return "" }
        return String(cString: ptr)
    }
}

/// Manages iOS / iPadOS Files.app folder & document security-scoped bookmarks.
public final class DocumentBookmarkPlugin: NSObject, UIDocumentPickerDelegate {
    private let defaultsKey = "org.multiwriter.studio.securityBookmarks"
    private var completion: ((Result<URL, Error>) -> Void)?

    public func presentProjectPicker(
        from presenter: UIViewController,
        allowFolders: Bool = true,
        completion: @escaping (Result<URL, Error>) -> Void
    ) {
        self.completion = completion
        let types: [UTType] = allowFolders
            ? [.folder, .json, .plainText]
            : [.json, .plainText]
        let picker = UIDocumentPickerViewController(forOpeningContentTypes: types, asCopy: false)
        picker.delegate = self
        picker.allowsMultipleSelection = false
        presenter.present(picker, animated: true)
    }

    public func saveBookmark(for url: URL, id: String) throws {
        guard url.startAccessingSecurityScopedResource() else {
            throw MultiWriterCoreError.securityScopedAccessDenied
        }
        defer { url.stopAccessingSecurityScopedResource() }

        let bookmarkData = try url.bookmarkData(
            options: .minimalBookmark,
            includingResourceValuesForKeys: nil,
            relativeTo: nil
        )
        var store = UserDefaults.standard.dictionary(forKey: defaultsKey) as? [String: Data] ?? [:]
        store[id] = bookmarkData
        UserDefaults.standard.set(store, forKey: defaultsKey)
    }

    public func withSecurityScopedUrl<T>(bookmarkId: String, body: (URL) throws -> T) throws -> T {
        let store = UserDefaults.standard.dictionary(forKey: defaultsKey) as? [String: Data] ?? [:]
        guard let data = store[bookmarkId] else {
            throw MultiWriterCoreError.securityScopedAccessDenied
        }
        var isStale = false
        let url = try URL(
            resolvingBookmarkData: data,
            options: [],
            relativeTo: nil,
            bookmarkDataIsStale: &isStale
        )
        guard url.startAccessingSecurityScopedResource() else {
            throw MultiWriterCoreError.securityScopedAccessDenied
        }
        defer { url.stopAccessingSecurityScopedResource() }
        if isStale {
            try? saveBookmark(for: url, id: bookmarkId)
        }
        return try body(url)
    }

    public func documentPicker(
        _ controller: UIDocumentPickerViewController,
        didPickDocumentsAt urls: [URL]
    ) {
        guard let first = urls.first else { return }
        completion?(.success(first))
        completion = nil
    }

    public func documentPickerWasCancelled(_ controller: UIDocumentPickerViewController) {
        completion?(.failure(MultiWriterCoreError.securityScopedAccessDenied))
        completion = nil
    }
}
