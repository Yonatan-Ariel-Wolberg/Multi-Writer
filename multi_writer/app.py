"""
Multi-Writer — Desktop Studio GUI Application Entrypoint
==============================================================================
Module:       multi_writer.app
Layer:        Desktop UI — Studio Application Bootstrap
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (sys, os); LGPLv3 PySide6 via `multi_writer.ui.qt_compat`

Purpose:
    Bootstraps the Qt `QApplication`, registers application metadata and window
    icon, resolves an optional CLI project path argument, and launches the main
    `MultiWriterApp` window (`multi-writer` console entrypoint).

Security & Rootless Invariants:
    - Strictly LGPLv3 `PySide6`-first via `multi_writer.ui.qt_compat` with an
      actionable `ImportError` when no Qt runtime is installed.
    - Anchors `QSettings` under `MultiWriterStudio` / `Multi-Writer` in user
      space so HealthBeacon uninstallers can cleanly preserve or purge config.

Key Exports:
    - `main`
"""

import sys
import os
from .ui.qt_compat import QT_AVAILABLE, QtWidgets, QtGui
from .ui.main_window import MultiWriterApp
from .ui.theme import build_themed_app_icon

QApplication = QtWidgets.QApplication if (QT_AVAILABLE and QtWidgets is not None) else None
QIcon = QtGui.QIcon if (QT_AVAILABLE and QtGui is not None) else None


def main():
    if not QT_AVAILABLE or QApplication is None:
        raise ImportError(
            "Multi-Writer desktop GUI requires PySide6 (recommended, LGPLv3): "
            "install with `pip install PySide6 PySide6-Addons`."
        )
    app = QApplication(sys.argv)
    # Match QSettings organization/app names cleaned by uninstall scripts and setup.iss
    app.setApplicationName("Multi-Writer")
    app.setOrganizationName("MultiWriterStudio")

    themed_icon = build_themed_app_icon(mode="light")
    if themed_icon is not None:
        app.setWindowIcon(themed_icon)
    else:
        icon_path = os.path.join(os.path.dirname(__file__), "..", "icon.png")
        if os.path.exists(icon_path) and QIcon is not None:
            app.setWindowIcon(QIcon(icon_path))

    # Treat the first non-flag positional CLI argument as an initial project directory
    project_arg = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else None
    window = MultiWriterApp(project_path=project_arg)
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
