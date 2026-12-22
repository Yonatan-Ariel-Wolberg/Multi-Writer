package org.multiwriter.studio.saf;

/**
 * Minimal Android NDK JNI bridge for libmultiwriter_core.so (MIT License).
 *
 * Scopes Java cleanly to the Android host layer only:
 *   - Loads the NDK-compiled C++20 core (arm64-v8a / x86_64 with 16 KB page alignment)
 *   - Exposes direct JNI calls for Android background workers / WorkManager sync
 *   - Primary UI calls continue through Tauri v2 Rust FFI to the same native core
 */
public final class NativeCoreBridge {
    private static volatile boolean libraryLoaded = false;

    static {
        try {
            System.loadLibrary("multiwriter_core");
            libraryLoaded = true;
        } catch (UnsatisfiedLinkError ignored) {
            // Allows JVM unit tests on desktop hosts where the Android .so is absent.
            libraryLoaded = false;
        }
    }

    private NativeCoreBridge() {
        // Static utility bridge only
    }

    public static boolean isNativeLibraryLoaded() {
        return libraryLoaded;
    }

    public static native String nativeCoreVersion();

    public static native int nativeCoreAbiVersion();

    public static native String nativeNormalizeIrJson(String irJson);

    public static native String nativeEmitTypst(
            String irJson,
            boolean standalone,
            boolean includeSceneMeta
    );

    public static native String nativeEmitOoxmlDocumentXml(
            String irJson,
            boolean includeSceneMeta
    );

    public static native String nativeComputeWordCountJson(String irJson);
}
