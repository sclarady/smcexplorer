# SPDX-License-Identifier: GPL-3.0-or-later
"""Colors and the style sheet."""
import os
import tempfile

from PyQt6.QtGui import QColor, QPalette

from . import icons

LIGHT = {"strip": "#dfe1e4", "bar": "#f7f7f8", "pane": "#ffffff", "side": "#f2f2f4", "ink": "#1b1c1f", "dim": "#5b5e66",
         "line": "#d3d5da", "hov": "#e8eaed", "sel": "#cfe4fb", "acc": "#0b62b8", "red": "#c22f2f", "grn": "#2b7d3a",
         "org": "#b85708", "vio": "#6b45b5", "off": "#b4b7bd"}
DARK = {"strip": "#17181b", "bar": "#26282c", "pane": "#1e1f23", "side": "#222428", "ink": "#f1f2f4", "dim": "#b0b4bd",
        "line": "#3f4249", "hov": "#33363c", "sel": "#1d4468", "acc": "#6db6ff", "red": "#ff8a80", "grn": "#7fd08b",
        "org": "#ffb066", "vio": "#c3a5ff", "off": "#5d6169"}


def palette(c):
    p = QPalette()
    R = QPalette.ColorRole
    for role, key in ((R.Window, "bar"), (R.WindowText, "ink"), (R.Base, "pane"), (R.AlternateBase, "side"),
                      (R.Text, "ink"), (R.Button, "bar"), (R.ButtonText, "ink"), (R.ToolTipBase, "bar"),
                      (R.ToolTipText, "ink"), (R.Highlight, "sel"), (R.HighlightedText, "ink"),
                      (R.PlaceholderText, "dim"), (R.Link, "acc"), (R.Mid, "line")):
        p.setColor(role, QColor(c[key]))
    for role in (R.Text, R.ButtonText, R.WindowText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["off"]))
    return p


def sheet(c, picture=False):
    return _sheet(c) + (PICTURE % c if picture else "")


PICTURE = """
#files QTreeView, #files QListView, #files QScrollArea, #files #page { background: transparent; }
"""


def _sheet(c):
    return """
QWidget { font-size: 10pt; }
#window { background: %(bar)s; border: 1px solid %(line)s; }
#strip { background: %(strip)s; }
QToolButton, QPushButton#flat { border: 0; border-radius: 6px; padding: 5px 8px; background: transparent; color: %(ink)s; }
QToolButton:hover, QPushButton#flat:hover, QToolButton:open { background: %(hov)s; }
QToolButton:pressed { background: %(sel)s; }
QToolButton:checked { background: %(hov)s; }
QToolButton:disabled { color: %(off)s; }
QToolButton::menu-indicator { image: none; }
QToolButton:focus, QPushButton#flat:focus { border: 2px solid %(acc)s; padding: 3px 6px; }
QToolButton#wide { text-align: left; }
QToolButton#win { border-radius: 0; padding: 0; }
QToolButton#winx { border-radius: 0; padding: 0; } QToolButton#winx:hover { background: #d13438; }
QPushButton { border: 1px solid %(line)s; border-radius: 6px; padding: 7px 16px; background: %(bar)s; color: %(ink)s; }
QPushButton:hover { background: %(hov)s; } QPushButton:disabled { color: %(off)s; }
QPushButton:focus { border: 2px solid %(acc)s; padding: 6px 15px; }
QPushButton#go { background: #0b62b8; color: white; border-color: #0b62b8; font-weight: 600; }
QPushButton#go:hover { background: #0a549d; }
QPushButton#go:disabled { background: %(hov)s; color: %(off)s; border-color: %(line)s; }
#field { background: %(pane)s; border: 1px solid %(line)s; border-radius: 6px; }
#field QLineEdit { border: 0; background: transparent; color: %(ink)s; }
QLineEdit { background: %(pane)s; color: %(ink)s; border: 1px solid %(line)s; border-radius: 4px; padding: 3px 6px;
  selection-background-color: #0b62b8; selection-color: white; }
QLineEdit:focus { border: 1px solid %(acc)s; }
#tools { border-bottom: 1px solid %(line)s; }
#rule { background: %(line)s; }
QTabBar { background: transparent; border: 0; }
QTabBar::tab { background: transparent; color: %(ink)s; padding: 0 4px 0 10px; height: 36px; min-width: 60px;
  max-width: 220px; border-top-left-radius: 8px; border-top-right-radius: 8px; margin-right: 3px; }
QTabBar::tab:selected { background: %(bar)s; font-weight: 600; } QTabBar::tab:hover:!selected { background: %(hov)s; }
QCheckBox::indicator { width: 15px; height: 15px; border: 1px solid %(dim)s; border-radius: 3px; background: %(pane)s; }
QCheckBox::indicator:checked { border-color: %(acc)s; image: url(%(check)s); } QCheckBox::indicator:indeterminate { image: url(%(part)s); }
QCheckBox::indicator:focus { border: 2px solid %(acc)s; } QCheckBox::indicator:disabled { border-color: %(line)s; }
QCheckBox:disabled { color: %(off)s; } QComboBox:disabled { color: %(dim)s; }
QTabBar#sheets::tab { padding: 0 14px; height: 32px; min-width: 40px; margin-right: 2px; border: 1px solid transparent; border-bottom: 0; }
QTabBar#sheets::tab:selected { background: %(pane)s; border-color: %(line)s; }
QTabBar#sheets::tab:focus { color: %(acc)s; }
#sheet { background: %(pane)s; border: 1px solid %(line)s; border-radius: 6px; border-top-left-radius: 0; }
#sheetArea, #sheetBody { background: transparent; border: 0; }
QListWidget#side { background: %(side)s; border: 0; border-right: 1px solid %(line)s; padding: 6px; outline: 0; }
QListWidget#side::item { border-radius: 6px; padding: 5px 6px; color: %(ink)s; }
QListWidget#side::item:hover { background: %(hov)s; } QListWidget#side::item:selected { background: %(sel)s; }
QTreeView, QListView { background: %(pane)s; color: %(ink)s; border: 0; outline: 0; show-decoration-selected: 0;
  selection-background-color: %(sel)s; selection-color: %(ink)s; }
QTreeView::item { height: 33px; border: 0; padding: 0 6px; color: %(ink)s; }
QTreeView::item:hover { background: %(hov)s; } QTreeView::item:selected { background: %(sel)s; }
QListWidget#programs { border: 1px solid %(line)s; border-radius: 6px; padding: 4px; }
QListWidget#programs::item { border-radius: 5px; padding: 0 6px; color: %(ink)s; } QListWidget#programs::item:hover { background: %(hov)s; }
QListWidget#programs::item:selected { background: %(sel)s; } QListWidget#programs::item:disabled { color: %(dim)s; background: transparent; }
QHeaderView { background: %(pane)s; }
QHeaderView::section { background: %(pane)s; color: %(dim)s; border: 0; border-bottom: 1px solid %(line)s;
  border-right: 1px solid %(line)s; padding: 7px 8px; }
QHeaderView::section:hover { background: %(hov)s; }
QHeaderView::up-arrow { image: url(%(up)s); width: 12px; height: 12px; }
QHeaderView::down-arrow { image: url(%(down)s); width: 12px; height: 12px; }
#preview { background: %(side)s; border-left: 1px solid %(line)s; }
#sample { background: %(pane)s; border: 1px solid %(line)s; border-radius: 6px; padding: 8px; }
#title { font-size: 13pt; font-weight: 600; } #dim { color: %(dim)s; } #strong { font-weight: 600; }
#change { padding: 6px; color: %(acc)s; } #swatch { padding: 3px; } #swatch:focus { border: 1px dashed %(dim)s; padding: 2px; } #swatch:checked { border: 2px solid %(acc)s; padding: 1px; background: transparent; }
#half { background: %(side)s; border-bottom: 2px solid %(line)s; } #half[on="true"] { border-bottom: 2px solid %(acc)s; }
#half QLabel { color: %(dim)s; } #half[on="true"] QLabel { color: %(ink)s; font-weight: 600; }
QTreeWidget#rows { border: 1px solid %(line)s; border-radius: 6px; }
QPushButton#pick { padding: 5px 14px; } QPushButton#pick:checked { background: %(sel)s; border-color: %(acc)s; font-weight: 600; }
#status { border-top: 1px solid %(line)s; } #status QLabel { color: %(dim)s; }
#card { background: transparent; border: 1px solid %(line)s; border-radius: 8px; }
#card:hover, #card:focus { background: %(hov)s; }
QScrollArea, #page { background: %(pane)s; border: 0; }
QScrollArea#preview, #previewBody { background: %(side)s; }
QMenu { background: %(bar)s; color: %(ink)s; border: 1px solid %(line)s; padding: 6px; }
QMenu::item { padding: 7px 26px 7px 30px; border-radius: 5px; } QMenu::item:selected { background: %(hov)s; }
QMenu::item:disabled { color: %(off)s; } QMenu::separator { height: 1px; background: %(line)s; margin: 5px 8px; }
QMenu::indicator { left: 9px; width: 14px; height: 14px; } QMenu::indicator:checked { image: url(%(check)s); }
QMenu::icon { left: 7px; }
QProgressBar { border: 0; border-radius: 4px; background: %(hov)s; max-height: 8px; }
QProgressBar::chunk { background: #0b62b8; border-radius: 4px; }
#root { background: #b3261e; } #root QLabel { color: white; font-weight: 600; }
#progress, #update { background: %(bar)s; border-top: 1px solid %(line)s; }
#toast { background: #26282c; border: 1px solid #4a4e56; border-radius: 10px; } #toast QLabel { color: white; }
#toast QToolButton:hover { background: #3a3d43; }
QComboBox { background: %(pane)s; color: %(ink)s; border: 1px solid %(line)s; border-radius: 4px; padding: 5px 8px; }
QComboBox::drop-down { border: 0; width: 26px; }
QComboBox::down-arrow { image: url(%(down)s); width: 13px; height: 13px; }
QComboBox:focus { border: 1px solid %(acc)s; }
QComboBox QAbstractItemView { background: %(bar)s; color: %(ink)s; border: 1px solid %(line)s; selection-background-color: %(sel)s;
  selection-color: %(ink)s; }
QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: %(line)s; }
QSlider::sub-page:horizontal { background: #0b62b8; border-radius: 2px; }
QSlider::handle:horizontal { width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; background: #0b62b8; }
QSlider::handle:horizontal:focus { border: 2px solid %(ink)s; width: 12px; height: 12px; }
QCheckBox { spacing: 9px; padding: 2px 0; }
QToolTip { background: %(bar)s; color: %(ink)s; border: 1px solid %(line)s; padding: 4px; }
QScrollBar:vertical { background: transparent; width: 12px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 0; }
QScrollBar::handle { background: %(off)s; border-radius: 4px; margin: 2px; min-height: 30px; min-width: 30px; }
QScrollBar::handle:hover { background: %(dim)s; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSplitter::handle { background: %(line)s; width: 1px; }
""" % {**c, **_marks(c)}


_folder = None


def _marks(c):
    """Style sheets can only show pictures from files, so the few small ones are written to a private folder."""
    global _folder
    if _folder is None:
        _folder = tempfile.TemporaryDirectory(prefix="smc-explorer-")
    out = {}
    for name, path in (("up", "M5 12l5-5 5 5"), ("down", "M5 8l5 5 5-5"), ("check", "M4 10l4 4 8-9"), ("part", "M5 10h10")):
        file = os.path.join(_folder.name, f"{name}-{c['acc'][1:]}.png")
        if not os.path.exists(file):
            icons._draw(f'<path fill="none" stroke="{c["acc"]}" stroke-width="2" d="{path}"/>', 20, 28, 1).save(file)
        out[name] = file
    return out
