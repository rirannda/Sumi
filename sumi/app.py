import os
import multiprocessing
import sys


def main():
    multiprocessing.freeze_support()
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication
    from .style import STYLE
    from .window import Window

    if (sys.platform.startswith("linux") and not os.environ.get("WAYLAND_DISPLAY")
            and "fcitx" in os.environ.get("XMODIFIERS", "").lower()):
        os.environ.setdefault("QT_IM_MODULE", "fcitx")
    app = QApplication(sys.argv)
    app.setOrganizationName("Sumi")
    app.setApplicationName("Sumi")
    translator = QTranslator(app)
    if translator.load(QLocale("ja_JP"), "qtbase", "_", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(translator)
    app.setStyle("Fusion")
    available = set(QFontDatabase.families())
    for family in ("Yu Gothic UI", "Noto Sans CJK JP", "Meiryo"):
        if family in available:
            font = app.font()
            font.setFamily(family)
            font.setPointSize(10)
            app.setFont(font)
            break
    app.setStyleSheet(STYLE)
    window = Window(sys.argv[1] if len(sys.argv) > 1 else None)
    window.show()
    sys.exit(app.exec())
