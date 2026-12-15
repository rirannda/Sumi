import os

from PySide6.QtGui import QColor, QFont, QPalette

PAPERS = {"墨": "#131816", "生成り": "#fffef9", "白": "#ffffff", "薄緑": "#f6faf0"}

DEFAULT_THEME = "墨 (Zen)"

DEFAULT_EDITOR_FONT = "Consolas" if os.name == "nt" else "DejaVu Sans Mono"
DEFAULT_EDITOR_FALLBACKS = (
    "BIZ UDGothic, Yu Gothic UI, Meiryo"
    if os.name == "nt"
    else "Noto Sans Mono CJK JP, Noto Sans CJK JP"
)
DEFAULT_UI_FONT = "Yu Gothic UI" if os.name == "nt" else "Noto Sans CJK JP"
DEFAULT_UI_FALLBACKS = (
    "Meiryo, Segoe UI"
    if os.name == "nt"
    else "DejaVu Sans, Sans Serif"
)


def parse_font_families(primary: str = "", fallbacks: str | list[str] | tuple[str, ...] = "") -> list[str]:
    """Parse primary font and fallbacks into an ordered deduplicated family list."""
    raw: list[str] = []
    if isinstance(primary, str):
        raw.extend(part.strip() for part in primary.split(","))
    if isinstance(fallbacks, str):
        raw.extend(part.strip() for part in fallbacks.split(","))
    elif isinstance(fallbacks, (list, tuple)):
        for item in fallbacks:
            if isinstance(item, str):
                raw.extend(part.strip() for part in item.split(","))
    seen: set[str] = set()
    result: list[str] = []
    for name in raw:
        if name and name not in seen:
            seen.add(name)
            result.append(name)
    return result


def format_font_list(families: list[str] | tuple[str, ...]) -> str:
    return ", ".join(parse_font_families("", list(families)))


def make_font(primary: str, fallbacks: str | list[str], size: int) -> QFont:
    font = QFont()
    families = parse_font_families(primary, fallbacks)
    if families:
        font.setFamilies(families)
    font.setPointSize(int(size))
    return font


THEMES = {
    "墨 (Zen)": {
        "dark": True,
        "window": "#171d1b",
        "surface": "#1b221f",
        "side": "#141917",
        "base": "#131816",
        "alt": "#1e2623",
        "canvas": "#0e1210",
        "border": "#242e2a",
        "input_border": "#2d3934",
        "button": "#1f2824",
        "hover": "#26322d",
        "pressed": "#2f3e37",
        "accent": "#8fbc9f",
        "accent_hover": "#a1ccb0",
        "accent_text": "#0f1c15",
        "highlight": "#2d4b3f",
        "highlight_text": "#eef7f1",
        "text": "#dde5df",
        "sub": "#86968c",
        "disabled": "#606e66",
        "section": "#cfdcd3",
        "brand": "#a8ceb6",
        "error_bg": "#2b1f1c",
        "error_fg": "#eab9a3",
        "tooltip_bg": "#222b27",
        "tooltip_fg": "#e6eee8",
        "gutter_active": "#9ec7ad",
        "gutter_text": "#65756c",
        "guide": "#26332d",
        "scroll_thumb": "#2c3833",
        "scroll_hover": "#3c4d46",
    },
    "深苔 (Classic)": {
        "dark": True,
        "window": "#202925",
        "surface": "#26312b",
        "side": "#1d2521",
        "base": "#19211f",
        "alt": "#28332d",
        "canvas": "#101513",
        "border": "#34423a",
        "input_border": "#425247",
        "button": "#2c3831",
        "hover": "#37473d",
        "pressed": "#44584b",
        "accent": "#a2cdb1",
        "accent_hover": "#b4ddc1",
        "accent_text": "#12251a",
        "highlight": "#395d4e",
        "highlight_text": "#f6fff6",
        "text": "#e4eae4",
        "sub": "#9fb0a3",
        "disabled": "#7c8a80",
        "section": "#dbe8dc",
        "brand": "#b7dfc4",
        "error_bg": "#332722",
        "error_fg": "#f0c4af",
        "tooltip_bg": "#303d36",
        "tooltip_fg": "#eef4ee",
        "gutter_active": "#b6dfc4",
        "gutter_text": "#85968b",
        "guide": "#3b4c42",
        "scroll_thumb": "#394840",
        "scroll_hover": "#4b5e54",
    },
    "藍墨 (Indigo)": {
        "dark": True,
        "window": "#151921",
        "surface": "#1a202a",
        "side": "#12161d",
        "base": "#11151c",
        "alt": "#1e2531",
        "canvas": "#0c0f14",
        "border": "#232b38",
        "input_border": "#2d3747",
        "button": "#1e2530",
        "hover": "#26303f",
        "pressed": "#303c4f",
        "accent": "#8fb4d4",
        "accent_hover": "#a3c4e0",
        "accent_text": "#0f1722",
        "highlight": "#2d445c",
        "highlight_text": "#eef5fc",
        "text": "#dce2ec",
        "sub": "#8692a5",
        "disabled": "#5f6a7c",
        "section": "#cfd8e6",
        "brand": "#a8c7e2",
        "error_bg": "#2c1e22",
        "error_fg": "#efb4bc",
        "tooltip_bg": "#212835",
        "tooltip_fg": "#e6ecf5",
        "gutter_active": "#9ec0de",
        "gutter_text": "#637085",
        "guide": "#242e3d",
        "scroll_thumb": "#2a3445",
        "scroll_hover": "#3a475e",
    },
    "和紙 (Light)": {
        "dark": False,
        "window": "#f3f0e8",
        "surface": "#ece8de",
        "side": "#e8e3d8",
        "base": "#faf8f2",
        "alt": "#ebe6db",
        "canvas": "#dfd9cc",
        "border": "#d6cfc0",
        "input_border": "#c9c1b0",
        "button": "#e5e0d4",
        "hover": "#dbd5c7",
        "pressed": "#cfc8b8",
        "accent": "#3b6956",
        "accent_hover": "#487c67",
        "accent_text": "#f8fbf9",
        "highlight": "#cde0d5",
        "highlight_text": "#1b2b23",
        "text": "#2a322d",
        "sub": "#6b766e",
        "disabled": "#9aa39c",
        "section": "#2c3831",
        "brand": "#2f5746",
        "error_bg": "#f5e3de",
        "error_fg": "#8a3827",
        "tooltip_bg": "#2c3430",
        "tooltip_fg": "#f3f6f4",
        "gutter_active": "#3b6956",
        "gutter_text": "#8d968f",
        "guide": "#ded8ca",
        "scroll_thumb": "#cbc4b5",
        "scroll_hover": "#b6ae9d",
    },
}

CANVAS = THEMES[DEFAULT_THEME]["canvas"]


def get_theme(name: str | None = None) -> dict:
    return THEMES.get(name or DEFAULT_THEME, THEMES[DEFAULT_THEME])


def build_stylesheet(t: dict) -> str:
    return f"""
QMainWindow, QDialog, QWidget#base {{ background: {t['window']}; }}
QMainWindow::separator {{ background: {t['border']}; width: 2px; height: 2px; }}
QMainWindow::separator:hover {{ background: {t['accent']}; }}
QWidget#top, QWidget#paneHead, QWidget#findBar {{ background: {t['surface']}; border-bottom: 1px solid {t['border']}; }}
QWidget#zenBar {{ background: {t['window']}; border-bottom: 1px solid {t['border']}; }}
QLabel#brand {{ font: 600 18px Georgia, serif; color: {t['brand']}; letter-spacing: 0.5px; }}
QMenuBar {{ background: transparent; padding: 0; color: {t['text']}; }}
QMenuBar::item {{ padding: 4px 8px; border-radius: 4px; color: {t['text']}; }}
QMenuBar::item:selected, QMenu::item:selected {{ background: {t['highlight']}; color: {t['highlight_text']}; }}
QMenu {{ background: {t['surface']}; border: 1px solid {t['border']}; padding: 4px; color: {t['text']}; }}
QMenu::item {{ padding: 6px 22px; border-radius: 3px; }}
QMenu::separator {{ height: 1px; background: {t['border']}; margin: 4px 8px; }}
QToolButton {{ border: none; background: transparent; border-radius: 4px; padding: 5px 6px; color: {t['text']}; }}
QToolButton:hover {{ background: {t['hover']}; }}
QToolButton:checked {{ background: {t['highlight']}; color: {t['highlight_text']}; }}
QToolButton:pressed {{ background: {t['pressed']}; }}
QPushButton {{ background: {t['button']}; border: 1px solid {t['border']}; padding: 5px 12px; border-radius: 4px; color: {t['text']}; }}
QPushButton:hover {{ background: {t['hover']}; border-color: {t['input_border']}; }}
QPushButton:pressed {{ background: {t['pressed']}; }}
QPushButton#export {{ background: {t['accent']}; color: {t['accent_text']}; font-weight: 600; border: none; padding: 5px 13px; border-radius: 4px; }}
QPushButton#export:hover {{ background: {t['accent_hover']}; }}
QPushButton#ghost {{ background: transparent; border: none; color: {t['sub']}; padding: 4px 8px; border-radius: 4px; }}
QPushButton#ghost:hover {{ background: {t['hover']}; color: {t['text']}; }}
QLabel#sub {{ color: {t['sub']}; }}
QLabel#section {{ font-weight: 600; color: {t['section']}; }}
QLabel#errorLabel {{ color: {t['error_fg']}; }}
QDockWidget {{ color: {t['section']}; }}
QDockWidget::title {{
 background: {t['surface']}; color: {t['section']}; padding: 5px 10px;
 border-bottom: 1px solid {t['border']}; font-weight: 600; text-align: left; }}
QDockWidget::close-button, QDockWidget::float-button {{
 border: none; background: transparent; border-radius: 3px; padding: 2px; }}
QDockWidget::close-button:hover, QDockWidget::float-button:hover {{ background: {t['hover']}; }}
QTabBar {{ background: {t['surface']}; }}
QTabBar::tab {{
 background: {t['side']}; color: {t['sub']}; padding: 6px 12px; margin-right: 1px;
 border: none; border-bottom: 2px solid transparent; }}
QTabBar::tab:hover {{ background: {t['hover']}; color: {t['text']}; }}
QTabBar::tab:selected {{
 background: {t['surface']}; color: {t['section']}; font-weight: 600;
 border-bottom: 2px solid {t['accent']}; }}
QTabWidget#referenceTabs::pane {{ border: none; background: {t['canvas']}; }}
QWidget#side, QTreeView, QListWidget {{ background: {t['side']}; border: 0; color: {t['text']}; }}
QTreeView, QListWidget {{ outline: none; }}
QTreeView::item, QListWidget::item {{ min-height: 27px; padding: 1px 4px; border-radius: 3px; }}
QTreeView::item:hover, QListWidget::item:hover {{ background: {t['hover']}; }}
QTreeView::item:selected, QListWidget::item:selected {{ background: {t['highlight']}; color: {t['highlight_text']}; }}
QWidget#projectHead {{ background: {t['side']}; border-bottom: 1px solid {t['border']}; }}
QWidget#preview {{ background: {t['canvas']}; }}
QSplitter::handle {{ background: {t['border']}; }}
QFrame#divider {{ background: {t['border']}; }}
QPlainTextEdit, QTableWidget, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit {{
 background: {t['base']}; color: {t['text']}; selection-background-color: {t['highlight']}; selection-color: {t['highlight_text']};
 border: 1px solid {t['input_border']}; border-radius: 4px; padding: 4px 6px; }}
QPlainTextEdit:focus, QLineEdit:focus, QComboBox:focus, QDateEdit:focus {{ border-color: {t['accent']}; }}
QPlainTextEdit#source {{ border: 0; border-radius: 0; padding: 0; }}
QPlainTextEdit#error {{ background: {t['error_bg']}; color: {t['error_fg']}; border: none; border-top: 1px solid {t['border']}; border-radius: 0; }}
QStatusBar {{ background: {t['surface']}; color: {t['sub']}; border-top: 1px solid {t['border']}; min-height: 24px; }}
QStatusBar::item {{ border: none; }}
QToolTip {{ background: {t['tooltip_bg']}; color: {t['tooltip_fg']}; border: 1px solid {t['border']}; padding: 4px 6px; border-radius: 3px; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {t['scroll_thumb']}; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {t['scroll_hover']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical, QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {t['scroll_thumb']}; border-radius: 4px; min-width: 28px; }}
QScrollBar::handle:horizontal:hover {{ background: {t['scroll_hover']}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal, QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; width: 0; }}
"""


STYLE = build_stylesheet(THEMES[DEFAULT_THEME])


def apply_theme(app, theme_name: str | None = None):
    t = get_theme(theme_name)
    app.setStyle("Fusion")
    palette = QPalette()
    colors = {
        "Window": t["window"],
        "WindowText": t["text"],
        "Base": t["base"],
        "AlternateBase": t["alt"],
        "Text": t["text"],
        "Button": t["button"],
        "ButtonText": t["text"],
        "Highlight": t["highlight"],
        "HighlightedText": t["highlight_text"],
        "Light": t["hover"],
        "Midlight": t["surface"],
        "Mid": t["border"],
        "Dark": t["canvas"],
        "Shadow": t["canvas"],
        "PlaceholderText": t["sub"],
        "Link": t["accent"],
        "ToolTipBase": t["tooltip_bg"],
        "ToolTipText": t["tooltip_fg"],
        "Accent": t["accent"],
        "BrightText": "#ffffff" if t["dark"] else "#111111",
    }
    for role, color in colors.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, QColor(t["disabled"]))
    app.setPalette(palette)
    app.setStyleSheet(build_stylesheet(t))
    return t
