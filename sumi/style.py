STYLE = """
QMainWindow, QDialog, QWidget#base { background: #f8f8f3; color: #283e34; }
QWidget { color: #2c3d34; }
QWidget#top { background: #f7f8f2; border-bottom: 1px solid #cfd6cb; }
QLabel#brand { font: bold 24px Georgia, serif; color: #294b3d; }
QMenuBar { background: transparent; padding: 0; }
QMenuBar::item { padding: 6px 9px; border-radius: 4px; }
QMenuBar::item:selected, QMenu::item:selected { background: #dbe6da; color: #253e32; }
QMenu { background: #fffffb; border: 1px solid #bdc8bd; padding: 4px; }
QMenu::item { padding: 6px 24px; }
QWidget#tools { background: #fffefa; border-bottom: 1px solid #d4dacf; }
QToolButton { border: none; background: transparent; border-radius: 4px; padding: 6px; }
QToolButton:hover, QToolButton:checked { background: #dfe9de; }
QToolButton:pressed { background: #cadaca; }
QPushButton { background: #f4f7ef; border: 1px solid #b9c8b9; padding: 5px 11px; border-radius: 4px; }
QPushButton:hover { background: #e0eadc; }
QPushButton#export { background: #355b49; color: #fffef5; font-weight: 600; border: none; padding: 8px 15px; }
QPushButton#export:hover { background: #456e59; }
QLabel#sub { color: #657667; }
QLabel#section { font-weight: 600; color: #344e40; }
QWidget#side, QTreeView, QListWidget { background: #f0f3eb; border: 0; }
QTreeView, QListWidget { outline: none; selection-background-color: #d8e5d6; selection-color: #274735; }
QTreeView::item, QListWidget::item { min-height: 28px; padding: 0 2px; }
QTreeView::item:hover, QListWidget::item:hover { background: #e5ede1; }
QTreeView::item:selected, QListWidget::item:selected { background: #d5e4d3; color: #294b37; }
QWidget#paneHead { background: #f8f9f3; border-bottom: 1px solid #d2dbcf; }
QWidget#projectHead { background: #e6ece1; border-bottom: 1px solid #d2dbcf; }
QWidget#preview { background: #e1e6dc; }
QSplitter::handle { background: #cdd5c9; }
QPlainTextEdit, QTableWidget, QLineEdit, QComboBox, QSpinBox, QFontComboBox {
 background: #fffefa; color: #303e34; selection-background-color: #cdddca; selection-color: #23362b;
 border: 1px solid #c3cfc3; border-radius: 3px; padding: 3px; }
QPlainTextEdit#source { border: 0; border-radius: 0; padding: 0; }
QStatusBar { background: #e9eee4; color: #445d49; border-top: 1px solid #cad4c7; }
QStatusBar::item { border: none; }
QLabel#error { background: #f6e7de; color: #7d402d; padding: 8px; }
QFrame#divider { background: #d6ddd1; }
QToolTip { background: #fffef7; color: #294638; border: 1px solid #bdcbbb; padding: 4px; }
"""
