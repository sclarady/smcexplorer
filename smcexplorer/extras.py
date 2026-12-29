# SPDX-License-Identifier: GPL-3.0-or-later
"""Renaming many files at once, and finding what takes up the room on a drive."""
import os
import re

from PyQt6.QtCore import QRectF, QSize, Qt, QThreadPool, QTimer
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QGridLayout, QHeaderView, QLineEdit, QPushButton,
                             QSpinBox, QStackedWidget, QStyledItemDelegate, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import core, icons, ops
from .files import background
from .parts import Dialog, label, row

PATH = Qt.ItemDataRole.UserRole


class RenameMany(Dialog):
    """New names for all the chosen items, shown before anything happens."""
    WIDTH = 620
    SHOWN = 500

    def __init__(self, app, chosen):
        super().__init__(app)
        self.setWindowTitle("Rename")
        self.app, self.paths = app, [e.path for e in chosen]
        self.items = [(e.name, e.folder) for e in chosen]
        out = QVBoxLayout(self)
        out.setContentsMargins(24, 20, 24, 18)
        out.setSpacing(12)
        out.addWidget(label(f"Rename {len(chosen):,} items", "title"))
        self.how = QComboBox()
        self.how.setAccessibleName("How to rename")
        for key, words in (("number", "Give them one name and a number"), ("replace", "Replace words in the names"),
                           ("add", "Add words to the names")):
            self.how.addItem(words, key)
        out.addWidget(self.how)
        self.pages = QStackedWidget()
        out.addWidget(self.pages)

        def field(grid, n, words, text=""):
            box, tag = QLineEdit(text), label(words)
            box.setAccessibleName(words)
            box.textChanged.connect(lambda _: self.soon.start())
            tag.setBuddy(box)
            grid.addWidget(tag, n, 0)
            grid.addWidget(box, n, 1)
            return box

        def page():
            body = QWidget()
            grid = QGridLayout(body)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setColumnStretch(1, 1)
            grid.setColumnMinimumWidth(0, 105)
            self.pages.addWidget(body)
            return grid

        def tick(grid, words):
            box = QCheckBox(words)
            box.toggled.connect(lambda _: self.soon.start())
            grid.addWidget(box, 2, 1)
            return box
        self.soon = QTimer(self, singleShot=True, interval=120)
        self.soon.timeout.connect(self.show_names)
        grid = page()
        here = os.path.basename(os.path.dirname(self.paths[0])) or "File"
        self.name = field(grid, 0, "Name", here)
        self.start = QSpinBox()
        self.start.setRange(0, 999_999)
        self.start.setValue(1)
        self.start.setAccessibleName("First number")
        self.start.valueChanged.connect(lambda _: self.soon.start())
        grid.addWidget(label("First number"), 1, 0)
        grid.addLayout(row(self.start, None), 1, 1)
        self.zeros = tick(grid, "Make all the numbers the same length, like 01, 02, 03")
        grid = page()
        self.old, self.new = field(grid, 0, "Find"), field(grid, 1, "Replace with")
        self.exact = tick(grid, "Capital letters must match")
        grid = page()
        self.front, self.behind = field(grid, 0, "At the front"), field(grid, 1, "At the end")
        self.how.currentIndexChanged.connect(self.turn)

        self.list = QTreeWidget()
        self.list.setObjectName("rows")
        self.list.setHeaderLabels(["Now", "New name"])
        self.list.setAccessibleName("New names")
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.header().setStretchLastSection(True)
        self.list.setMinimumHeight(250)
        for e in chosen[:self.SHOWN]:
            line = QTreeWidgetItem([e.name.replace("\n", " "), ""])
            line.setIcon(0, icons.icon(*icons.look_of(e, app.dirs)))
            self.list.addTopLevelItem(line)
        out.addWidget(self.list, 1)
        self.words = label("", "dim", True)
        out.addWidget(self.words)
        self.yes, no = QPushButton(f"Rename {len(chosen):,} items"), QPushButton("Cancel")
        self.yes.setObjectName("go")
        self.yes.setDefault(True)
        self.yes.clicked.connect(self.go)
        no.clicked.connect(self.reject)
        out.addLayout(row(None, self.yes, no, gap=8))
        self.show_names()
        self.name.setFocus()
        self.name.selectAll()

    def showEvent(self, event):
        super().showEvent(event)
        self.list.setColumnWidth(0, self.list.viewport().width() // 2)

    def turn(self, n):
        self.pages.setCurrentIndex(n)
        (self.name, self.old, self.front)[n].setFocus()
        self.show_names()

    def names(self):
        how = self.how.currentData()
        a, b = {"number": (self.name, None), "replace": (self.old, self.new), "add": (self.front, self.behind)}[how]
        return ops.new_names(self.items, how, a.text(), b.text() if b else "", self.start.value(), self.zeros.isChecked(),
                             not self.exact.isChecked())

    def show_names(self):
        names = self.names()
        bad = ops.names_trouble(self.paths, names)
        colors = self.app.colors
        changed = sum(new != old for new, (old, _) in zip(names, self.items))
        for n in range(self.list.topLevelItemCount()):
            line = self.list.topLevelItem(n)
            line.setText(1, names[n].replace("\n", " "))
            line.setForeground(1, QColor(colors["red"] if n in bad else colors["ink"] if names[n] != self.items[n][0] else colors["dim"]))
            line.setToolTip(1, bad.get(n, ""))
        if bad:
            first = min(bad)
            self.words.setText(f"{names[first] or 'An empty name'}: {bad[first]}")
        else:
            self.words.setText("The endings, such as .jpg, stay as they are. You can take this back with Undo." +
                               (f" The first {self.SHOWN} are shown." if len(names) > self.SHOWN else "") if changed else
                               "None of the names would change yet.")
        self.yes.setEnabled(bool(changed) and not bad)
        self.yes.setText(f"Rename {core.count_text(changed)}" if changed else "Rename")
        return names

    def go(self):
        self.soon.stop()
        names = self.show_names()                       # what was typed last may not be shown yet
        if self.yes.isEnabled():
            self.result_names = names
            self.accept()


class Bar(QStyledItemDelegate):
    """A bar for how much of the whole each line takes."""

    def __init__(self, app, parent):
        super().__init__(parent)
        self.app = app

    def paint(self, p, option, index):
        super().paint(p, option, index)
        share = index.data(PATH)
        if share is None:
            return
        c, r = self.app.colors, QRectF(option.rect).adjusted(8, 0, -12, 0)
        r = QRectF(r.x(), r.center().y() - 4, r.width(), 8)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["line"]))
        p.drawRoundedRect(r, 4, 4)
        if share > 0:
            p.setBrush(QColor(c["acc"]))
            p.drawRoundedRect(QRectF(r.x(), r.y(), max(8, r.width() * min(1, share)), 8), 4, 4)
        p.restore()


pool = QThreadPool()
pool.setMaxThreadCount(4)


class SpaceWindow(Dialog):
    """What takes up the room in a drive or a folder, biggest first."""
    WIDTH = 660

    def __init__(self, app, top):
        super().__init__(app)
        self.finished.connect(self.gone)                # closed in any way: the button, the X or Escape
        self.app, self.top, self.here, self.found = app, top, top, None
        self.setWindowTitle("What's using space")
        out = QVBoxLayout(self)
        out.setContentsMargins(22, 18, 22, 16)
        out.setSpacing(10)
        self.up = QToolButton()
        self.up.setIcon(icons.tool("up", app.colors["ink"], app.colors["off"]))
        self.up.setIconSize(QSize(20, 20))
        self.up.setToolTip("Up one folder")
        self.up.setAccessibleName("Up")
        self.up.clicked.connect(lambda: self.enter(os.path.dirname(self.here)))
        self.title = label("", "title")
        self.folders, self.files = QPushButton("Folders"), QPushButton("Biggest files")
        group = QButtonGroup(self)
        for b in (self.folders, self.files):
            b.setCheckable(True)
            b.setObjectName("pick")
            b.setAutoDefault(False)
            group.addButton(b)
        self.folders.setChecked(True)
        group.buttonClicked.connect(lambda _: self.fill())
        out.addLayout(row(self.up, self.title, None, self.folders, self.files, gap=6))
        self.words = label("", "dim", True)
        out.addWidget(self.words)
        self.list = QTreeWidget()
        self.list.setObjectName("rows")
        self.list.setAccessibleName("What takes up the most room")
        self.list.setColumnCount(3)
        self.list.setHeaderLabels(["Name", "Size", "Share"])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setIconSize(QSize(22, 22))
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.setMinimumHeight(360)
        self.list.setItemDelegateForColumn(2, Bar(app, self.list))
        head = self.list.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for n, wide in ((1, 96), (2, 170)):
            head.setSectionResizeMode(n, QHeaderView.ResizeMode.Fixed)
            self.list.setColumnWidth(n, wide)
        self.list.itemActivated.connect(self.opened)
        self.list.itemSelectionChanged.connect(self.picked)
        out.addWidget(self.list, 1)
        self.show_, self.trash, close = QPushButton("Show in its folder"), QPushButton("Move to Trash"), QPushButton("Close")
        self.show_.clicked.connect(self.reveal)
        self.trash.clicked.connect(self.remove)
        close.clicked.connect(self.close)
        for b in (self.show_, self.trash, close):
            b.setAutoDefault(False)
        out.addLayout(row(self.show_, self.trash, None, close, gap=8))
        self.space = core.Space(top)
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.tell)
        self.timer.start()
        self.fill()
        space = self.space
        background(space.measure, self.measured, self.failed, pool)
        app.spaces.append(self)

    def gone(self):
        self.space.stop = True
        self.timer.stop()
        self.app.spaces.remove(self)
        self.deleteLater()

    def name(self, path):
        return core.place_name(path, self.app.drives, self.app.settings["letters"])

    def tell(self):
        self.words.setText(f"Adding it up… {core.count_text(self.space.seen)} so far")

    def measured(self, found):
        if not found or found.stop:                     # closed meanwhile
            return
        self.timer.stop()
        self.found = found
        self.fill()

    def failed(self, error):
        if not self.space.stop:
            self.timer.stop()
            self.words.setText(ops.explain(error, self.top))

    def enter(self, path):
        self.here = path
        self.fill()

    def fill(self, note=""):
        found, files = self.found, self.files.isChecked()
        self.up.setVisible(not files)
        self.up.setEnabled(self.here != self.top)
        self.title.setText(self.title.fontMetrics().elidedText(self.name(self.top if files else self.here), Qt.TextElideMode.ElideMiddle, 300))
        self.list.clear()
        self.picked()
        if not found:
            return self.tell()
        total = found.sizes[self.top if files else self.here]
        if files:
            rows = [(size, path) for size, _, path in found.big]
        else:
            rows = sorted(((found.sizes[p], p) for p in found.inside.get(self.here, ())), reverse=True)[:400]
            if found.own.get(self.here):
                rows.append((found.own[self.here], ""))
                rows.sort(key=lambda r: -r[0])
        for size, path in rows:
            text = os.path.basename(path) if path else "Files here, not in a folder"
            line = QTreeWidgetItem([re.sub(r"[\x00-\x1f]", " ", text), core.size_text(size), ""])
            line.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            line.setData(0, PATH, path)
            line.setData(2, PATH, size / total if total else 0)
            if path:
                line.setToolTip(0, path)
                line.setIcon(0, icons.icon(*(icons.look_of(core.Entry(os.path.basename(path), path, False, size, 0, False), {}) if files else
                                             self.app.folder_look(path))))
            else:
                line.setIcon(0, icons.icon("file", "#8b929d", ""))
            self.list.addTopLevelItem(line)
        locked = "" if not found.locked else f" {core.count_text(found.locked, 'folder')} couldn't be looked into, because " + \
            ("it belongs" if found.locked == 1 else "they belong") + " to the system or another user."
        self.words.setText(note or (f"{core.size_text(total)} in all. " + ("These are the biggest files." if files else "Double-click a folder to look inside it.")
                                    + locked))

    def chosen(self):
        items = self.list.selectedItems()
        return items[0].data(0, PATH) if items else ""

    def picked(self):
        for b in (self.show_, self.trash):
            b.setEnabled(bool(self.chosen()))

    def opened(self, item):
        path = item.data(0, PATH)
        if path and self.files.isChecked():
            self.reveal()
        elif path:
            self.enter(path)

    def reveal(self):
        path = self.chosen()
        self.app.show_item(path)

    def remove(self):
        path = self.chosen()

        def after(job):
            if not job.undo or os.path.lexists(path):
                return
            try:
                self.found.forget(path)
                self.fill("Moved to the Trash. The space comes back when you empty the Trash.")
            except RuntimeError:
                pass                                    # closed meanwhile
        self.app.to_trash([path], after)
