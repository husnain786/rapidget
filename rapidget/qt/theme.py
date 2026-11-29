"""Light and dark palettes that follow the system color scheme."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette

R = QPalette.ColorRole
G = QPalette.ColorGroup

LIGHT = {
    R.Window: "#f3f3f5", R.WindowText: "#1f2328", R.Base: "#ffffff", R.AlternateBase: "#f6f7f9",
    R.Text: "#1f2328", R.Button: "#f7f7f9", R.ButtonText: "#1f2328", R.BrightText: "#ffffff",
    R.Highlight: "#2f7de1", R.HighlightedText: "#ffffff", R.PlaceholderText: "#6b7280",
    R.Light: "#ffffff", R.Midlight: "#e4e5e8", R.Mid: "#c4c7cc", R.Dark: "#9a9ea6", R.Shadow: "#5c6068",
    R.ToolTipBase: "#ffffff", R.ToolTipText: "#1f2328", R.Link: "#1f6fd1", R.LinkVisited: "#7a4fc4",
    R.Accent: "#2f7de1",
}

DARK = {
    R.Window: "#232327", R.WindowText: "#e6e6e9", R.Base: "#2b2b30", R.AlternateBase: "#303035",
    R.Text: "#e6e6e9", R.Button: "#37373d", R.ButtonText: "#e6e6e9", R.BrightText: "#ffffff",
    R.Highlight: "#3a7ee6", R.HighlightedText: "#ffffff", R.PlaceholderText: "#9a9ea6",
    R.Light: "#45454b", R.Midlight: "#3a3a40", R.Mid: "#2e2e33", R.Dark: "#141416", R.Shadow: "#000000",
    R.ToolTipBase: "#323237", R.ToolTipText: "#e6e6e9", R.Link: "#6ea8ff", R.LinkVisited: "#b49af0",
    R.Accent: "#3a7ee6",
}


def palette_for(scheme):
    colors = DARK if scheme == Qt.ColorScheme.Dark else LIGHT
    pal = QPalette()
    for role, value in colors.items():
        pal.setColor(role, QColor(value))
    disabled = QColor(colors[R.PlaceholderText])
    disabled.setAlpha(150)
    for role in (R.WindowText, R.Text, R.ButtonText):
        pal.setColor(G.Disabled, role, disabled)
    pal.setColor(G.Disabled, R.Highlight, QColor(colors[R.Mid]))
    return pal


def _stylesheet(colors):
    # Buttons marked with setProperty("primary", True) get the accent color.
    accent = QColor(colors[R.Highlight])
    # The GTK theme puts a red cross on Cancel, which reads as the delete button.
    return f"""
QDialogButtonBox {{ dialogbuttonbox-buttons-have-icons: 0; }}
QPushButton[primary="true"] {{
    background: {accent.name()}; color: {colors[R.HighlightedText]};
    border: 1px solid {accent.darker(115).name()}; border-radius: 4px; padding: 5px 16px;
}}
QPushButton[primary="true"]:hover {{ background: {accent.lighter(110).name()}; }}
QPushButton[primary="true"]:pressed {{ background: {accent.darker(110).name()}; }}
QPushButton[primary="true"]:disabled {{
    background: {colors[R.Button]}; border-color: {colors[R.Mid]}; color: {colors[R.PlaceholderText]};
}}
"""


def apply(app, scheme=None):
    scheme = scheme or app.styleHints().colorScheme()
    app.setPalette(palette_for(scheme))
    app.setStyleSheet(_stylesheet(DARK if scheme == Qt.ColorScheme.Dark else LIGHT))
