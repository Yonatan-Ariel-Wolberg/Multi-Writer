package org.multiwriter.studio.saf

import android.app.Activity
import android.content.Intent
import android.net.Uri
import androidx.activity.result.ActivityResult
import androidx.documentfile.provider.DocumentFile
import app.tauri.annotation.ActivityCallback
import app.tauri.annotation.Command
import app.tauri.annotation.InvokeArg
import app.tauri.annotation.TauriPlugin
import app.tauri.plugin.Invoke
import app.tauri.plugin.JSArray
import app.tauri.plugin.JSObject
import app.tauri.plugin.Plugin
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.nio.charset.StandardCharsets

/**
 * Thin Android Scoped Storage (SAF) host plugin for Multi-Writer NextGen (MIT).
 *
 * Java/Kotlin is strictly confined to this ~120-LOC Android platform adapter:
 *   - Persists Storage Access Framework (DocumentFile) tree & document URIs
 *   - Streams UTF-8 project/document payloads without legacy MANAGE_EXTERNAL_STORAGE
 *   - Zero business logic, zero rendering logic, zero Java on iOS/macOS/Windows/Linux/Web
 */

@InvokeArg
class PickDocumentArgs {
    var mimeTypes: Array<String> = arrayOf("application/json", "text/plain", "*/*")
}

@InvokeArg
class ReadUriArgs {
    var uri: String = ""
}

@InvokeArg
class WriteUriArgs {
    var uri: String = ""
    var content: String = ""
}

@InvokeArg
class ListTreeArgs {
    var treeUri: String = ""
}

@TauriPlugin
class MultiWriterSafPlugin(private val activity: Activity) : Plugin(activity) {

    @Command
    fun pickProjectFolder(invoke: Invoke) {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).apply {
            addFlags(
                Intent.FLAG_GRANT_READ_URI_PERMISSION or
                    Intent.FLAG_GRANT_WRITE_URI_PERMISSION or
                    Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION
            )
        }
        startActivityForResult(invoke, intent, "onFolderPicked")
    }

    @ActivityCallback
    private fun onFolderPicked(invoke: Invoke, result: ActivityResult) {
        val uri: Uri? = result.data?.data
        if (result.resultCode != Activity.RESULT_OK || uri == null) {
            invoke.reject("Folder selection cancelled")
            return
        }
        val flags = Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
        activity.contentResolver.takePersistableUriPermission(uri, flags)
        val docTree = DocumentFile.fromTreeUri(activity, uri)
        invoke.resolve(JSObject().apply {
            put("uri", uri.toString())
            put("displayName", docTree?.name ?: "MultiWriterProject")
        })
    }

    @Command
    fun pickDocument(invoke: Invoke) {
        val args = invoke.parseArgs(PickDocumentArgs::class.java)
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "*/*"
            putExtra(Intent.EXTRA_MIME_TYPES, args.mimeTypes)
            addFlags(
                Intent.FLAG_GRANT_READ_URI_PERMISSION or
                    Intent.FLAG_GRANT_WRITE_URI_PERMISSION or
                    Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION
            )
        }
        startActivityForResult(invoke, intent, "onDocumentPicked")
    }

    @ActivityCallback
    private fun onDocumentPicked(invoke: Invoke, result: ActivityResult) {
        val uri: Uri? = result.data?.data
        if (result.resultCode != Activity.RESULT_OK || uri == null) {
            invoke.reject("Document selection cancelled")
            return
        }
        val flags = Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
        runCatching { activity.contentResolver.takePersistableUriPermission(uri, flags) }
        val docFile = DocumentFile.fromSingleUri(activity, uri)
        invoke.resolve(JSObject().apply {
            put("uri", uri.toString())
            put("displayName", docFile?.name ?: "untitled")
            put("mimeType", docFile?.type ?: "application/octet-stream")
        })
    }

    @Command
    fun readTextUri(invoke: Invoke) {
        val args = invoke.parseArgs(ReadUriArgs::class.java)
        val uri = Uri.parse(args.uri)
        runCatching {
            activity.contentResolver.openInputStream(uri)?.use { stream ->
                BufferedReader(InputStreamReader(stream, StandardCharsets.UTF_8)).readText()
            } ?: error("Unable to open input stream for URI")
        }.onSuccess { text ->
            invoke.resolve(JSObject().apply { put("content", text) })
        }.onFailure { err ->
            invoke.reject("SAF read failed: ${err.message}")
        }
    }

    @Command
    fun writeTextUri(invoke: Invoke) {
        val args = invoke.parseArgs(WriteUriArgs::class.java)
        val uri = Uri.parse(args.uri)
        runCatching {
            activity.contentResolver.openOutputStream(uri, "wt")?.use { stream ->
                OutputStreamWriter(stream, StandardCharsets.UTF_8).use { writer ->
                    writer.write(args.content)
                    writer.flush()
                }
            } ?: error("Unable to open output stream for URI")
        }.onSuccess {
            invoke.resolve(JSObject().apply { put("ok", true) })
        }.onFailure { err ->
            invoke.reject("SAF write failed: ${err.message}")
        }
    }

    @Command
    fun listTreeChildren(invoke: Invoke) {
        val args = invoke.parseArgs(ListTreeArgs::class.java)
        val tree = DocumentFile.fromTreeUri(activity, Uri.parse(args.treeUri))
        if (tree == null || !tree.isDirectory) {
            invoke.reject("Invalid SAF directory URI")
            return
        }
        val items = JSArray()
        tree.listFiles().forEach { child ->
            items.put(JSObject().apply {
                put("name", child.name ?: "")
                put("uri", child.uri.toString())
                put("isDirectory", child.isDirectory)
                put("sizeBytes", child.length())
            })
        }
        invoke.resolve(JSObject().apply { put("entries", items) })
    }
}
