# SPDX-License-Identifier: GPL-3.0-or-later
"""The SMC Explorer window."""
import io
import os
import subprocess
import sys
import traceback
import zipfile
from pathlib import Path

from PyQt6.QtCore import QEvent, QFileSystemWatcher, QItemSelection, QItemSelectionModel, QSize, Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QColor, QCursor, QDesktopServices, QGuiApplication, QIcon, QKeySequence, QPainter, QPixmap
from PyQt6.QtWidgets import (QApplication, QDialog, QFileDialog, QFrame, QInputDialog, QLabel, QLineEdit, QMenu,
                             QMessageBox, QProgressBar, QPushButton, QSplitter, QStackedWidget, QTabBar, QToolButton,
                             QVBoxLayout, QWidget)

from . import __version__, archives, core, facts, icons, network, ops, root, style, updates
from .extras import RenameMany, SpaceWindow
from .files import SORTS, VIEWS, Details, Icons, Model, Thumbs, background, mime_of, paths_in
from .parts import Address, Computer, Connect, Dialog, Lock, Network, OpenWith, Options, Preview, Runner, Side, Toast, Update, choose_drive_icon, choose_icon, label, row, swatches
from .props import Properties

WEBSITE = "https://sclarady.github.io/smcexplorer/"
GUIDE = "SMC-Explorer-User-Guide.pdf"
windows = []


def blank_document():
    """An empty Word file that LibreOffice and Word both open."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        z.writestr("[Content_Types].xml", head + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                   'wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", head + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                   'officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", head + '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
                   '2006/main"><w:body><w:p/></w:body></w:document>')
    return out.getvalue()


class Pane(QStackedWidget):
    """One tab: a place, where it has been, and the list of what's there."""

    def __init__(self, app, path):
        super().__init__()
        self.setObjectName("files")
        self.app, self.path, self.back, self.fwd = app, path, [], []
        self.words, self.token, self.free, self.loading, self.blocked = "", 0, None, False, False
        self.want, self.edit_next, self.paired = [], "", False
        self.model = Model(app)
        self.model.renamed.connect(app.renamed)
        self.details, self.icons = Details(app, self, self.model), Icons(app, self, self.model)
        self.icons.setSelectionModel(self.details.selectionModel())
        self.details.selectionModel().selectionChanged.connect(lambda *_: app.selection_changed(self))
        head = self.details.header()
        widths = app.settings["columns"]
        for n, w in enumerate(widths if len(widths) == 5 and all(type(x) is int and 40 <= x < 4000 for x in widths)
                              else [330, 165, 135, 85, 230]):
            self.details.setColumnWidth(n, w)
        head.sectionClicked.connect(self.sort_by)
        head.sectionResized.connect(lambda *_: app.columns_changed(self))
        self.computer, self.network = Computer(app), Network(app)
        self.note = QWidget()
        self.note.setObjectName("page")
        self.note_words = label("", "dim", True)
        self.note_words.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        pic = QLabel()
        pic.setPixmap(icons.pixmap("tux", size=84, ratio=app.devicePixelRatioF()))
        pic.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        box = QVBoxLayout(self.note)
        box.setContentsMargins(40, 40, 40, 40)
        box.addStretch(1)
        box.addWidget(pic)
        box.addSpacing(10)
        box.addWidget(self.note_words)
        self.note_root = QPushButton("Open as root")
        self.note_root.setIcon(icons.tool("root", app.colors["ink"]))
        self.note_root.clicked.connect(lambda: app.open_as_root(self.path, True))
        self.note_root.hide()
        box.addSpacing(8)
        box.addWidget(self.note_root, 0, Qt.AlignmentFlag.AlignHCenter)
        box.addStretch(2)
        self.note.setAcceptDrops(True)
        self.note.installEventFilter(self)
        for w in (self.details, self.icons, self.computer, self.network, self.note):
            self.addWidget(w)
        self.watch = QFileSystemWatcher(self)
        self.watch.directoryChanged.connect(lambda _: self.soon.start())
        self.soon = QTimer(self, singleShot=True, interval=350)
        self.soon.timeout.connect(self.reload)

    def paintEvent(self, event):
        """The background picture. Everything on top of it is see-through while there is one."""
        picture = self.app.picture_for(self.size(), self.devicePixelRatioF())
        if picture:
            p = QPainter(self)
            p.fillRect(self.rect(), QColor(self.app.colors["pane"]))
            p.setOpacity(self.app.settings["picture_strength"] / 100)
            p.drawPixmap(0, 0, picture)
        super().paintEvent(event)

    def eventFilter(self, who, event):
        """The empty-folder page still takes right-clicks and drops."""
        T = QEvent.Type
        if event.type() == T.ContextMenu and self.path not in (core.NET, core.PC):
            self.app.item_menu(event.globalPos(), False)
            return True
        if event.type() == T.MouseButtonPress:
            self.focus()
        if event.type() in (T.DragEnter, T.DragMove, T.Drop) and self.real() and paths_in(event.mimeData()):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            if event.type() == T.Drop:
                from .files import drop_moves
                paths = paths_in(event.mimeData())
                self.app.drop(paths, self.path, drop_moves(event, paths, self.path))
            return True
        return False

    def real(self):
        return self.path not in core.SPECIAL

    def view(self):
        return self.details if self.app.settings["view"] == "details" else self.icons

    def focus(self):
        (self.view() if self.currentWidget() in (self.details, self.icons) else self).setFocus()

    def selected(self):
        rows = sorted({i.row() for i in self.details.selectionModel().selectedIndexes()})
        return [self.model.rows[r] for r in rows if r < len(self.model.rows)]

    def select(self, paths, scroll=True):
        chosen = QItemSelection()
        rows = [self.model.where[p] for p in paths if p in self.model.where]
        for r in rows:
            chosen.select(self.model.index(r, 0), self.model.index(r, 4))
        sm = self.details.selectionModel()
        sm.select(chosen, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        if rows:
            sm.setCurrentIndex(self.model.index(rows[0], 0), QItemSelectionModel.SelectionFlag.NoUpdate)
            if scroll:
                self.view().scrollTo(self.model.index(rows[0], 0))

    # ---- loading
    def show_place(self):
        """Go to self.path afresh."""
        self.words, self.want = "", []
        self.blocked = False
        self.model.fill([])
        if self.watch.directories():
            self.watch.removePaths(self.watch.directories())
        self.arrange()
        self.load()

    def reload(self):
        if self.words:
            return
        if self.view().busy_editing():
            self.soon.start()
            return
        self.load(True)

    def load(self, again=False):
        self.token += 1
        token, path, settings = self.token, self.path, self.app.settings
        if path == core.PC:
            known = list(self.app.drives)

            def show(spaces):
                if token == self.token:
                    self.computer.rebuild(spaces)
                    self.setCurrentWidget(self.computer)
                    self.app.place_changed(self)
            background(lambda: {d.mount: d.space() for d in known if d.mount}, show, lambda _: show({}))
            return
        if path == core.NET:
            self.network.rebuild()
            self.setCurrentWidget(self.network)
            return self.app.place_changed(self)

        def look():
            if path == core.TRASH:
                return core.list_trash_entries(settings), None
            found = core.list_folder(path, settings)
            try:
                st = os.statvfs(path)
                return found, st.f_bavail * st.f_frsize
            except OSError:
                return found, None
        self.loading = True
        background(look, lambda r: self.loaded(token, r, again), lambda e: self.failed(token, e))

    def loaded(self, token, result, again):
        if token != self.token:
            return
        self.loading = self.blocked = False
        found, self.free = result
        if self.view().busy_editing():
            self.soon.start()
            return
        if self.real() and not self.watch.directories():
            self.watch.addPath(self.path)
        same = again and sorted(found, key=lambda e: e.path) == sorted(self.model.all, key=lambda e: e.path)
        if not same:
            keep = [e.path for e in self.selected()]
            view = self.view()
            at = view.verticalScrollBar().value(), view.horizontalScrollBar().value()
            self.model.fill(found)
            if again:
                self.select(keep, False)
                view.verticalScrollBar().setValue(at[0])
                view.horizontalScrollBar().setValue(at[1])
        self.show_right_page()
        if self.want and any(p in self.model.where for p in self.want):
            self.select(self.want)
            self.want = []
        if self.edit_next in self.model.where:
            index = self.model.index(self.model.where[self.edit_next], 0)
            self.edit_next = ""
            self.view().setFocus()
            self.view().edit(index)
        self.app.place_changed(self)

    def show_right_page(self):
        if self.model.rows:
            self.setCurrentWidget(self.view())
        elif self.words:
            self.say_empty("Searching…" if self.loading else f"Nothing here matches “{self.words}”.")
        else:
            self.say_empty("The Trash is empty." if self.path == core.TRASH else "This folder is empty." +
                           (" It has hidden files." if self.model.all else ""))

    def failed(self, token, error):
        if token != self.token:
            return
        self.loading, self.free, self.blocked = False, None, True
        self.model.fill([])
        if isinstance(error, PermissionError):
            can = root.available() and self.real() and not ops.share_of(self.path)
            self.say_empty("This folder belongs to the system or another user." + (" You can open it as root, the administrator, with your password."
                           if can else " It can't be opened here."), can)
        elif isinstance(error, FileNotFoundError):
            self.say_empty("This folder is no longer there. It may have been moved or deleted, or its drive was removed.")
        else:
            self.say_empty(ops.explain(error, self.path))
        self.app.place_changed(self)

    def say_empty(self, text, as_root=False):
        self.note_root.setVisible(as_root)
        self.note_words.setText(text)
        self.setCurrentWidget(self.note)

    # ---- searching
    def search(self, words):
        self.token += 1
        self.words = words
        self.model.fill([])
        if not words:
            self.show_place()
            return
        token, path, settings = self.token, self.path, self.app.settings
        hidden, root = settings["hidden"], core.HOME if path == core.PC else path

        def look():
            if path == core.TRASH:
                low = words.lower().split()
                return [e for e in core.list_trash_entries(settings) if all(w in e.name.lower() for w in low)]
            return list(core.search(root, words, settings, hidden, lambda: token != self.token))

        def done(found):
            if token == self.token:
                self.loading = False
                self.model.fill(found)
                self.show_right_page()
                self.app.place_changed(self)
        self.loading = True
        self.arrange()
        self.show_right_page()
        background(look, done, lambda e: self.failed(token, e))

    # ---- layout
    def arrange(self):
        self.model.location = "Original location" if self.path == core.TRASH else "Folder" if self.words else ""
        self.details.setColumnHidden(4, not self.model.location)
        self.details.fit()
        s = self.app.settings
        head = self.details.header()
        head.setSortIndicator(list(SORTS).index(s["sort"]),
                              Qt.SortOrder.DescendingOrder if s["descending"] else Qt.SortOrder.AscendingOrder)
        if s["view"] != "details":
            self.icons.arrange()
        if self.currentWidget() in (self.details, self.icons):
            self.setCurrentWidget(self.view())

    def resort(self):
        keep = [e.path for e in self.selected()]
        self.model.fill(self.model.all)
        self.select(keep)
        self.arrange()
        if self.path not in (core.PC, core.NET) and not self.loading:
            self.show_right_page()

    def sort_by(self, n):
        keys = list(SORTS)
        if n < len(keys):
            s = self.app.settings
            self.app.set_sort(keys[n], not s["descending"] if s["sort"] == keys[n] else False)
        else:
            self.arrange()


class Half(QWidget):
    """A pane, with its name above it while two are side by side."""

    def __init__(self, app, holder, pane):
        super().__init__()
        self.pane = pane
        self.head = QFrame()
        self.head.setObjectName("half")
        self.words = label()
        self.words.setMinimumWidth(40)
        shut = app.tool("x", "Close this side", lambda: app.close_side(pane), size=14)
        shut.setIcon(icons.tool("x", app.colors["ink"], app.colors["off"]))
        self.head.setLayout(row(self.words, None, shut, margins=(12, 2, 4, 2)))
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(self.head)
        box.addWidget(pane, 1)


class Holder(QSplitter):
    """What one tab shows: a pane, or two of them side by side. active is the one being used."""

    def __init__(self, app, panes):
        super().__init__()
        self.app, self.halves, self.active = app, [], panes[0]
        self.setChildrenCollapsible(False)
        self.setHandleWidth(1)
        for pane in panes:
            self.put(pane)

    @property
    def panes(self):
        return [h.pane for h in self.halves]

    def other(self, pane):
        return next((p for p in self.panes if p is not pane), None)

    def put(self, pane):
        half = Half(self.app, self, pane)
        self.halves.append(half)
        self.addWidget(half)
        self.setSizes([1000] * len(self.halves))
        self.mark()

    def drop(self, pane):
        half = next(h for h in self.halves if h.pane is pane)
        self.halves.remove(half)
        half.hide()
        half.deleteLater()
        self.active = self.halves[0].pane
        self.mark()

    def mark(self):
        two = len(self.halves) > 1
        for h in self.halves:
            h.head.setVisible(two)
            on = two and h.pane is self.active
            h.words.setText(core.place_name(h.pane.path, self.app.drives, self.app.settings["letters"]).replace("\n", " "))
            if h.head.property("on") != on:
                h.head.setProperty("on", on)
                for w in (h.head, h.words):
                    w.style().unpolish(w)
                    w.style().polish(w)
            if h.pane.paired != two:
                h.pane.paired = two
                h.pane.details.fit()


class Strip(QWidget):
    """The top row: tabs, and room to drag the window by."""

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.window().windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, event):
        self.window().toggle_max()


class Tabs(QTabBar):
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            i = self.tabAt(event.position().toPoint())
            if i >= 0:
                self.tabCloseRequested.emit(i)
            return
        if self.tabAt(event.position().toPoint()) < 0:
            event.ignore()
            return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        i, app = self.tabAt(event.pos()), self.window()
        if i >= 0:
            app.tab_menu(i, event.globalPos())


class Window(QWidget):
    EDGE = 5

    def __init__(self, path=None, select=None):
        super().__init__()
        self.settings = core.Settings()
        if root.active:                         # look like the person's own window, apart from the red bar
            self.settings.update({k: v for k, v in root.sent["look"].items() if k in core.DEFAULTS and type(v) is type(core.DEFAULTS[k])})
        self.edits, self.backdrop, self.backdrop_ready = [], QPixmap(), {}
        self.dirs, self.drives, self.cut, self.apps = core.user_dirs(), [core.Drive("Linux System", "/", letter="C")], set(), {}
        self.thumbs = Thumbs()
        if root.active:
            self.thumbs.TYPES = set()           # root shouldn't take apart pictures from anywhere
        self.runner = Runner(self)
        self.steps, self.current, self.colors = [], None, style.LIGHT
        self.closed, self.spaces = [], []       # tabs that can be brought back; open "What's using space" windows
        self.tab_timer = QTimer(self, singleShot=True, interval=1500)
        self.tab_timer.timeout.connect(self.keep_tabs)
        self.setObjectName("window")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setWindowTitle("SMC Explorer")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(620, 420)
        if not self.settings["frame"]:
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setMouseTracking(True)
        self.runner.progressed.connect(self.show_progress)
        self.runner.count.connect(self.job_changed)
        self.build()
        self.load_picture()
        self.restyle()
        size = self.settings["geometry"].split("x")
        self.resize(*(max(620, min(5000, int(x))) if i == 0 else max(420, min(4000, int(x))) for i, x in enumerate(size))
                    if len(size) == 2 and all(x.isdigit() for x in size) else (1180, 740))
        if path or not self.start_tabs():
            self.new_tab(path or self.start_place())
        if select:
            self.pane().want = [select]
        self.mounted = None
        self.drive_timer = QTimer(self, interval=2500)
        self.drive_timer.timeout.connect(self.check_drives)
        self.drive_timer.start()
        self.check_drives()
        background(core.apps, lambda found: setattr(self, "apps", found))
        self.update_timer = QTimer(self, interval=60 * 60 * 1000)       # notices when a day has passed
        self.update_timer.timeout.connect(self.look_for_update)
        if not root.active:
            self.update_timer.start()
            QTimer.singleShot(5000, self.look_for_update)
        self.edit_timer = QTimer(self, interval=200)
        self.edit_timer.timeout.connect(self.check_edits)
        QApplication.clipboard().dataChanged.connect(self.clipboard_changed)
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _: self.restyle()) \
            if hasattr(QGuiApplication.styleHints(), "colorSchemeChanged") else None

    # ---------------------------------------------------------------- building
    def build(self):
        box = QVBoxLayout(self)
        box.setContentsMargins(1, 1, 1, 1)
        box.setSpacing(0)
        self.strip = Strip()
        self.strip.setObjectName("strip")
        self.strip.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.tux = QLabel()
        self.tabs = Tabs()
        self.tabs.setMovable(True)
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.setUsesScrollButtons(False)
        self.tabs.setIconSize(QSize(20, 20))
        self.tabs.currentChanged.connect(self.tab_changed)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.plus = self.tool("plus", "New tab (Ctrl+T)", lambda: self.new_tab(
            core.HOME if self.settings["start"] == "last" else self.start_place()), size=16)
        self.win = [self.tool("min", "Minimize", self.showMinimized, size=16),
                    self.tool("max", "Maximize", self.toggle_max, size=16), self.tool("x", "Close", self.close, size=16)]
        line = row(self.tux, self.tabs, self.plus, None, gap=4, margins=(12, 6, 0, 0))
        for b in self.win:
            b.setObjectName("winx" if b is self.win[2] else "win")
            b.setFixedSize(44, 34)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setVisible(not self.settings["frame"])
            line.addWidget(b)
        line.setSpacing(0)
        self.strip.setLayout(line)
        box.addWidget(self.strip)
        if root.active:
            warn = QFrame()
            warn.setObjectName("root")
            warn.setLayout(row(label("This window is open as root. Changes here can affect the whole computer.", wrap=True), margins=(14, 7, 14, 7)))
            box.addWidget(warn)

        self.b_back = self.tool("back", "Back (Alt+Left)", self.go_back)
        self.b_fwd = self.tool("fwd", "Forward (Alt+Right)", self.go_forward)
        self.b_up = self.tool("up", "Up one folder (Alt+Up)", self.go_up)
        self.b_refresh = self.tool("refresh", "Refresh (F5)", self.refresh)
        self.address = Address(self)
        self.address.go.connect(self.typed)
        field = QFrame()
        field.setObjectName("field")
        field.setFixedHeight(38)
        self.find = QLineEdit()
        self.find.setAccessibleName("Search")
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(lambda _: self.find_timer.start())
        self.find.returnPressed.connect(self.search_now)
        self.find.installEventFilter(self)
        self.find_timer = QTimer(self, singleShot=True, interval=450)
        self.find_timer.timeout.connect(self.search_now)
        self.find_icon = QLabel()
        field.setLayout(row(self.find_icon, self.find, margins=(10, 0, 4, 0)))
        field.setFixedWidth(240)
        box.addLayout(row(self.b_back, self.b_fwd, self.b_up, self.b_refresh, self.address, field, gap=4,
                          margins=(10, 8, 10, 6)))

        tools = QFrame()
        tools.setObjectName("tools")

        def rule():
            line = QFrame()
            line.setObjectName("rule")
            line.setFixedSize(1, 22)
            return line
        self.b_new = self.tool("new", "Make a new folder or file", None, "grn", "New")
        self.b_new.setMenu(self.live_menu(self.fill_new))
        self.b_cut = self.tool("cut", "Cut (Ctrl+X)", lambda: self.clip(True), "org")
        self.b_copy = self.tool("copy", "Copy (Ctrl+C)", lambda: self.clip(False), "acc")
        self.b_paste = self.tool("paste", "Paste (Ctrl+V)", self.paste, "grn")
        self.b_rename = self.tool("rename", "Rename (F2)", self.rename, "vio")
        self.b_delete = self.tool("delete", "Move to Trash (Delete)", self.delete, "red")
        self.b_restore = self.tool("restore", "Put back where it was", self.restore, "grn", "Restore")
        self.b_empty = self.tool("delete", "Delete everything in the Trash for good", self.empty_trash, "red", "Empty Trash")
        self.b_extract = self.tool("extract", "Unpack this archive into this folder", self.extract_here, "org", "Extract")
        self.b_color = self.tool("", "Change the color of the selected folders", None, "ink", "Folder color")
        self.b_color.setIcon(icons.icon("folder", "orange"))
        self.b_color.clicked.connect(self.color_menu)
        self.b_sort = self.tool("sort", "Sort", None, "acc", "Sort")
        self.b_sort.setMenu(self.live_menu(self.fill_sort))
        self.b_view = self.tool("view", "Change how files are shown", None, "vio", "View")
        self.b_view.setMenu(self.live_menu(self.fill_view))
        self.b_more = self.tool("more", "More options", None, "ink")
        self.b_more.setMenu(self.live_menu(self.fill_more))
        for b in (self.b_new, self.b_sort, self.b_view, self.b_more):
            b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.b_sides = self.tool("split", "Two folders side by side (Ctrl+Shift+S)", self.toggle_sides, "acc", "Side by side")
        self.b_sides.setCheckable(True)
        self.b_preview = self.tool("pane", "Show or hide the preview (Alt+P)", self.toggle_preview, "acc", "Preview")
        self.b_preview.setCheckable(True)
        self.b_preview.setChecked(self.settings["preview"])
        tools.setLayout(row(self.b_new, rule(), self.b_restore, self.b_empty, self.b_cut, self.b_copy, self.b_paste,
                            self.b_rename, self.b_delete, rule(), self.b_extract, self.b_color, self.b_sort, self.b_view, self.b_more, None,
                            self.b_sides, self.b_preview, gap=2, margins=(10, 0, 10, 7)))
        self.words_buttons = [self.b_color, self.b_sort, self.b_view, self.b_sides, self.b_preview]
        box.addWidget(tools)

        self.split = QSplitter()
        self.split.setHandleWidth(1)
        self.split.setChildrenCollapsible(False)
        self.stack = QStackedWidget()
        self.side = Side(self)
        self.preview = Preview(self)
        self.preview.setVisible(self.settings["preview"])
        for w in (self.side, self.stack, self.preview):
            self.split.addWidget(w)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([212, 720, 256])
        box.addWidget(self.split, 1)

        self.update_bar = QFrame()
        self.update_bar.setObjectName("update")
        self.update_words, self.update_version = label("", wrap=True), updates.Found()
        get, skip = QPushButton("Update now"), QPushButton("Not now")
        get.setObjectName("go")
        get.clicked.connect(lambda: Update(self, self.update_version).exec())
        skip.clicked.connect(self.skip_update)
        self.update_bar.setLayout(row(self.update_words, None, get, skip, margins=(14, 7, 10, 7)))
        self.update_bar.hide()
        box.addWidget(self.update_bar)

        self.edit_bars = QVBoxLayout()
        self.edit_bars.setSpacing(0)
        box.addLayout(self.edit_bars)

        self.progress = QFrame()
        self.progress.setObjectName("progress")
        self.progress_words = label()
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        stop = QPushButton("Stop")
        stop.clicked.connect(self.stop_job)
        self.progress.setLayout(row(self.progress_words, self.progress_bar, stop, gap=14, margins=(14, 7, 10, 7)))
        self.progress_words.setMinimumWidth(320)
        self.progress.hide()
        self.progress_timer = QTimer(self, singleShot=True, interval=500)
        self.progress_timer.timeout.connect(lambda: self.progress.setVisible(bool(self.runner.job)))
        box.addWidget(self.progress)

        status = QFrame()
        status.setObjectName("status")
        self.status, self.status_picked, self.status_free = label(), label(), label()
        status.setLayout(row(self.status, self.status_picked, None, self.status_free, gap=18, margins=(14, 4, 14, 4)))
        box.addWidget(status)
        self.toast = Toast(self)

        for keys, act in (("Alt+Left", self.go_back), ("Backspace", self.go_back), ("Alt+Right", self.go_forward),
                          ("Alt+Up", self.go_up), ("F5", self.refresh), ("Ctrl+T", lambda: self.new_tab(self.pane().path)),
                          ("Ctrl+W", lambda: self.close_tab(self.tabs.currentIndex())),
                          ("Ctrl+Shift+T", self.reopen_tab), ("Ctrl+Shift+S", self.toggle_sides), ("F6", self.other_side), ("Shift+F4", self.terminal_here),
                          ("Ctrl+Tab", lambda: self.next_tab(1)), ("Ctrl+Shift+Tab", lambda: self.next_tab(-1)),
                          ("Ctrl+L", self.address.edit), ("Alt+D", self.address.edit), ("Ctrl+F", self.find.setFocus),
                          ("F3", self.find.setFocus), ("Ctrl+N", lambda: open_window(self.pane().path)),
                          ("Ctrl+Shift+N", self.make_folder), ("Ctrl+X", lambda: self.clip(True)),
                          ("Ctrl+C", lambda: self.clip(False)), ("Ctrl+V", self.paste), ("Ctrl+Z", self.undo),
                          ("Ctrl+A", lambda: self.pane().view().selectAll()),
                          ("Ctrl+Shift+A", self.invert), ("F2", self.rename), ("Delete", self.delete),
                          ("Ctrl+H", lambda: self.flip("hidden")), ("Alt+P", self.toggle_preview),
                          ("Alt+Return", self.properties), ("F1", self.open_guide)):
            action = QAction(self)
            action.setShortcut(QKeySequence(keys))
            action.triggered.connect(lambda _=False, a=act: a())
            self.addAction(action)

    def tool(self, icon, tip, act, color="ink", text="", size=20):
        b = QToolButton()
        b.tool_look = (icon, color)
        b.setToolTip(tip)
        b.setAccessibleName(text or tip.split(" (")[0])
        b.setIconSize(QSize(size, size))
        if text:
            b.setText(text)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        if act:
            b.clicked.connect(lambda _=False: act())
        return b

    def restyle(self):
        theme = self.settings["theme"]
        if theme == "system":
            hints = QGuiApplication.styleHints()
            dark = hints.colorScheme() == Qt.ColorScheme.Dark if hasattr(hints, "colorScheme") else system_dark
        else:
            dark = theme == "dark"
        c = self.colors = style.DARK if dark else style.LIGHT
        QApplication.setPalette(style.palette(c))
        QApplication.instance().setStyleSheet(style.sheet(c, not self.backdrop.isNull()))
        for b in self.findChildren(QToolButton):
            look = getattr(b, "tool_look", None)
            if look and look[0]:
                b.setIcon(icons.tool(look[0], c[look[1]], c["off"]))
        self.find_icon.setPixmap(icons.tool("find", c["acc"]).pixmap(18, 18))
        self.tux.setPixmap(icons.pixmap("tux", size=26, ratio=self.devicePixelRatioF()))
        for i in range(self.tabs.count()):
            self.close_button(i)
        for pane in self.panes():
            pane.model.redraw()
        if self.current:
            self.side.rebuild()
            self.selection_changed(self.pane())

    # ---------------------------------------------------------------- the frame we draw ourselves
    def _edges(self, at):
        if self.settings["frame"] or self.isMaximized() or self.isFullScreen():
            return Qt.Edge(0)
        e, n = Qt.Edge(0), self.EDGE
        if at.x() < n:
            e |= Qt.Edge.LeftEdge
        elif at.x() >= self.width() - n:
            e |= Qt.Edge.RightEdge
        if at.y() < n:
            e |= Qt.Edge.TopEdge
        elif at.y() >= self.height() - n:
            e |= Qt.Edge.BottomEdge
        return e

    def edge_event(self, event):
        """Called for every mouse event in this window. True if it was used to resize."""
        if event.type() not in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress):
            return False
        if event.type() == QEvent.Type.MouseMove and event.buttons():
            return False
        edges = self._edges(self.mapFromGlobal(event.globalPosition().toPoint()))
        L, R, T, B = Qt.Edge.LeftEdge, Qt.Edge.RightEdge, Qt.Edge.TopEdge, Qt.Edge.BottomEdge
        S = Qt.CursorShape
        shape = S.SizeFDiagCursor if edges in (L | T, R | B) else S.SizeBDiagCursor if edges in (R | T, L | B) else \
            S.SizeHorCursor if edges in (L, R) else S.SizeVerCursor if edges in (T, B) else None
        if event.type() == QEvent.Type.MouseMove:
            now = QApplication.overrideCursor()
            if shape is None:
                if now:
                    QApplication.restoreOverrideCursor()
            elif not now:
                QApplication.setOverrideCursor(QCursor(shape))
            elif now.shape() != shape:
                QApplication.changeOverrideCursor(QCursor(shape))
            return False
        if shape is not None and event.button() == Qt.MouseButton.LeftButton:
            QApplication.restoreOverrideCursor()
            return self.windowHandle().startSystemResize(edges)
        return False

    def leaveEvent(self, event):
        while QApplication.overrideCursor():
            QApplication.restoreOverrideCursor()
        super().leaveEvent(event)

    def toggle_max(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.toast.place()
        wide = self.width() > 900
        for b in self.words_buttons:
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if wide else
                                 Qt.ToolButtonStyle.ToolButtonIconOnly)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.BackButton:
            self.go_back()
        elif event.button() == Qt.MouseButton.ForwardButton:
            self.go_forward()
        super().mousePressEvent(event)

    def closeEvent(self, event):
        if self.runner.job or self.runner.queue:
            answer = QMessageBox.question(self, "Still working", "Files are still being copied or moved. Stop now and close?\n\n"
                                          "Anything already finished stays, and nothing is left half copied.")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.runner.queue.clear()
            if self.runner.job:
                self.runner.job.cancelled = True
                self.setEnabled(False)
                self.runner.ended.connect(lambda *_: self.close())
                event.ignore()
                return
        if any(e.copy for e in self.edits):
            names = "\n".join(e.path for e in self.edits if e.copy)
            answer = QMessageBox.question(self, "Still editing as root", f"Close now? You are still editing:\n\n{names}\n\nWhat you have saved so far is "
                                          "kept. Anything you save after closing won't reach the real file.")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        for e in self.edits:
            e.finish()
        for s in list(self.spaces):
            s.close()
        self.tab_timer.stop()
        self.settings["last"] = self.pane().path
        self.settings["tabs"], self.settings["tab"] = self.open_tabs(), self.tabs.currentIndex()
        if not self.isMaximized():
            self.settings["geometry"] = f"{self.width()}x{self.height()}"
        self.settings.save()
        for pane in self.panes():
            pane.token += 1                     # stops searches
        if self in windows:
            windows.remove(self)
        event.accept()

    # ---------------------------------------------------------------- tabs and going places
    def panes(self):
        return [p for i in range(self.stack.count()) for p in self.stack.widget(i).panes]

    def pane(self):
        return self.current

    def tab_of(self, pane):
        return next((i for i in range(self.tabs.count()) if pane in self.tabs.tabData(i).panes), -1)

    def holder(self):
        return self.stack.currentWidget()

    def close_button(self, i):
        b = QToolButton()
        b.setIcon(icons.tool("x", self.colors["ink"], size=14))
        b.setIconSize(QSize(14, 14))
        b.setAccessibleName("Close tab")
        b.setToolTip("Close tab (Ctrl+W)")
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        holder = self.tabs.tabData(i)
        b.clicked.connect(lambda: self.close_tab(self.tab_of(holder.active)))
        self.tabs.setTabButton(i, QTabBar.ButtonPosition.RightSide, b)

    def new_tab(self, *paths, at=None):
        """A tab with one folder, or two side by side."""
        panes = [Pane(self, p) for p in paths]
        holder = Holder(self, panes)
        self.stack.addWidget(holder)
        self.tabs.blockSignals(True)
        i = self.tabs.addTab("") if at is None else self.tabs.insertTab(at, "")
        self.tabs.setTabData(i, holder)
        self.tabs.setCurrentIndex(i)
        self.tabs.blockSignals(False)
        self.close_button(i)
        self.tab_changed(i)
        for pane in panes:
            pane.show_place()
        self.name_tab(panes[0])
        return panes

    def tab_changed(self, i):
        holder = self.tabs.tabData(i)
        if holder:
            self.stack.setCurrentWidget(holder)
            self.use(holder.active)

    def use(self, pane):
        """Makes this the pane that the buttons, the address and the keyboard work on."""
        self.find_timer.stop()
        self.current = self.holder().active = pane
        self.holder().mark()
        self.b_sides.setChecked(len(self.holder().panes) > 1)
        self.find.blockSignals(True)
        self.find.setText(pane.words)
        self.find.blockSignals(False)
        pane.arrange()
        self.show_where()
        pane.focus()

    def next_tab(self, step):
        self.tabs.setCurrentIndex((self.tabs.currentIndex() + step) % self.tabs.count())

    def close_tab(self, i):
        if i < 0:
            return
        if self.tabs.count() == 1:
            self.close()
            return
        holder = self.tabs.tabData(i)
        for pane in holder.panes:
            pane.token += 1
        self.closed = [*self.closed, (i, [(p.path, p.back[-50:], p.fwd[-50:]) for p in holder.panes])][-20:]
        self.tabs.removeTab(i)
        self.stack.removeWidget(holder)
        holder.deleteLater()
        self.tab_changed(self.tabs.currentIndex())

    def reopen_tab(self):
        while self.closed:
            i, was = self.closed.pop()
            was = [x for x in was if self.there(x[0])]
            if was:
                for pane, (_, back, fwd) in zip(self.new_tab(*(x[0] for x in was), at=min(i, self.tabs.count())), was):
                    pane.back[:], pane.fwd[:] = back, fwd
                return self.show_where()
        self.toast.say("There is no closed tab to bring back.")

    def close_others(self, i):
        keep = self.tabs.tabData(i)
        for n in range(self.tabs.count() - 1, -1, -1):
            if self.tabs.tabData(n) is not keep:
                self.close_tab(n)

    def tab_menu(self, i, at):
        menu, holder = QMenu(self), self.tabs.tabData(i)
        self.add(menu, "Duplicate tab", lambda: self.new_tab(*(p.path for p in holder.panes)))
        self.add(menu, "Close tab", lambda: self.close_tab(i), "Ctrl+W")
        self.add(menu, "Close other tabs", lambda: self.close_others(i), "", self.tabs.count() > 1)
        menu.addSeparator()
        self.add(menu, "Reopen closed tab", self.reopen_tab, "Ctrl+Shift+T", bool(self.closed))
        menu.exec(at)

    def open_tabs(self):
        return [[p.path for p in self.tabs.tabData(i).panes] for i in range(self.tabs.count())]

    def keep_tabs(self):
        """Written down as they change, in case the computer is switched off. Other windows' settings are left alone."""
        s = core.Settings()
        s.set(tabs=self.open_tabs(), tab=self.tabs.currentIndex())

    def start_tabs(self):
        """The tabs from last time, if that was asked for and any are still there."""
        if self.settings["start"] != "tabs" or root.active:
            return False
        at = self.settings["tab"]
        go = None
        for n, paths in enumerate(self.settings["tabs"][:40]):
            paths = [p for p in paths if isinstance(p, str) and self.there(p)][:2] if isinstance(paths, list) else []
            if paths:
                self.new_tab(*paths)
                if n <= at:
                    go = self.tabs.currentIndex()
        if self.tabs.count():
            self.tabs.setCurrentIndex(go or 0)
        return bool(self.tabs.count())

    # ---------------------------------------------------------------- two folders side by side
    def toggle_sides(self):
        if len(self.holder().panes) > 1:
            self.close_side(self.holder().other(self.pane()))
        else:
            self.open_side(self.pane().path)

    def open_side(self, path):
        """Shows a folder on the other side, adding that side if there is only one."""
        holder, other = self.holder(), self.holder().other(self.pane())
        if other:
            self.use(other)
            return self.go(path)
        pane = Pane(self, path)
        holder.put(pane)
        pane.show_place()
        self.use(pane)

    def close_side(self, pane):
        holder = self.holder()
        if pane not in holder.panes or len(holder.panes) < 2:
            return
        pane.token += 1
        holder.drop(pane)
        self.use(holder.active)

    def other_side(self):
        other = self.holder().other(self.pane())
        if other:
            self.use(other)

    def touched(self, who):
        """A click or a key somewhere in the window: the side it happened in becomes the one in use."""
        while who and not isinstance(who, Half):
            who = who.parentWidget()
        if who and who.pane is not self.current and self.holder() and who.pane in self.holder().panes:
            self.use(who.pane)

    def folder_look(self, path):
        if path in core.SPECIAL:
            return ({core.PC: "pc", core.NET: "net", core.TRASH: "trash"}[path],)
        for d in self.drives:
            if d.mount == path:
                from .parts import drive_look
                return drive_look(d, self.settings)
        name = os.path.basename(path)
        return icons.look_of(core.Entry(name, path, True, 0, 0, False,
                                        color=core.read_tag(path, core.COLOR, self.settings),
                                        icon=core.read_tag(path, core.ICON, self.settings)), self.dirs)

    def name_tab(self, pane):
        i = self.tab_of(pane)
        if i >= 0:
            holder = self.tabs.tabData(i)
            holder.mark()
            name = "  |  ".join(core.place_name(p.path, self.drives, self.settings["letters"]) for p in holder.panes)
            self.tabs.setTabText(i, name.replace("&", "&&").replace("\n", " "))
            self.tabs.setTabIcon(i, icons.icon(*self.folder_look(holder.active.path)))
            self.tabs.setTabToolTip(i, "\n".join(p.path for p in holder.panes if p.path not in core.SPECIAL))

    def show_where(self):
        pane, s = self.pane(), self.settings
        self.name_tab(pane)
        name = core.place_name(pane.path, self.drives, s["letters"])
        self.setWindowTitle(f"{name} - SMC Explorer" + (" (root)" if root.active else ""))
        self.address.show_path(core.crumbs(pane.path, self.drives, s["letters"]))
        self.find.setPlaceholderText(f"Search {name}")
        self.b_back.setEnabled(bool(pane.back))
        self.b_fwd.setEnabled(bool(pane.fwd))
        self.b_up.setEnabled(core.parent(pane.path, self.drives) is not None)
        self.side.mark()
        self.selection_changed(pane)
        if s["start"] == "tabs" and not root.active:
            self.tab_timer.start()

    def place_changed(self, pane):
        if pane is self.pane():
            self.selection_changed(pane)

    def visit(self, path, select=None):
        pane = self.pane()
        pane.path = path
        self.find.blockSignals(True)
        self.find.clear()
        self.find.blockSignals(False)
        self.find_timer.stop()
        pane.show_place()
        if select:
            pane.want = [select]
        self.show_where()
        pane.focus()

    def go(self, path, select=None):
        pane = self.pane()
        if path == pane.path and not pane.words:
            return
        if path != pane.path:
            pane.back.append(pane.path)
            pane.fwd.clear()
        self.visit(path, select)

    def go_back(self):
        pane = self.pane()
        if pane.back:
            was = pane.path
            pane.fwd.append(was)
            self.visit(pane.back.pop(), was)

    def go_forward(self):
        pane = self.pane()
        if pane.fwd:
            pane.back.append(pane.path)
            self.visit(pane.fwd.pop())

    def go_up(self):
        up = core.parent(self.pane().path, self.drives)
        if up:
            self.go(up, self.pane().path)

    def refresh(self):
        self.dirs = core.user_dirs()
        self.mounted = None
        self.check_drives()
        pane = self.pane()
        pane.search(pane.words) if pane.words else pane.load(True)

    def typed(self, text):
        """An address that was typed, or a folder button that was clicked."""
        if text in core.SPECIAL:
            return self.go(text)
        special = {v.lower(): k for k, v in core.SPECIAL.items() if k != core.NET or not root.active} | {"home": core.HOME}
        if text.lower() in special:
            return self.go(special[text.lower()])
        if text.startswith("file://"):
            text = QUrl(text).toLocalFile()
        path = os.path.expanduser(text)
        if not os.path.isabs(path) and self.pane().real():
            path = os.path.join(self.pane().path, path)
        path = os.path.normpath(path)
        if os.path.isdir(path):
            self.go(path)
        elif os.path.lexists(path):
            self.go(os.path.dirname(path), path)
        else:
            self.toast.say(f"Can't find “{text}”. Check the spelling.")

    def search_now(self):
        self.find_timer.stop()
        words, pane = self.find.text().strip(), self.pane()
        if words != pane.words and pane.path != core.NET:
            pane.search(words)
            self.selection_changed(pane)

    def eventFilter(self, who, event):
        if who is self.find and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self.find.clear()
                self.search_now()
                self.pane().focus()
                return True
            if event.key() == Qt.Key.Key_Down:
                self.pane().focus()
                return True
        return False

    # ---------------------------------------------------------------- drives
    def check_drives(self):
        now = core.fingerprint()
        if now == self.mounted:
            return
        self.mounted = now

        def found(drives):
            if drives == self.drives and self.side.count():
                return
            self.drives = drives
            self.side.rebuild()
            for pane in self.panes():
                top = ops.share_of(pane.path)
                if pane.path in (core.PC, core.NET):
                    pane.load()
                elif top and all(d.mount != top for d in drives) or not top and pane.real() and not os.path.isdir(pane.path):
                    pane.reload()
                self.name_tab(pane)
            self.show_where()
        background(core.drives, found, lambda _: self.side.rebuild())

    def drive_at(self, path):
        return next((d for d in self.drives if d.mount and d.mount == path), None)

    def new_window(self, path):
        open_window(path)

    def drive_rows(self, d):
        """The right-click menu of a drive, wherever it is shown."""
        rows = [("Open", lambda: self.go(d.mount) if d.mount else self.open_drive(d)),
                ("Open in new tab", lambda: self.new_tab(d.mount) if d.mount else self.open_drive(d, self.new_tab)),
                ("Open in new window", lambda: self.new_window(d.mount) if d.mount else self.open_drive(d, self.new_window))]
        if d.removable and d.mount and d.device:
            rows.append(("Safely remove", lambda: self.eject(d)))
        if d.network and ops.share_of(d.mount):
            rows.append(("Disconnect", lambda: self.disconnect_from(d)))
        if d.mount:
            rows.append(("What's using space…", lambda: self.space_in(d.mount)))
        return [*rows, ("Change drive icon…", lambda: choose_drive_icon(self, d, self)), ("Properties", lambda: self.properties_of(d.mount, d))]

    def properties_of(self, path, drive=None):
        """For a place rather than something selected: a drive, or a folder in the sidebar."""
        drive = drive or self.drive_at(path)
        try:
            chosen = [core.make_entry(path, core.place_name(path, self.drives), self.settings)] if path and not (drive and drive.network) else []
        except OSError as e:
            return self.trouble(ops.explain(e, path))
        Properties(self, chosen, drive=drive).exec()

    def set_drive_icon(self, drive, value):
        for w in windows:                               # all of them show it, and none puts the old one back when it saves
            if value:
                w.settings["drive_icons"][drive.key()] = value
            else:
                w.settings["drive_icons"].pop(drive.key(), None)
            w.side.rebuild()
            for pane in w.panes():
                if pane.path in (core.PC, core.NET):
                    pane.load()
                w.name_tab(pane)
            w.show_where()
        self.settings.save()

    def open_drive(self, drive, then=None):
        self.toast.say(f"Opening {drive.name}…")

        def opened(where):
            self.toast.hide()
            self.mounted = None
            self.check_drives()
            (then or self.go)(where)
        background(lambda: core.open_drive(drive.device), opened, lambda e: self.trouble(str(e)))

    def eject(self, drive):
        if self.runner.job:
            return self.toast.say("Wait until the files have finished copying, then try again.")
        self.leave(drive.mount, core.PC)
        self.toast.say(f"Finishing with {drive.name}…")
        background(lambda: core.eject(drive.device), lambda _: self.toast.say(f"You can unplug {drive.name} now."),
                   lambda e: (self.toast.hide(), self.trouble(str(e))))

    # ---------------------------------------------------------------- what is selected
    def can_write(self):
        return self.pane().real() and not self.pane().words

    def selection_changed(self, pane):
        if pane is not self.pane():
            return
        chosen, trash = pane.selected(), pane.path == core.TRASH
        some = bool(chosen)
        for b in (self.b_cut, self.b_copy, self.b_delete):
            b.setEnabled(some)
        self.b_rename.setEnabled(some)
        self.b_paste.setEnabled(self.can_write() and bool(paths_in(QApplication.clipboard().mimeData())))
        self.b_new.setEnabled(self.can_write())
        self.b_color.setEnabled(any(e.folder for e in chosen))
        for b in (self.b_cut, self.b_copy, self.b_paste, self.b_rename, self.b_delete):
            b.setVisible(not trash)
        packed = self.packed(chosen)
        self.b_extract.setVisible(packed and not trash)
        self.b_color.setVisible(not packed and not trash)
        self.b_restore.setVisible(trash)
        self.b_restore.setEnabled(some)
        self.b_empty.setVisible(trash)
        self.b_empty.setEnabled(bool(pane.model.all))
        shown = len(pane.model.rows)
        self.status.setText("" if pane.blocked or pane.path in (core.PC, core.NET) and not pane.words else
                            f"{core.count_text(shown, 'match' if shown == 1 else 'matche')}" if pane.words else
                            core.count_text(shown))
        size = sum(e.size for e in chosen)
        self.status_picked.setText(f"{len(chosen):,} selected" + (f", {core.size_text(size)}" if size else "") if some else "")
        self.status_free.setText(f"{core.size_text(pane.free)} free" if pane.real() and pane.free is not None else "")
        if self.preview.isVisible() or self.settings["preview"]:
            self.preview.show_items(chosen)

    def open_entries(self, chosen, here=False):
        if len(chosen) > 12:
            answer = QMessageBox.question(self, "Open many", f"Open all {len(chosen)} items at once?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        if any(e.trashed for e in chosen):
            return self.toast.say("Restore it from the Trash to open it.")
        folders = [e for e in chosen if e.folder]
        for e in chosen:
            if e.broken:
                self.toast.say(f"“{e.name}” points to something that's no longer there.")
            elif not e.folder and not self.run_program(e) and not self.open_file(e.path):
                self.toast.say(f"No app is set up to open “{e.name}”. Try right-click, Open with.")
        if len(folders) == 1 and (here or not self.settings["new_tabs"] or len(self.holder().panes) > 1):
            self.go(folders[0].path)
        else:
            for e in folders:
                self.new_tab(e.path)

    def run_program(self, e):
        """For a file that can run as a program: asks what to do with it. False when it should just be opened, like any other."""
        kind = "" if root.active else facts.program(e.path)
        if not kind:
            return False
        if not os.access(e.path, os.X_OK):
            if kind == "script" or self.likely_apps(e.path)[1]:
                return False                        # a script opens in the text editor, as it always did
            box = QMessageBox(QMessageBox.Icon.Question, "Run program", f"“{e.name}” is a program, but it isn't allowed to run yet.", parent=self)
            box.setInformativeText("If you trust it, open its permissions and tick “Allow executing file as a program”.")
            show = box.addButton("Open permissions", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() is show:
                Properties(self, [e], "Permissions").exec()
            return True
        box = QMessageBox(QMessageBox.Icon.Question, "Run program", f"Do you want to run “{e.name}”?", parent=self)
        box.setInformativeText("It can do anything you can do on this computer, so only run it if you trust where it came from.")
        run = box.addButton("Run", QMessageBox.ButtonRole.AcceptRole)
        shown = box.addButton("Run in a terminal", QMessageBox.ButtonRole.AcceptRole) if core.terminal() else None
        view = box.addButton("Open to read", QMessageBox.ButtonRole.ActionRole) if kind == "script" else None
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.exec()
        if box.clickedButton() is view and view:
            return False
        if box.clickedButton() in (run, shown):
            try:
                core.run_file(e.path, box.clickedButton() is shown)
            except OSError as error:
                self.trouble(f"“{e.name}” couldn't be started." if not isinstance(error, PermissionError) else
                             f"“{e.name}” couldn't be started. The drive it's on may not allow running programs. Try copying it to your home folder.")
        return True

    # ---------------------------------------------------------------- menus
    def live_menu(self, fill):
        menu = QMenu(self)
        menu.aboutToShow.connect(lambda: (menu.clear(), fill(menu)))
        return menu

    def pop_menu(self, rows, under=None, at=None):
        menu = QMenu(self)
        for words, act in rows:
            self.add(menu, words, act)
        menu.exec(at or under.mapToGlobal(under.rect().bottomLeft()))

    def picture(self, words):
        name = icons.MENU.get(words)
        return icons.tool(name, self.colors["ink"], self.colors["off"]) if name else QIcon()

    def submenu(self, menu, words):
        return menu.addMenu(self.picture(words), words)

    def add(self, menu, words, act, keys="", on=True, tick=None):
        a = menu.addAction(words.replace("&", "&&") + (f"\t{keys}" if keys else ""), act)
        a.setEnabled(on)
        a.setIcon(self.picture(words) if tick is None else QIcon())
        if tick is not None:
            a.setCheckable(True)
            a.setChecked(tick)
        return a

    def fill_new(self, menu):
        self.add(menu, "Folder", self.make_folder, "Ctrl+Shift+N")
        menu.addSeparator()
        self.add(menu, "Text file", lambda: self.make_file("New text file.txt"))
        self.add(menu, "Document", lambda: self.make_file("New document.docx", blank_document()))
        templates = Path(core.HOME, "Templates")
        try:
            found = sorted(p for p in templates.iterdir() if p.is_file() and not p.name.startswith("."))[:15]
        except OSError:
            found = []
        if found:
            menu.addSeparator()
        for p in found:
            self.add(menu, p.stem, lambda p=p: self.make_file(p.name, p.read_bytes()))

    def fill_sort(self, menu):
        s = self.settings
        for key, words in SORTS.items():
            self.add(menu, words, lambda k=key: self.set_sort(k, s["descending"]), tick=s["sort"] == key)
        menu.addSeparator()
        self.add(menu, "Ascending", lambda: self.set_sort(s["sort"], False), tick=not s["descending"])
        self.add(menu, "Descending", lambda: self.set_sort(s["sort"], True), tick=s["descending"])

    def fill_view(self, menu):
        s = self.settings
        for key, shape in VIEWS.items():
            self.add(menu, shape[0], lambda k=key: self.set_view(k), tick=s["view"] == key)
        menu.addSeparator()
        self.add(menu, "Hidden files", lambda: self.flip("hidden"), "Ctrl+H", tick=s["hidden"])
        self.add(menu, "File name extensions", lambda: self.flip("extensions"), tick=s["extensions"])
        self.add(menu, "Drive letters", lambda: self.flip("letters"), tick=s["letters"])

    def fill_more(self, menu):
        pane = self.pane()
        listed = pane.currentWidget() in (pane.details, pane.icons)
        self.add(menu, "Undo", self.undo, "Ctrl+Z", bool(self.steps))
        menu.addSeparator()
        self.add(menu, "Select all", lambda: pane.view().selectAll(), "Ctrl+A", listed)
        self.add(menu, "Select none", lambda: pane.view().clearSelection(), "", bool(pane.selected()))
        self.add(menu, "Invert selection", self.invert, "Ctrl+Shift+A", listed)
        menu.addSeparator()
        self.add(menu, "Properties", self.properties, "Alt+Enter", bool(pane.selected()) or pane.real())
        self.add(menu, "Options", lambda: Options(self).exec())
        menu.addSeparator()
        self.add(menu, "New window", lambda: open_window(pane.path), "Ctrl+N")
        self.add(menu, "Reopen closed tab", self.reopen_tab, "Ctrl+Shift+T", bool(self.closed))
        menu.addSeparator()
        if not root.active:
            self.add(menu, "Open terminal here", self.terminal_here, "Shift+F4", pane.real())
        self.add(menu, "What's using space…", lambda: self.space_in(pane.path if pane.real() else "/"))
        if not root.active:
            self.add(menu, "Connect to a shared folder…", self.connect_to)
        menu.addSeparator()
        self.add(menu, "User guide (PDF)", self.open_guide, "F1")
        if not root.active:
            self.add(menu, "Check for updates", lambda: self.about(True))
        self.add(menu, "About SMC Explorer", self.about)

    def color_menu(self):
        chosen = [e for e in self.pane().selected() if e.folder]
        if chosen:
            box = QDialog(self, Qt.WindowType.Popup)
            box.setLayout(swatches(self, chosen, 5, box.close))
            box.move(self.b_color.mapToGlobal(self.b_color.rect().bottomLeft()))
            box.show()
            self.color_box = box

    def item_menu(self, at, on_item):
        pane, menu = self.pane(), QMenu(self)
        chosen = pane.selected() if on_item else []
        add = lambda *a, **k: self.add(menu, *a, **k)
        if pane.path == core.TRASH:
            if chosen:
                add("Restore", self.restore)
                add("Delete for good…", self.delete_for_good)
                menu.addSeparator()
                add("Properties", self.properties, "Alt+Enter")
            else:
                add("Empty Trash…", self.empty_trash, on=bool(pane.model.all))
            menu.exec(at)
            return
        if not chosen:
            write = self.can_write()
            new = self.submenu(menu, "New")
            self.fill_new(new)
            new.setEnabled(write)
            add("Paste", self.paste, "Ctrl+V", self.b_paste.isEnabled())
            add("Undo", self.undo, "Ctrl+Z", bool(self.steps))
            menu.addSeparator()
            view, sort = self.submenu(menu, "View"), self.submenu(menu, "Sort")
            self.fill_view(view)
            self.fill_sort(sort)
            add("Refresh", self.refresh, "F5")
            add("Select all", pane.view().selectAll, "Ctrl+A")
            add("Invert selection", self.invert, "Ctrl+Shift+A")
            if pane.real():
                menu.addSeparator()
                if not root.active:
                    add("Open terminal here", self.terminal_here, "Shift+F4")
                add("What's using space…", lambda: self.space_in(pane.path))
                if self.rootable(pane.path):
                    add("Open this folder as root", lambda: self.open_as_root(pane.path, True))
                add("Properties", lambda: self.properties_of(pane.path), "Alt+Enter")
            menu.exec(at)
            return
        one = chosen[0] if len(chosen) == 1 else None
        add("Open", lambda: self.open_entries(chosen), "Enter")
        if one and one.folder:
            if self.settings["new_tabs"] and not self.holder().other(pane):
                add("Open in this tab", lambda: self.open_entries(chosen, True))
            else:
                add("Open in new tab", lambda: self.new_tab(one.path))
            add("Open in new window", lambda: open_window(one.path))
            add("Open side by side", lambda: self.open_side(one.path))
            if not root.active:
                add("Open terminal here", lambda: self.terminal_here(one.path))
        if self.packed(chosen):
            add("Extract here", self.extract_here)
            add("Extract to…", self.extract_to)
        if not any(e.folder for e in chosen):
            self.open_with(self.submenu(menu, "Open with"), chosen)
        if one and not one.broken and self.rootable(one.path):
            add("Open as root", lambda: self.open_as_root(one.path, one.folder))
        if pane.words and one:
            add("Show in its folder", lambda: self.go(os.path.dirname(one.path), one.path))
        menu.addSeparator()
        add("Cut", lambda: self.clip(True), "Ctrl+X")
        add("Copy", lambda: self.clip(False), "Ctrl+C")
        add("Copy path", lambda: QApplication.clipboard().setText("\n".join(e.path for e in chosen)))
        if one and one.folder:
            add("Paste into this folder", lambda: self.paste(one.path),
                on=bool(paths_in(QApplication.clipboard().mimeData())))
        other = self.holder().other(pane)
        if other and other.real() and not other.words and not other.blocked:
            paths = [e.path for e in chosen]
            add("Copy to the other side", lambda: self.transfer(paths, other.path, False))
            add("Move to the other side", lambda: self.transfer(paths, other.path, True))
        add("Compress to ZIP", self.compress)
        add("Compress to ZIP with a password…", lambda: self.compress(True))
        menu.addSeparator()
        add("Rename" if one else "Rename them all…", self.rename, "F2")
        add("Move to Trash", self.delete, "Delete")
        folders = [e for e in chosen if e.folder]
        if folders:
            menu.addSeparator()
            colors = self.submenu(menu, "Folder color")
            for name in icons.COLORS:
                a = colors.addAction(name.capitalize(), lambda n=name: self.paint_folders(folders, n))
                a.setIcon(icons.icon("folder", name))
            colors.addSeparator()
            self.add(colors, "Back to normal", lambda: self.paint_folders(folders, ""))
        if folders and len(folders) == len(chosen):
            add("Change icon…", lambda: choose_icon(self, folders, self))
        if one and not one.folder and not one.broken and one.ending in self.thumbs.TYPES:
            menu.addSeparator()
            add("Use as background", lambda: self.use_background(one.path))
        if one and one.folder:
            add("What's using space…", lambda: self.space_in(one.path))
            add("Unpin from sidebar" if one.path in self.settings["pins"] else "Pin to sidebar", lambda: self.pin(one.path))
        menu.addSeparator()
        add("Properties", self.properties, "Alt+Enter")
        menu.exec(at)

    def likely_apps(self, path):
        """(kind of file, the programs to suggest for it): the ones chosen before, then those that say they open it."""
        from PyQt6.QtCore import QMimeDatabase
        mime = QMimeDatabase().mimeTypeForFile(path)
        before = self.settings["opened_with"].get(mime.name(), [])
        found = [core.app_of(key, self.apps) for key in (before if isinstance(before, list) else []) if isinstance(key, str)]
        for kind in [mime.name(), *mime.aliases(), *mime.allAncestors()]:
            found += sorted((a for a in self.apps.values() if a.takes and kind in a.types), key=lambda a: a.name.lower())
        names, out = set(), []
        for a in found:
            if a and a.name not in names and len(out) < 12:
                names.add(a.name)
                out.append(a)
        return mime.name(), out

    def open_with(self, menu, chosen):
        kind, likely = self.likely_apps(chosen[0].path)
        paths = [e.path for e in chosen]
        for a in likely:
            menu.addAction(icons.app_icon(a.icon, self.colors["ink"]), a.name.replace("&", "&&"), lambda a=a: self.start_app(a, paths))
        if likely:
            menu.addSeparator()
        self.add(menu, "Find another app…", lambda: self.pick_app(paths))
        if likely and self.kind_words(paths[0]):
            always = self.submenu(menu, "Always open with")
            for a in likely:
                always.addAction(icons.app_icon(a.icon, self.colors["ink"]), a.name.replace("&", "&&"), lambda a=a: self.always_use(a, paths[0]))

    @staticmethod
    def kind_words(path):
        """What this kind of file is called, or "" if it isn't one that can be given a program for good."""
        from PyQt6.QtCore import QMimeDatabase
        mime = QMimeDatabase().mimeTypeForFile(path)
        return "" if root.active or mime.name() in ("application/octet-stream", "application/x-zerosize") or mime.name().startswith("inode/") else \
            mime.comment() or mime.name()

    def always_use(self, app, path):
        kind, words = self.likely_apps(path)[0], self.kind_words(path)

        def done(took):
            if took:
                self.toast.say(f"{app.name} now opens every file of this kind: {words}")
                background(core.apps, lambda found: setattr(self, "apps", found))
            else:
                self.trouble(f"Your desktop didn't accept {app.name} for this kind of file ({words}). You can still set it in your system's settings, "
                             "under default applications.")
        background(lambda: core.always(app, kind), done, lambda _: done(False))

    def pick_app(self, paths):
        kind, likely = self.likely_apps(paths[0])
        box = OpenWith(self, paths, likely)
        if box.exec() and box.picked and self.start_app(box.picked, paths) and not box.picked.key.startswith("file:"):
            before = self.settings["opened_with"]
            old = before.get(kind) if isinstance(before.get(kind), list) else []
            self.settings.set(opened_with={**before, kind: [box.picked.key, *(k for k in old if k != box.picked.key)][:4]})
        if box.picked and box.always.isChecked():
            self.always_use(box.picked, paths[0])

    def start_app(self, app, paths):
        if root.active:
            for path in paths:
                self.open_file(path, app)
            return True
        return self.launch(app, paths)

    def launch(self, app, paths):
        try:
            core.open_in(app, paths)
            return True
        except (OSError, ValueError):
            self.trouble(f"“{app.name}” couldn't be started.")

    # ---------------------------------------------------------------- terminal, and what takes up room
    def terminal_here(self, folder=""):
        folder = folder or self.pane().path
        if root.active:
            return
        if folder in core.SPECIAL:
            return self.toast.say("Open a folder first.")
        try:
            core.open_terminal(folder)
        except OSError:
            self.trouble("The terminal couldn't be opened in this folder." if core.terminal() else "No terminal program was found on this computer.")

    def space_in(self, path):
        for box in self.spaces:
            if box.top == path:
                box.raise_()
                return box.activateWindow()
        SpaceWindow(self, path).show()

    def show_item(self, path):
        """Goes to the folder something is in, and selects it."""
        folder, pane = os.path.dirname(path), self.pane()
        if folder == pane.path and not pane.words:
            pane.select([path])
        else:
            self.go(folder, path)
        self.activateWindow()
        if os.path.basename(path).startswith(".") and not self.settings["hidden"]:
            self.toast.say("It's hidden. Press Ctrl+H to show hidden files.")

    # ---------------------------------------------------------------- root
    def rootable(self, path):
        return root.available() and not ops.share_of(path)

    def open_outside(self, what):
        """Opens a path or a web address in its usual app, never as root."""
        if root.active:
            try:
                subprocess.Popen(["xdg-open", what], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 start_new_session=True, cwd="/", **root.person)
            except OSError:
                return False
            return True
        return QDesktopServices.openUrl(QUrl.fromLocalFile(what) if os.path.isabs(what) else QUrl(what))

    def open_file(self, path, app=None):
        """In a root window, a file the person couldn't change themselves is opened as a copy that is saved back."""
        if root.active:
            can = lambda how: subprocess.run(["test", how, path], cwd="/", **root.person).returncode == 0
            try:
                own = can("-r") and (can("-w") or os.path.getsize(path) > root.BIGGEST)
            except OSError:
                own = False
            if not own:
                self.edit_as_root(path, app)
                return True
        return self.launch(app, [path]) if app else self.open_outside(path)

    def open_as_root(self, path, folder):
        if not folder:
            return self.edit_as_root(path)
        try:
            p = root.start("folder", path, self.settings)
        except OSError:
            return self.trouble("That couldn't be opened as root.")
        timer = QTimer(self, interval=400)

        def look():
            code = p.poll()
            if code is None:
                return
            timer.stop()
            timer.deleteLater()
            self.root_ended(code)
        timer.timeout.connect(look)
        timer.start()

    def root_ended(self, code):
        if code == 126:
            self.toast.say("Nothing was opened, because the password window was closed.")
        elif code == 127:
            self.trouble("Your system didn't allow opening that as root.")
        elif code not in (0, -15):
            self.trouble("The root window closed unexpectedly.")

    def edit_as_root(self, path, app=None):
        if any(e.path == path for e in self.edits):
            return self.toast.say(f"“{os.path.basename(path)}” is already open. Press Done first to open it again.")
        try:
            e = root.Editing(path, self.settings)
        except OSError:
            return self.trouble("That couldn't be opened as root.")
        e.app, e.bar = app, None
        self.edits.append(e)
        self.edit_timer.start()

    def check_edits(self):
        for e in list(self.edits):
            while not e.said.empty():
                self.heard(e, e.said.get())
        if not self.edits:
            self.edit_timer.stop()

    def heard(self, e, said):
        name = os.path.basename(e.path)
        if "ready" in said:
            e.copy = said["ready"]
            done = QPushButton("Done")
            done.clicked.connect(e.finish)
            e.bar = QFrame()
            e.bar.setObjectName("update")
            e.bar.setLayout(row(label(f"You are editing “{name}” as root. Each time you save it, {e.path} is changed. Press Done when you have finished.",
                                      wrap=True), done, margins=(14, 7, 10, 7), gap=12))
            e.bar.layout().setStretch(0, 1)
            self.edit_bars.addWidget(e.bar)
            if e.app:
                self.launch(e.app, [e.copy])
            elif not self.open_outside(e.copy):
                kind, likely = self.likely_apps(e.copy)
                box = OpenWith(self, [e.copy], likely)
                if box.exec() and box.picked:
                    self.launch(box.picked, [e.copy])
        elif "saved" in said:
            self.toast.say(f"Saved “{name}” as root")
            self.pane().reload()
        elif "changed" in said:
            answer = QMessageBox.question(self, "Changed meanwhile", f"Something else has changed “{name}” since you opened it.\n\nReplace it with your "
                                          "version?")
            if answer == QMessageBox.StandardButton.Yes:
                e.tell("force")
        elif "error" in said:
            self.trouble(said["error"] + ("" if not e.copy else "\n\nYour version is still in the editor, but it isn't saved in the real file."))
            e.failed = not e.copy
        elif "left" in said:
            self.trouble(f"“{name}” wasn't changed. Your version was kept here:\n\n{said['left']}")
        elif "ended" in said:
            self.edits.remove(e)
            if e.bar:
                e.bar.deleteLater()
            elif not getattr(e, "failed", False):
                self.root_ended(said["ended"])

    # ---------------------------------------------------------------- the background picture
    def load_picture(self):
        path = "" if root.active else core.picture_path(self.settings)
        self.backdrop, self.backdrop_ready = QPixmap(path) if path else QPixmap(), {}

    def picture_for(self, size, ratio):
        """The picture filling this size, or None. The last size is kept, because scaling is slow."""
        if self.backdrop.isNull() or size.isEmpty():
            return None
        key = size.width(), size.height(), ratio
        if key not in self.backdrop_ready:
            want = size * ratio
            big = self.backdrop.scaled(want, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            cut = big.copy((big.width() - want.width()) // 2, (big.height() - want.height()) // 2, want.width(), want.height())
            cut.setDevicePixelRatio(ratio)
            self.backdrop_ready = {**dict([*self.backdrop_ready.items()][-1:]), key: cut}      # two, for side by side
        return self.backdrop_ready[key]

    def set_picture(self, name, strength):
        """Shows it in every window. Not saved yet, so Options can take it back."""
        for w in windows if self in windows else [self]:
            new = name != w.settings["picture"]
            w.settings.update(picture=name, picture_strength=strength)
            if new:
                w.load_picture()
                w.restyle()
            for pane in w.panes():
                pane.update()

    def use_background(self, path):
        try:
            name = icons.keep_background(path)
        except (OSError, ValueError) as e:
            return self.trouble(str(e) if isinstance(e, ValueError) else ops.explain(e, path))
        self.set_picture(name, self.settings["picture_strength"])
        icons.tidy_backgrounds(name)
        for w in windows:
            w.settings.save()
        self.toast.say("That's your background now. Change its opacity in Options.")

    # ---------------------------------------------------------------- shared folders
    def connect_to(self, url="", user="", ask_now=""):
        box = Connect(self, url, user, ask_now)
        if box.exec() and box.path:
            self.mounted = None
            self.check_drives()
            self.go(box.path)

    def saved_path(self, n):
        """Where a saved network folder is, if it's connected."""
        return network._where(n["url"], n["user"], True)

    def save_network(self, url, user):
        kept = [n for n in self.settings["network"] if (n["url"].lower(), n["user"]) != (url.lower(), user)]
        self.settings.set(network=[*kept, {"name": network.title(url), "url": url, "user": user}])

    def forget_saved(self, n):
        self.settings.set(network=[x for x in self.settings["network"] if x != n])
        background(lambda: network.forget(n["url"], n["user"]))
        self.pane().load()

    def connect_saved(self, n):
        self.toast.say(f"Connecting to {n['name']}…")

        def opened(path):
            self.toast.hide()
            self.mounted = None
            self.check_drives()
            self.go(path)

        def failed(e):
            self.toast.hide()
            if isinstance(e, network.NeedLogin):
                self.connect_to(n["url"], n["user"], "The saved password wasn't accepted." if e.wrong else
                                "This computer wants a user name and password.")
            elif isinstance(e, network.NeedTrust):
                self.connect_to(network.with_user(n["url"], n["user"]))
            else:
                self.trouble(ops.explain(e))
        background(lambda: network.connect(n["url"], n["user"], network.recall(n["url"], n["user"]) if n["user"] else ""),
                   opened, failed)

    def disconnect_from(self, drive):
        if self.runner.job:
            return self.toast.say("Wait until the files have finished, then try again.")
        share = next((s for s in network.connected() if s.path == drive.mount), None)
        if not share:
            return
        self.leave(drive.mount, core.NET)
        background(lambda: network.disconnect(share), lambda _: (self.toast.say(f"Disconnected from {drive.name}"),
                                                                 setattr(self, "mounted", None), self.check_drives()),
                   lambda e: self.trouble(ops.explain(e)))

    # ---------------------------------------------------------------- settings
    def start_place(self):
        """Where a new window opens. Falls back to Home if that place isn't there now."""
        s = self.settings
        path = {"pc": core.PC, "net": core.NET, "last": s["last"], "folder": s["start_folder"]}.get(s["start"], core.HOME)
        return path if self.there(path) else core.HOME

    @staticmethod
    def there(path):
        top = ops.share_of(path)
        return path in core.SPECIAL or bool(path) and (any(x.path == top for x in network.connected()) if top else os.path.isdir(path))

    def apply_options(self, new, look_daily):
        choices = updates.load()
        if choices["check"] != look_daily:
            choices["check"] = look_daily
            updates.save(choices)
        for w in windows if self in windows else [self]:
            s = w.settings
            for key in ("hidden", "extensions", "letters"):
                if s[key] != new[key]:
                    w.flip(key)
            if s["preview"] != new["preview"]:
                w.toggle_preview()
            if s["frame"] != new["frame"]:
                w.toggle_frame()
            if s["theme"] != new["theme"]:
                s["theme"] = new["theme"]
                w.restyle()
            s.update(new)
            s.save()

    def invert(self):
        pane = self.pane()
        if pane.model.rows and pane.currentWidget() in (pane.details, pane.icons):
            every = QItemSelection(pane.model.index(0, 0), pane.model.index(len(pane.model.rows) - 1, 4))
            pane.details.selectionModel().select(every, QItemSelectionModel.SelectionFlag.Toggle)

    def leave(self, mount, place):
        """Move every tab out of a drive that is about to go, so this app isn't what keeps it busy."""
        for pane in self.panes():
            pane.back[:] = [p for p in pane.back if p != mount and not p.startswith(mount + "/")]
            pane.fwd[:] = [p for p in pane.fwd if p != mount and not p.startswith(mount + "/")]
            if pane.path == mount or pane.path.startswith(mount + "/"):
                pane.path = place
                pane.show_place()
                self.name_tab(pane)
        self.show_where()

    def set_view(self, view):
        self.settings.set(view=view)
        keep = [e.path for e in self.pane().selected()]
        for pane in self.panes():
            pane.arrange()
        self.pane().select(keep)
        self.pane().focus()

    def set_sort(self, key, descending):
        self.settings.set(sort=key, descending=descending)
        for pane in self.panes():
            pane.resort()

    def flip(self, key):
        self.settings.set(**{key: not self.settings[key]})
        if key == "letters":
            self.side.rebuild()
            for pane in self.panes():
                self.name_tab(pane)
                if pane.path == core.PC:
                    pane.load()
            self.show_where()
        else:
            for pane in self.panes():
                pane.resort()
            self.selection_changed(self.pane())

    def set_theme(self, theme):
        self.apply_options({**{k: self.settings[k] for k in ("hidden", "extensions", "letters", "preview", "frame")},
                            "theme": theme}, updates.load()["check"])

    def toggle_frame(self):
        self.settings.set(frame=not self.settings["frame"])
        for b in self.win:
            b.setVisible(not self.settings["frame"])
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, not self.settings["frame"])
        self.show()

    def toggle_preview(self):
        self.settings.set(preview=not self.settings["preview"])
        self.preview.setVisible(self.settings["preview"])
        self.b_preview.setChecked(self.settings["preview"])
        self.selection_changed(self.pane())

    def columns_changed(self, pane):
        if pane is self.pane():
            was = self.settings["columns"] if len(self.settings["columns"]) == 5 else [330, 165, 135, 85, 260]
            self.settings["columns"] = [pane.details.columnWidth(n) or was[n] for n in range(5)]

    def pin(self, path):
        pins = self.settings["pins"]
        pins.remove(path) if path in pins else pins.append(path)
        self.settings.save()
        self.side.rebuild()

    def paint_folders(self, chosen, color):
        self.dress(chosen, core.COLOR, "color", color)
        pictures = [e for e in chosen if e.icon and not e.icon.startswith("symbol:")]
        if color and pictures:                  # a picture would hide the color that was just asked for
            self.dress(pictures, core.ICON, "icon", "")

    def set_folder_icon(self, chosen, icon):
        self.dress(chosen, core.ICON, "icon", icon)

    def dress(self, chosen, tag, part, value):
        """Give folders a color or an icon, and show it everywhere they appear."""
        paths = {e.path for e in chosen if e.folder}
        for e in chosen:
            if e.folder:
                core.write_tag(e.path, tag, value, self.settings)
                setattr(e, part, value)
        for pane in self.panes():
            for e in pane.model.all:
                if e.path in paths:
                    setattr(e, part, value)
            pane.model.redraw()
            self.name_tab(pane)
            if pane.path == core.PC:
                pane.load()
        self.side.rebuild()
        self.selection_changed(self.pane())

    # ---------------------------------------------------------------- changing files
    def trouble(self, text):
        QMessageBox.warning(self, "SMC Explorer", text)

    def run_job(self, words, work, done_words, select=True, undoing=False, after=None):
        """work(job) in the background; done_words(job) is the message when something was done."""
        def then(job, error):
            if job.undo and not undoing:
                self.steps = (self.steps + [job.undo])[-30:]
            self.settings.save()
            for w in windows:
                for pane in w.panes():
                    if pane.path == core.PC:
                        pane.load()
                    elif not pane.words:
                        pane.load(True)
            pane = self.pane()
            here = [p for p in job.made if os.path.dirname(p) == pane.path]
            if select and here:
                pane.want = here
            if after:
                QTimer.singleShot(0, lambda: after(job))
            if error:
                self.toast.hide()
                self.trouble(ops.explain(error))
            elif job.errors:
                self.toast.hide()
                first = "\n\n".join(job.errors[:6])
                more = f"\n\n…and {len(job.errors) - 6} more." if len(job.errors) > 6 else ""
                self.trouble(("Some things couldn't be done:\n\n" if len(job.errors) > 1 else "") + first + more)
            elif job.cancelled:
                self.toast.say("Stopped. Anything already finished was kept.", bool(job.undo))
            else:
                text = done_words(job)
                if text:
                    self.toast.say(text, bool(job.undo) and not undoing)
        self.runner.start(words, work, then)

    def job_changed(self):
        if self.runner.job:
            self.progress_words.setText(self.runner.words)
            self.progress_bar.setRange(0, 0)
            self.progress_timer.start()
        else:
            self.progress_timer.stop()
            self.progress.hide()

    def show_progress(self, done, total, name):
        if not self.runner.job or self.runner.job.cancelled:
            return
        waiting = f" ({len(self.runner.queue)} more waiting)" if self.runner.queue else ""
        words = f"{self.runner.words}{waiting}: {name}" + (
            f"  ({core.size_text(int(done))} of {core.size_text(int(total))})" if total else "")
        self.progress_words.setText(self.progress_words.fontMetrics().elidedText(
            words, Qt.TextElideMode.ElideMiddle, max(320, self.width() // 2)))
        if total:
            self.progress_bar.setRange(0, 1000)
            self.progress_bar.setValue(min(1000, round(1000 * done / total)))

    def stop_job(self):
        if self.runner.job:
            self.runner.job.cancelled = True
            self.progress_words.setText("Stopping…")

    @staticmethod
    def named(paths):
        return f"“{os.path.basename(paths[0])}”" if len(paths) == 1 else core.count_text(len(paths))

    def clip(self, cut):
        chosen = self.pane().selected()
        if not chosen or self.pane().path == core.TRASH:
            return
        paths = [e.path for e in chosen]
        QApplication.clipboard().setMimeData(mime_of(paths, cut))
        for w in windows:
            w.cut = set(paths) if cut else set()
            for pane in w.panes():
                pane.model.redraw()

    def clipboard_changed(self):
        data = QApplication.clipboard().mimeData()
        if self.cut and set(paths_in(data)) != self.cut:
            self.cut = set()
            for pane in self.panes():
                pane.model.redraw()
        self.b_paste.setEnabled(self.can_write() and bool(paths_in(data)))

    def paste(self, folder=None):
        data = QApplication.clipboard().mimeData()
        paths = paths_in(data)
        if not paths or not (folder or self.can_write()):
            return
        cut = bytes(data.data("application/x-kde-cutselection")) == b"1" or \
            bytes(data.data("x-special/gnome-copied-files")).startswith(b"cut")
        self.transfer(paths, folder or self.pane().path, cut)
        if cut:
            QApplication.clipboard().clear()

    # ---- archives
    @staticmethod
    def packed(chosen):
        return bool(chosen) and all(not e.folder and not e.broken and archives.ending(e.name) for e in chosen)

    def extract_here(self):
        paths = [e.path for e in self.pane().selected()]
        if paths and self.packed(self.pane().selected()):
            self.extract(paths, os.path.dirname(paths[0]))

    def extract_to(self):
        paths = [e.path for e in self.pane().selected()]
        folder = QFileDialog.getExistingDirectory(self, "Extract to", os.path.dirname(paths[0]))
        if folder:
            self.extract(paths, folder)

    def extract(self, paths, folder, password=""):
        locked = []

        def work(job):
            for n, path in enumerate(paths):
                try:
                    archives.extract(job, path, folder, password)
                except archives.NeedPassword as e:
                    locked.append((paths[n:], e.wrong))     # ask, then carry on from here
                    return
                except ops.Cancelled:
                    return
                except OSError as e:
                    job._fail(e, path)

        def words(job):
            if not job.made:
                return ""
            return f"Extracted {self.named(job.made)}" + (
                "" if folder == self.pane().path else f" to “{core.place_name(folder, self.drives)}”")

        def after(job):
            if locked and not job.cancelled:
                rest, wrong = locked[0]
                name = os.path.basename(rest[0])
                text = "That password didn't work. Try again" if wrong and password else "This needs a password"
                given, ok = QInputDialog.getText(self, "Password", f"{text}:\n{name}", QLineEdit.EchoMode.Password)
                if ok and given:
                    self.extract(rest, folder, given)
        self.run_job("Extracting", work, words, after=after)

    def compress(self, locked=False):
        pane, chosen = self.pane(), self.pane().selected()
        if not chosen or pane.path == core.TRASH:
            return
        paths, one = [e.path for e in chosen], chosen[0]
        folder = os.path.dirname(one.path)
        stem = ops.split_name(one.name, one.folder)[0] if len(chosen) == 1 else os.path.basename(folder) or "Files"
        box = Lock(self, f"{stem}.zip") if locked else None
        if box and not box.exec():
            return
        password, older = (box.one.text(), box.older.isChecked()) if box else ("", False)
        started = updates.time.monotonic()

        def work(job):
            try:
                if box:
                    archives.compress_locked(job, paths, folder, f"{stem}.zip", password, older)
                else:
                    archives.compress(job, paths, folder, f"{stem}.zip")
            except ops.Cancelled:
                pass

        def after(job):                         # offer to name it, unless they have moved on to something else
            if job.made and self.pane() is pane and pane.path == folder and not pane.words and \
                    updates.time.monotonic() - started < 4 and self.isActiveWindow() and not pane.view().busy_editing():
                pane.edit_next = job.made[0]
        self.run_job("Compressing", work, lambda job: f"Made {self.named(job.made)}" if job.made else "", after=after)

    def drop(self, paths, folder, move):
        if folder == core.TRASH:
            self.to_trash(paths)
        else:
            self.transfer(paths, folder, move)

    def transfer(self, paths, folder, move):
        def words(job):
            n = len(job.made)
            if not n:
                return "Nothing was changed." if job.skipped else ""
            return f"{'Moved' if move else 'Copied'} {self.named(job.made)} to “{core.place_name(folder, self.drives)}”"
        self.run_job("Moving" if move else "Copying", lambda job: job.transfer(paths, folder, move), words)

    def make(self, act):
        if not self.can_write():
            return
        pane = self.pane()
        try:
            path, undo = act(pane.path)
        except OSError as e:
            return self.trouble(ops.explain(e, pane.path))
        self.steps.append(undo)
        if os.path.basename(path).startswith("."):
            return pane.load(True)
        pane.want, pane.edit_next = [path], path
        pane.load(True)

    def make_folder(self):
        self.make(ops.new_folder)

    def make_file(self, name, content=b""):
        self.make(lambda folder: ops.new_file(folder, name, content))

    def rename(self):
        pane, chosen = self.pane(), self.pane().selected()
        if pane.path == core.TRASH:
            return
        if len(chosen) > 1:
            return self.rename_many(chosen)
        if chosen:
            pane.view().setFocus()
            pane.view().edit(pane.model.index(pane.model.where[chosen[0].path], 0))

    def renamed(self, e, name):
        name = name.strip()
        if not name or name == e.name:
            return
        try:
            new, undo = ops.rename(e.path, name)
        except OSError as error:
            why = ops.explain(error, name)
            QTimer.singleShot(0, lambda: self.trouble(why))
            return
        self.steps.append(undo)
        self.follow({e.path: new})
        pane = self.pane()
        pane.want = [new]
        QTimer.singleShot(0, lambda: pane.search(pane.words) if pane.words else pane.load(True))
        QTimer.singleShot(0, self.side.rebuild)

    def follow(self, moved):
        """Pins and colors go along with folders that got a new name. moved: {old path: new path}."""
        s = self.settings

        def now(p):
            up = p
            while len(up) > 1:
                if up in moved:
                    return moved[up] + p[len(up):]
                up = os.path.dirname(up)
            return p
        s["pins"][:] = [now(p) for p in s["pins"]]
        for kept in (s["colors"], s["icons"]):
            new = {now(p): v for p, v in kept.items()}
            kept.clear()
            kept.update(new)
        s.save()

    def rename_many(self, chosen):
        box, pane = RenameMany(self, chosen), self.pane()
        if not box.exec():
            return
        paths, names = box.paths, box.result_names

        def work(job):
            try:
                ops.rename_many(job, paths, names)
            except ops.Cancelled:
                pass

        def after(job):
            if job.made:
                self.follow(dict(zip(paths, job.made)))
                self.side.rebuild()
                if pane.words:
                    pane.search(pane.words)
        self.run_job("Renaming", work, lambda job: f"Renamed {core.count_text(sum(p != q for p, q in zip(paths, job.made)))}", after=after)

    def delete(self):
        chosen = self.pane().selected()
        if self.pane().path == core.TRASH:
            if chosen:
                self.delete_for_good()
        elif chosen:
            self.to_trash([e.path for e in chosen])

    def to_trash(self, paths, after=None):
        self.run_job("Moving to the Trash", lambda job: job.trash_all(paths),
                     lambda job: f"Moved {self.named(paths)} to the Trash", False, after=after)
        if self.pane().words:
            pane, gone = self.pane(), set(paths)
            QTimer.singleShot(600, lambda: pane.words and pane.model.fill(
                [e for e in pane.model.all if e.path not in gone or os.path.lexists(e.path)]))

    def restore(self):
        items = [e.trashed for e in self.pane().selected() if e.trashed]
        if items:
            self.run_job("Restoring", lambda job: job.restore_all(items),
                         lambda job: f"Restored {self.named(job.made)} to where it was" if len(job.made) == 1 else
                         f"Restored {self.named(job.made)} to where they were")

    def delete_for_good(self, everything=False):
        source = self.pane().model.all if everything else self.pane().selected()
        items = [e.trashed for e in source if e.trashed]
        if not items:
            return
        box = QMessageBox(QMessageBox.Icon.Warning, "Delete for good?", "", parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"Delete {'“' + items[0].name + '”' if len(items) == 1 else 'these ' + core.count_text(len(items))} for "
                    "good?")
        box.setInformativeText("This can't be undone.")
        yes = box.addButton("Delete for good", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole))
        box.exec()
        if box.clickedButton() is not yes:
            return

        def work(job):
            for item in items:
                if job.cancelled:
                    return
                job._tick(0, item.name)
                try:
                    ops.delete_for_good(item)
                except OSError as e:
                    job.errors.append(ops.explain(e, item.name))
            gone = {item.file for item in items if not os.path.lexists(item.file)}
            if gone:                            # those steps can no longer be undone
                self.steps = [s for s in self.steps if not any(x[0] == "restore" and x[1].file in gone for x in s)]
        self.run_job("Deleting", work, lambda job: f"Deleted {core.count_text(len(items))} for good", False)

    def empty_trash(self):
        if self.pane().path != core.TRASH:
            self.go(core.TRASH)
            return self.toast.say("Look these over, then press Empty Trash.")
        self.delete_for_good(True)

    def undo(self):
        if not self.steps:
            return self.toast.say("There is nothing to undo.")
        if self.runner.job:
            return self.toast.say("Wait until the files have finished, then try again.")
        steps = self.steps.pop()
        self.run_job("Undoing", lambda job: job.run_undo(steps), lambda job: "Undone", undoing=True)

    def properties(self):
        chosen = self.pane().selected()
        if chosen:
            Properties(self, chosen).exec()
        elif self.pane().real():
            self.properties_of(self.pane().path)

    # ---------------------------------------------------------------- updates, guide and About
    def look_for_update(self, tell=None):
        """tell(words, new) is given when the person asked; otherwise this is the quiet daily look."""
        if not tell and not updates.due(updates.load()):
            return

        def found(new):
            choices = updates.load()
            choices["last"] = int(updates.time.time())
            updates.save(choices)
            if new and (tell or new != choices["skip"]):
                self.update_version = new
                self.update_words.setText(f"SMC Explorer {new} is available. You have {__version__}.")
                self.update_bar.show()
            if tell:
                tell(f"Version {new} is available." if new else "No version has been released online yet."
                     if new == "" else "You have the newest version.", new)

        def failed(_):
            if tell:
                tell("Couldn't check just now. Are you online?")
        background(updates.look, found, failed)

    def updated(self):
        for w in windows:
            w.update_bar.hide()

    def open_download_page(self):
        self.open_outside(updates.PAGE)

    def restart(self):
        """Closes every window and starts the version that was just installed, in the same folder."""
        if any(w.runner.job or w.runner.queue for w in windows):
            self.toast.say("Files are still being copied. The new version starts the next time you open SMC Explorer.")
            return
        here = "" if self.settings["start"] == "tabs" else self.pane().path
        for w in [w for w in windows if w is not self] + [self]:
            w.close()
        subprocess.Popen(["/usr/bin/smcexplorer"] + ([here] if os.path.isabs(here) and os.path.isdir(here) else []),
                         stdin=subprocess.DEVNULL, start_new_session=True, cwd="/")

    def skip_update(self):
        choices = updates.load()
        choices["skip"] = self.update_version
        updates.save(choices)
        self.update_bar.hide()

    def open_guide(self):
        """The guide installed with the app, or the online copy if it's missing."""
        here = Path(__file__).resolve().parents[1]
        for path in (Path("/usr/share/smcexplorer", GUIDE), here / "docs" / GUIDE):
            if path.exists():
                self.open_outside(str(path))
                return
        self.open_outside(WEBSITE)

    def about(self, check=False):
        box = Dialog(self)
        box.WIDTH = self.fontMetrics().averageCharWidth() * 68
        box.setWindowTitle("About SMC Explorer")
        pic = QLabel()
        pic.setPixmap(icons.pixmap("tux", size=72, ratio=self.devicePixelRatioF()))
        pic.setFixedSize(72, 72)
        title = label("SMC Explorer")
        title.setStyleSheet("font-size: 17pt; font-weight: 700;")
        names = QVBoxLayout()
        names.setSpacing(2)
        names.addStretch(1)
        names.addWidget(title)
        names.addWidget(label(f"Version {__version__}", "dim"))
        names.addStretch(1)
        out = QVBoxLayout(box)
        out.setContentsMargins(26, 24, 26, 18)
        out.setSpacing(14)
        out.addLayout(row(pic, names, None, gap=16))
        out.addWidget(label("A Linux file manager that feels at home if you know Windows File Explorer.\n"
                            "Developed by Shawn M. Clarady.", wrap=True))
        links = QLabel('<a href="guide">User guide (PDF)</a> &nbsp;·&nbsp; <a href="' + WEBSITE + '">Website</a> &nbsp;·&nbsp; <a href="mailto:tuxsync@outlook.com">'
                       'tuxsync@outlook.com</a>')
        links.linkActivated.connect(lambda link: self.open_guide() if link == "guide" else self.open_outside(link))
        out.addWidget(links)
        look = QPushButton("Check for updates")
        look.setObjectName("go")
        look.setVisible(not root.active)
        result = label()

        found = []

        def tell(words, new=None):
            try:
                result.setText(words)
                look.setEnabled(True)
                if new:
                    found[:] = [new]
                    look.setText("Update now")
                    box.fit()
            except RuntimeError:
                pass                            # About was closed meanwhile

        def ask():
            if found:
                box.accept()
                QTimer.singleShot(0, lambda: Update(self, found[0]).exec())
                return
            look.setEnabled(False)
            result.setText("Checking…")
            self.look_for_update(tell)
        look.clicked.connect(ask)
        out.addLayout(row(look, result, None, gap=12))
        out.addWidget(label("Free software under the GNU GPL, version 3 or later. It comes with no warranty.\nFolder icons are "
                            "adapted from the Papirus icon theme by the Papirus Development Team, GPL 3.", "dim", True))
        done = QPushButton("Close")
        done.clicked.connect(box.accept)
        out.addLayout(row(None, done))
        if check:
            ask()
        box.exec()


system_dark = False


class App(QApplication):
    """Watches the mouse at window edges, because the window draws its own frame."""

    def notify(self, who, event):
        try:
            kind = event.type()
            if kind in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress) and isinstance(who, QWidget):
                window = who.window()
                if isinstance(window, Window) and window.edge_event(event):
                    return True
            if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and isinstance(who, QWidget):
                window = who.window()
                if isinstance(window, Window):
                    window.touched(who)
        except RuntimeError:
            pass
        return super().notify(who, event)


def app_icon():
    here = Path(__file__).resolve().parent / "smcexplorer.svg"
    return QIcon.fromTheme("smcexplorer", QIcon(str(here)))


def oops(kind, error, trace):
    """An unexpected fault is written down and mentioned, instead of closing the app in the middle of something."""
    text = "".join(traceback.format_exception(kind, error, trace))
    sys.stderr.write(text)
    try:
        core.config_dir().mkdir(parents=True, exist_ok=True)
        log = core.config_dir() / "errors.log"
        old = log.read_text()[-50_000:] if log.exists() else ""
        log.write_text(f"{old}\n{core.date_text(updates.time.time())}, version {__version__}\n{text}")
    except OSError:
        pass
    if windows:
        windows[-1].toast.say("Something went wrong. The details are in ~/.config/smc-explorer/errors.log")


def open_window(path=None, select=None):
    w = Window(path, select)
    windows.append(w)
    w.show()
    return w


def main():
    global system_dark
    sys.excepthook = oops
    app = App(sys.argv)
    system_dark = app.palette().window().color().lightness() < 128
    app.setApplicationName("SMC Explorer")
    app.setDesktopFileName("smcexplorer")
    app.setStyle("Fusion")
    icons.app_themes()
    if root.available():
        ops.ROOT_HINT = " To do it as root, the administrator, right-click the folder and choose Open as root."
    path = select = None
    if len(sys.argv) > 1:
        text = sys.argv[1]
        path = QUrl(text).toLocalFile() if text.startswith("file:") else os.path.abspath(os.path.expanduser(text))
        if os.path.lexists(path) and not os.path.isdir(path):
            path, select = os.path.dirname(path), path
        elif not os.path.isdir(path):
            path = None
    open_window(path, select)
    sys.exit(app.exec())
