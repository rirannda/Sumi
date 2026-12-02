from PySide6.QtGui import QColor, QPalette

PAPERS = {"墨": "#19211f", "生成り": "#fffef9", "白": "#ffffff", "薄緑": "#f6faf0"}
CANVAS = "#101513"


def apply_theme(app):
    app.setStyle("Fusion")
    palette = QPalette()
    colors = {
        "Window": "#202925", "WindowText": "#e4eae4", "Base": "#19211f",
        "AlternateBase": "#28332d", "Text": "#e4eae4", "Button": "#303c35",
        "ButtonText": "#e4eae4", "Highlight": "#395d4e", "HighlightedText": "#f6fff6",
        "Light": "#596a5e", "Midlight": "#435347", "Mid": "#37463d", "Dark": CANVAS,
        "Shadow": "#0d120f", "PlaceholderText": "#99aa9d", "Link": "#9ed4bc",
        "ToolTipBase": "#303d36", "ToolTipText": "#eef4ee", "Accent": "#a3cfb1",
        "BrightText": "#ffffff",
    }
    for role, color in colors.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, QColor("#89968c"))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)


STYLE = """
QMainWindow, QDialog, QWidget#base { background: #202925; }
QWidget#top, QWidget#paneHead { background: #26312b; border-bottom: 1px solid #39473e; }
QLabel#brand { font: bold 24px Georgia, serif; color: #b7dfc4; }
QMenuBar { background: transparent; padding: 0; }
QMenuBar::item { padding: 6px 9px; border-radius: 4px; }
QMenuBar::item:selected, QMenu::item:selected { background: #395d4e; color: #f6fff6; }
QMenu { background: #29342e; border: 1px solid #526156; padding: 4px; }
QMenu::item { padding: 6px 24px; }
QWidget#tools { background: #202924; border-bottom: 1px solid #39473e; }
QToolButton { border: none; background: transparent; border-radius: 4px; padding: 6px; }
QToolButton:hover, QToolButton:checked, QPushButton:hover { background: #3b4c40; }
QToolButton:pressed, QPushButton:pressed { background: #485f50; }
QPushButton { background: #303c35; border: 1px solid #49594d; padding: 5px 11px; border-radius: 4px; }
QPushButton#export { background: #a2cdb1; color: #12251a; font-weight: 600; border: none; padding: 8px 15px; }
QPushButton#export:hover { background: #b4ddc1; }
QLabel#sub { color: #adbcaf; }
QLabel#section { font-weight: 600; color: #dbe8dc; }
QWidget#side, QTreeView, QListWidget { background: #1d2521; border: 0; }
QTreeView, QListWidget { outline: none; }
QTreeView::item, QListWidget::item { min-height: 28px; padding: 0 2px; }
QTreeView::item:hover, QListWidget::item:hover { background: #2c3b31; }
QTreeView::item:selected, QListWidget::item:selected { background: #395d4e; color: #f6fff6; }
QWidget#projectHead { background: #29362e; border-bottom: 1px solid #39473e; }
QWidget#preview { background: #101513; }
QSplitter::handle, QFrame#divider { background: #3a473e; }
QPlainTextEdit, QTableWidget, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
 background: #19211f; color: #e4eae4; selection-background-color: #395d4e; selection-color: #f6fff6;
 border: 1px solid #49594d; border-radius: 3px; padding: 3px; }
QPlainTextEdit#source { border: 0; border-radius: 0; padding: 0; }
QPlainTextEdit#error { background: #332722; color: #f0c4af; }
QStatusBar { background: #25312a; color: #c7d8c9; border-top: 1px solid #39473e; }
QStatusBar::item { border: none; }
QToolTip { background: #303d36; color: #eef4ee; border: 1px solid #536458; padding: 4px; }
"""
