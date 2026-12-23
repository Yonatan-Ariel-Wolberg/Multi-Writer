"""
Multi-Writer — User-Space OS File Association Payload Generators
======================================================================
Module:       multi_writer.core.file_associations
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (os, xml.sax.saxutils, dataclasses, subprocess,
              shutil); multi_writer.core.{logging_utils,recovery}

Purpose:
    Generates standards-compliant, zero-root / zero-sudo user-space file
    association registration payloads for Multi-Writer's five native document
    and studio formats (`.mwp`, `.tex`, `.docx`, `.ipynb`, `.scriv`):
      1. Linux XDG Desktop Entry (`~/.local/share/applications/multi-writer.desktop`)
         and Freedesktop shared-mime-info XML
         (`~/.local/share/mime/packages/multi-writer-mime.xml`).
      2. macOS `Info.plist` `CFBundleDocumentTypes` + `UTExportedTypeDeclarations`
         XML snippet (parseable by `plistlib.loads` and `xml.etree.ElementTree`).
      3. Windows user-space `HKCU\\Software\\Classes` `.reg` script (strictly
         per-user `HKEY_CURRENT_USER`, zero `HKEY_LOCAL_MACHINE` / UAC elevation).

Key Invariants & Design Notes:
    - Zero root privileges, zero `sudo`, zero writes outside explicit user-space
      or caller-specified directories.
    - All generated XML and `.reg` outputs escape special characters cleanly.
    - Zero silent `except ...: pass` handlers anywhere in this module.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as _xml_escape

from .logging_utils import get_logger, log_suppressed
from .recovery import atomic_write

_logger = get_logger("core.file_associations")


@dataclass(frozen=True)
class FileTypeSpec:
    """Declarative specification for a Multi-Writer supported file extension."""

    extension: str       # e.g. ".mwp"
    ext_bare: str        # e.g. "mwp"
    mime_type: str       # e.g. "application/x-multi-writer-project"
    uti: str             # macOS Uniform Type Identifier
    prog_id: str         # Windows HKCU ProgID
    description: str     # Human-readable type name
    macos_rank: str      # "Owner" | "Alternate"
    is_package: bool = False  # True for bundle directories like .scriv


SUPPORTED_FILE_TYPES: Tuple[FileTypeSpec, ...] = (
    FileTypeSpec(
        extension=".mwp",
        ext_bare="mwp",
        mime_type="application/x-multi-writer-project",
        uti="org.multiwriter.project",
        prog_id="MultiWriter.Project",
        description="Multi-Writer Manuscript Project",
        macos_rank="Owner",
        is_package=False,
    ),
    FileTypeSpec(
        extension=".tex",
        ext_bare="tex",
        mime_type="text/x-tex",
        uti="org.tug.tex",
        prog_id="MultiWriter.LaTeXDocument",
        description="LaTeX Manuscript Document",
        macos_rank="Alternate",
        is_package=False,
    ),
    FileTypeSpec(
        extension=".docx",
        ext_bare="docx",
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        uti="org.openxmlformats.wordprocessingml.document",
        prog_id="MultiWriter.WordDocument",
        description="Microsoft Word OpenXML Document",
        macos_rank="Alternate",
        is_package=False,
    ),
    FileTypeSpec(
        extension=".ipynb",
        ext_bare="ipynb",
        mime_type="application/x-ipynb+json",
        uti="org.jupyter.ipynb",
        prog_id="MultiWriter.JupyterNotebook",
        description="Jupyter Computational Notebook",
        macos_rank="Alternate",
        is_package=False,
    ),
    FileTypeSpec(
        extension=".scriv",
        ext_bare="scriv",
        mime_type="application/x-scrivener-project",
        uti="com.literatureandlatte.scrivener3.scriv",
        prog_id="MultiWriter.ScrivenerProject",
        description="Scrivener Project Bundle",
        macos_rank="Alternate",
        is_package=True,
    ),
)


def _sanitize_desktop_value(value: str) -> str:
    """Strip newlines/control characters from XDG `.desktop` field values."""
    return "".join(ch for ch in str(value or "") if ord(ch) >= 32 and ch != "\x7f").strip()


def _escape_reg_string(value: str) -> str:
    """Escape backslashes and double quotes for Windows `.reg` Version 5.00 strings."""
    return str(value or "").replace("\\", "\\\\").replace('"', '\\"')


# ==============================================================================
# 1. Linux XDG (.desktop + shared-mime-info XML)
# ==============================================================================


def get_linux_xdg_target_paths(home_dir: Optional[str] = None) -> Dict[str, str]:
    """Return user-space XDG paths under `~/.local/share/` (zero root required)."""
    home = os.path.abspath(os.path.expanduser(home_dir or "~"))
    return {
        "desktop_file": os.path.join(home, ".local", "share", "applications", "multi-writer.desktop"),
        "mime_xml_file": os.path.join(home, ".local", "share", "mime", "packages", "multi-writer-mime.xml"),
    }


def generate_linux_desktop_entry(
    executable: str = "multi-writer",
    *,
    app_name: str = "Multi-Writer",
    icon: str = "multi-writer",
    comment: str = "Offline Academic, Literary, LaTeX, Word, Slide & Notebook Writing Studio",
) -> str:
    """Generate a Freedesktop XDG `.desktop` launcher registering all 5 MIME types."""
    exe_clean = _sanitize_desktop_value(executable) or "multi-writer"
    if " " in exe_clean and not (exe_clean.startswith('"') and exe_clean.endswith('"')):
        exe_clean = f'"{exe_clean}"'
    mime_list = ";".join(spec.mime_type for spec in SUPPORTED_FILE_TYPES) + ";"
    lines = [
        "[Desktop Entry]",
        "Version=1.0",
        "Type=Application",
        f"Name={_sanitize_desktop_value(app_name) or 'Multi-Writer'}",
        f"GenericName=Writing & Publishing Studio",
        f"Comment={_sanitize_desktop_value(comment)}",
        f"Exec={exe_clean} %F",
        f"Icon={_sanitize_desktop_value(icon) or 'multi-writer'}",
        "Terminal=false",
        "StartupNotify=true",
        "Categories=Office;WordProcessor;Science;Education;TextEditor;",
        f"MimeType={mime_list}",
    ]
    return "\n".join(lines) + "\n"


def generate_linux_mime_xml() -> str:
    """Generate Freedesktop `shared-mime-info` XML for `.mwp`, `.tex`, `.docx`, `.ipynb`, `.scriv`."""
    lines: List[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">',
    ]
    for spec in SUPPORTED_FILE_TYPES:
        lines.append(f'  <mime-type type="{_xml_escape(spec.mime_type)}">')
        lines.append(f"    <comment>{_xml_escape(spec.description)}</comment>")
        if spec.ext_bare == "mwp":
            lines.append('    <sub-class-of type="application/json"/>')
        elif spec.ext_bare == "ipynb":
            lines.append('    <sub-class-of type="application/json"/>')
        elif spec.ext_bare == "tex":
            lines.append('    <sub-class-of type="text/plain"/>')
        elif spec.ext_bare == "docx":
            lines.append('    <sub-class-of type="application/zip"/>')
        elif spec.ext_bare == "scriv":
            lines.append('    <sub-class-of type="inode/directory"/>')
        lines.append(f'    <glob pattern="*{_xml_escape(spec.extension)}"/>')
        lines.append("  </mime-type>")
    lines.append("</mime-info>")
    return "\n".join(lines) + "\n"


def write_linux_xdg_associations(
    home_dir: Optional[str] = None,
    *,
    executable: str = "multi-writer",
    app_name: str = "Multi-Writer",
    icon: str = "multi-writer",
    run_update_commands: bool = False,
) -> Dict[str, str]:
    """Atomically install user-space XDG `.desktop` and MIME XML under `~/.local/share/`."""
    targets = get_linux_xdg_target_paths(home_dir)
    desktop_text = generate_linux_desktop_entry(executable=executable, app_name=app_name, icon=icon)
    mime_xml = generate_linux_mime_xml()
    atomic_write(targets["desktop_file"], desktop_text)
    atomic_write(targets["mime_xml_file"], mime_xml)

    if run_update_commands:
        mime_root = os.path.dirname(os.path.dirname(targets["mime_xml_file"]))
        apps_dir = os.path.dirname(targets["desktop_file"])
        for binary, argv in (
            ("update-mime-database", ["update-mime-database", mime_root]),
            ("update-desktop-database", ["update-desktop-database", apps_dir]),
        ):
            resolved = shutil.which(binary)
            if resolved:
                try:
                    subprocess.run(
                        [resolved] + argv[1:],
                        check=False,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=15,
                    )
                except Exception as exc:
                    log_suppressed(_logger, f"Optional XDG cache refresh failed for {binary}", exc)

    return targets


# ==============================================================================
# 2. macOS Info.plist CFBundleDocumentTypes XML Snippet
# ==============================================================================


def generate_macos_info_plist_snippet(
    *,
    app_name: str = "Multi-Writer",
    bundle_id: str = "org.multiwriter.studio",
    icon_file: str = "MultiWriter.icns",
) -> str:
    """
    Generate a valid macOS Property List (`Info.plist`) XML snippet declaring
    `CFBundleDocumentTypes` and `UTExportedTypeDeclarations` for all 5 formats.
    """
    lines: List[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">',
        '<plist version="1.0">',
        "<dict>",
        "  <key>CFBundleName</key>",
        f"  <string>{_xml_escape(app_name)}</string>",
        "  <key>CFBundleIdentifier</key>",
        f"  <string>{_xml_escape(bundle_id)}</string>",
        "  <key>CFBundleDocumentTypes</key>",
        "  <array>",
    ]
    for spec in SUPPORTED_FILE_TYPES:
        lines.extend([
            "    <dict>",
            "      <key>CFBundleTypeName</key>",
            f"      <string>{_xml_escape(spec.description)}</string>",
            "      <key>CFBundleTypeRole</key>",
            "      <string>Editor</string>",
            "      <key>LSHandlerRank</key>",
            f"      <string>{_xml_escape(spec.macos_rank)}</string>",
            "      <key>CFBundleTypeIconFile</key>",
            f"      <string>{_xml_escape(icon_file)}</string>",
            "      <key>CFBundleTypeExtensions</key>",
            "      <array>",
            f"        <string>{_xml_escape(spec.ext_bare)}</string>",
            "      </array>",
            "      <key>LSItemContentTypes</key>",
            "      <array>",
            f"        <string>{_xml_escape(spec.uti)}</string>",
            "      </array>",
        ])
        if spec.is_package:
            lines.extend([
                "      <key>LSTypeIsPackage</key>",
                "      <true/>",
            ])
        lines.append("    </dict>")

    mwp_spec = SUPPORTED_FILE_TYPES[0]
    lines.extend([
        "  </array>",
        "  <key>UTExportedTypeDeclarations</key>",
        "  <array>",
        "    <dict>",
        "      <key>UTTypeIdentifier</key>",
        f"      <string>{_xml_escape(mwp_spec.uti)}</string>",
        "      <key>UTTypeDescription</key>",
        f"      <string>{_xml_escape(mwp_spec.description)}</string>",
        "      <key>UTTypeConformsTo</key>",
        "      <array>",
        "        <string>public.json</string>",
        "        <string>public.data</string>",
        "      </array>",
        "      <key>UTTypeTagSpecification</key>",
        "      <dict>",
        "        <key>public.filename-extension</key>",
        "        <array>",
        f"          <string>{_xml_escape(mwp_spec.ext_bare)}</string>",
        "        </array>",
        "        <key>public.mime-type</key>",
        f"        <string>{_xml_escape(mwp_spec.mime_type)}</string>",
        "      </dict>",
        "    </dict>",
        "  </array>",
        "</dict>",
        "</plist>",
    ])
    return "\n".join(lines) + "\n"


# ==============================================================================
# 3. Windows User-Space HKCU\Software\Classes .reg Script (Zero Admin / Zero HKLM)
# ==============================================================================


def generate_windows_reg_script(
    executable: str = r"%LOCALAPPDATA%\Multi-Writer\Multi-Writer.exe",
    *,
    app_name: str = "Multi-Writer",
) -> str:
    """
    Generate a Windows Registry Editor Version 5.00 script strictly scoped to
    `HKEY_CURRENT_USER\\Software\\Classes` (zero admin/UAC or HKLM writes).
    """
    exe_esc = _escape_reg_string(executable)
    app_esc = _escape_reg_string(app_name)
    cmd_value = f'\\"{exe_esc}\\" \\"%1\\"'

    lines: List[str] = [
        "Windows Registry Editor Version 5.00",
        "",
        f"; {app_name} user-space file associations (HKCU only — no administrator privileges required)",
        "",
    ]

    for spec in SUPPORTED_FILE_TYPES:
        desc_esc = _escape_reg_string(spec.description)
        mime_esc = _escape_reg_string(spec.mime_type)
        # Extension -> OpenWithProgids (and default ProgID for native .mwp)
        lines.append(f"[HKEY_CURRENT_USER\\Software\\Classes\\{spec.extension}]")
        if spec.ext_bare == "mwp":
            lines.append(f'@="{spec.prog_id}"')
        lines.append(f'"Content Type"="{mime_esc}"')
        lines.append("")
        lines.append(f"[HKEY_CURRENT_USER\\Software\\Classes\\{spec.extension}\\OpenWithProgids]")
        lines.append(f'"{spec.prog_id}"=""')
        lines.append("")
        # ProgID handler definition
        lines.append(f"[HKEY_CURRENT_USER\\Software\\Classes\\{spec.prog_id}]")
        lines.append(f'@="{desc_esc}"')
        lines.append(f'"FriendlyTypeName"="{desc_esc} ({app_esc})"')
        lines.append("")
        lines.append(f"[HKEY_CURRENT_USER\\Software\\Classes\\{spec.prog_id}\\DefaultIcon]")
        lines.append(f'@="{exe_esc},0"')
        lines.append("")
        lines.append(f"[HKEY_CURRENT_USER\\Software\\Classes\\{spec.prog_id}\\shell\\open]")
        lines.append(f'@="Open with {app_esc}"')
        lines.append("")
        lines.append(f"[HKEY_CURRENT_USER\\Software\\Classes\\{spec.prog_id}\\shell\\open\\command]")
        lines.append(f'@="{cmd_value}"')
        lines.append("")

    return "\r\n".join(lines)


# ==============================================================================
# 4. Unified Payload Bundle Export
# ==============================================================================


def generate_all_association_payloads(
    *,
    linux_executable: str = "multi-writer",
    windows_executable: str = r"%LOCALAPPDATA%\Multi-Writer\Multi-Writer.exe",
    app_name: str = "Multi-Writer",
) -> Dict[str, str]:
    """Generate all user-space OS file association payloads as an in-memory dictionary."""
    return {
        "linux_desktop": generate_linux_desktop_entry(executable=linux_executable, app_name=app_name),
        "linux_mime_xml": generate_linux_mime_xml(),
        "macos_info_plist": generate_macos_info_plist_snippet(app_name=app_name),
        "windows_reg": generate_windows_reg_script(executable=windows_executable, app_name=app_name),
    }


def export_association_bundle(
    output_dir: str,
    *,
    linux_executable: str = "multi-writer",
    windows_executable: str = r"%LOCALAPPDATA%\Multi-Writer\Multi-Writer.exe",
    app_name: str = "Multi-Writer",
) -> Dict[str, str]:
    """Write all 4 OS file association artifacts atomically into `output_dir`."""
    payloads = generate_all_association_payloads(
        linux_executable=linux_executable,
        windows_executable=windows_executable,
        app_name=app_name,
    )
    os.makedirs(output_dir, exist_ok=True)
    file_map = {
        "linux_desktop": os.path.join(output_dir, "multi-writer.desktop"),
        "linux_mime_xml": os.path.join(output_dir, "multi-writer-mime.xml"),
        "macos_info_plist": os.path.join(output_dir, "Info.plist.associations.xml"),
        "windows_reg": os.path.join(output_dir, "multi-writer-hkcu-associations.reg"),
    }
    for key, dest_path in file_map.items():
        atomic_write(dest_path, payloads[key])
    return file_map


__all__ = [
    "FileTypeSpec",
    "SUPPORTED_FILE_TYPES",
    "get_linux_xdg_target_paths",
    "generate_linux_desktop_entry",
    "generate_linux_mime_xml",
    "write_linux_xdg_associations",
    "generate_macos_info_plist_snippet",
    "generate_windows_reg_script",
    "generate_all_association_payloads",
    "export_association_bundle",
]
