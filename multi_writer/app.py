"""
Application Entry Point for Multi-Writer.
"""

import sys
import os
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QIcon
from .ui.main_window import MultiWriterApp


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Multi-Writer")
    app.setOrganizationName("MultiWriterStudio")

    icon_path = os.path.join(os.path.dirname(__file__), "..", "icon.png")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    project_arg = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else None
    window = MultiWriterApp(project_path=project_arg)
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
