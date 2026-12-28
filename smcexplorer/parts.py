# SPDX-License-Identifier: GPL-3.0-or-later
"""The pieces around the file list: address bar, sidebar, preview, This PC, and the small dialogs."""
import os
import threading
import time

from PyQt6.QtCore import QEvent, QObject, QSize, QStringListModel, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QImageReader, QPainter, QPixmap
from PyQt6.QtWidgets import (QCheckBox, QCompleter, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QScrollArea,
                             QSizePolicy, QStackedLayout, QToolButton, QVBoxLayout, QWidget)

from . import core, icons, ops
from .files import background, drop_moves, paths_in

PATH = Qt.ItemDataRole.UserRole + 2
DRIVE = Qt.ItemDataRole.UserRole + 3


def label(text="", name="", wrap=False):
    out = QLabel(text)
    out.setTextFormat(Qt.TextFormat.PlainText)      # names of files are never treated as formatting
    if name:
        out.setObjectName(name)
    out.setWordWrap(wrap)
    return out


def row(*items, gap=6, margins=(0, 0, 0, 0)):
    out = QHBoxLayout()
    out.setSpacing(gap)
    out.setContentsMargins(*margins)
    for item in items:
        out.addWidget(item) if isinstance(item, QWidget) else out.addStretch(1) if item is None else out.addLayout(item)
    return out


class Dialog(QDialog):
    """A window that can't be opened, or made, too small for what is in it.

    Text that wraps needs more height the narrower it gets. Qt only passes that on as a suggestion, which some desktops
    don't follow, so the smallest size is worked out and set here."""
    WIDTH = 0

    def fit(self):
        self.ensurePolished()
        for w in self.findChildren(QWidget):
            w.ensurePolished()
        layout = self.layout()
        layout.invalidate()
        layout.activate()
        wide = max(self.WIDTH, layout.minimumSize().width(), 0 if self.WIDTH else layout.sizeHint().width())
        high = max(layout.sizeHint().height() if not layout.hasHeightForWidth() else layout.totalHeightForWidth(wide),
                   layout.minimumSize().height())
        self.setMinimumSize(wide, high)
        self.resize(max(wide, self.width()) if self.isVisible() else wide, high)

    def showEvent(self, event):
        self.fit()
        super().showEvent(event)


class Address(QFrame):
    """The path as buttons. Click the empty part to type instead."""
    go = pyqtSignal(str)

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("field")
        self.setFixedHeight(38)
        self.setMinimumWidth(180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.pages = QStackedLayout(self)
        self.pages.setContentsMargins(4, 0, 4, 0)
        self.trail = QWidget()
        self.trail.setCursor(Qt.CursorShape.IBeamCursor)
        self.trail.setToolTip("Click here to type a path (Ctrl+L)")
        self.line = QHBoxLayout(self.trail)
        self.line.setContentsMargins(2, 0, 2, 0)
        self.line.setSpacing(0)
        self.box = QLineEdit()
        self.box.setAccessibleName("Address")
        self.trail.installEventFilter(self)
        self.box.installEventFilter(self)
        self.box.returnPressed.connect(self.enter)
        self.box.textEdited.connect(self.suggest)
        self.names = QStringListModel()
        done = QCompleter(self.names, self.box)
        done.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.box.setCompleter(done)
        self.pages.addWidget(self.trail)
        self.pages.addWidget(self.box)
        self.crumbs, self.buttons = [], []

    def show_path(self, crumbs):
        self.crumbs = crumbs
        self.pages.setCurrentWidget(self.trail)
        while self.line.count():
            w = self.line.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.more = QToolButton(text="…")
        self.more.setCursor(Qt.CursorShape.ArrowCursor)
        self.more.setToolTip("Folders above")
        self.more.clicked.connect(lambda: self.app.pop_menu(
            [(n, lambda p=p: self.go.emit(p)) for (n, p), b in zip(self.crumbs, self.buttons) if b[0].isHidden()],
            self.more))
        self.line.addWidget(self.more)
        self.buttons = []
        for i, (name, path) in enumerate(crumbs):
            b = QToolButton(text=name.replace("&", "&&").replace("\n", " "))
            b.setCursor(Qt.CursorShape.ArrowCursor)
            b.clicked.connect(lambda _, p=path: self.go.emit(p))
            arrow = label("›" if i < len(crumbs) - 1 else "", "dim")
            self.line.addWidget(b)
            self.line.addWidget(arrow)
            self.buttons.append((b, arrow))
        self.line.addStretch(1)
        self.fit()

    def fit(self):
        """Hide folders from the left until the rest fits."""
        room = self.width() - 60
        used, full = 0, False
        for n, (b, arrow) in enumerate(reversed(self.buttons)):
            used += b.sizeHint().width() + arrow.sizeHint().width()
            full = full or (used > room and n > 0)
            b.setVisible(not full)
            arrow.setVisible(not full)
        if self.buttons:
            self.more.setVisible(full)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def edit(self):
        path = self.app.pane().path
        self.box.setText(core.SPECIAL.get(path, path))
        self.pages.setCurrentWidget(self.box)
        self.box.setFocus()
        self.box.selectAll()

    def eventFilter(self, who, event):
        if who is self.trail and event.type() == QEvent.Type.MouseButtonPress:
            self.edit()
            return True
        if who is self.box:
            if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self.pages.setCurrentWidget(self.trail)
                self.app.pane().focus()
                return True
            if event.type() == QEvent.Type.FocusOut and event.reason() != Qt.FocusReason.PopupFocusReason:
                self.pages.setCurrentWidget(self.trail)
        return False

    def enter(self):
        text = self.box.text().strip()
        self.pages.setCurrentWidget(self.trail)
        if text:
            self.go.emit(text)

    def suggest(self, text):
        folder, _, start = os.path.expanduser(text).rpartition("/")
        try:
            names = [e.name for e in os.scandir(folder or "/") if e.is_dir() and e.name.lower().startswith(start.lower())
                     and (start.startswith(".") or not e.name.startswith("."))] if text.startswith(("/", "~")) else []
        except OSError:
            names = []
        shown = text.rpartition("/")[0]
        self.names.setStringList([f"{shown}/{n}" for n in sorted(names, key=core.natural)[:50]])


class Side(QListWidget):
    """Your folders, This PC with its drives, Network and the Trash."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("side")
        self.setAccessibleName("Places")
        self.setMinimumWidth(150)
        self.setIconSize(QSize(22, 22))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.menu)
        self.itemClicked.connect(self.pick)
        self.itemActivated.connect(self.pick)

    def pick(self, item):
        drive = item.data(DRIVE)
        if drive and not drive.mount:
            self.app.open_drive(drive)
        elif item.data(PATH):
            self.app.go(item.data(PATH))

    def rebuild(self):
        self.clear()
        app, s = self.app, self.app.settings

        def add(name, path, look, drive=None, indent=False):
            item = QListWidgetItem(("" if not indent else " ") + name)
            pic = icons.pixmap(*look, size=22, ratio=app.devicePixelRatioF())
            if indent:                          # drives sit a little to the right, under This PC
                r = app.devicePixelRatioF()
                wide = QPixmap(round(22 * r), round(22 * r))
                wide.fill(Qt.GlobalColor.transparent)
                p = QPainter(wide)
                p.drawPixmap(round(6 * r), round(3 * r), round(16 * r), round(16 * r),
                             icons.pixmap(*look, size=16, ratio=1.0 * r))
                p.end()
                wide.setDevicePixelRatio(r)
                pic = wide
            item.setIcon(icons.plain(pic))
            item.setData(PATH, path)
            item.setData(DRIVE, drive)
            item.setSizeHint(QSize(60, max(34, self.fontMetrics().height() + 14)))
            if drive and not drive.mount:
                item.setToolTip("Click to open this drive")
            self.addItem(item)

        def rule():
            item = QListWidgetItem()
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setSizeHint(QSize(10, 17))
            self.addItem(item)
            line = QFrame()
            line.setObjectName("rule")
            line.setFixedHeight(1)
            holder = QWidget()
            box = QVBoxLayout(holder)
            box.setContentsMargins(6, 6, 6, 6)
            box.addWidget(line)
            self.setItemWidget(item, holder)

        add("Home", core.HOME, app.folder_look(core.HOME))
        for name, path in app.dirs.items():
            add(os.path.basename(path), path, app.folder_look(path))
        for path in s["pins"]:
            if os.path.isdir(path):
                add(os.path.basename(path) or path, path, app.folder_look(path))
        rule()
        add("This PC", core.PC, ("pc",))
        for d in app.drives:
            add(d.title(s["letters"]), d.mount, drive_look(d), d, True)
        add("Network", core.NET, ("net",))
        rule()
        add("Trash", core.TRASH, ("trash",))
        self.mark()

    def mark(self):
        self.clearSelection()
        for i in range(self.count()):
            if self.item(i).data(PATH) and self.item(i).data(PATH) == self.app.pane().path:
                self.setCurrentRow(i)
                return
        self.setCurrentRow(-1)

    def menu(self, at):
        item = self.itemAt(at)
        if not item:
            return
        path, drive, app = item.data(PATH), item.data(DRIVE), self.app
        rows = []
        if drive and not drive.mount:
            rows.append(("Open", lambda: app.open_drive(drive)))
        elif path:
            rows += [("Open", lambda: app.go(path)), ("Open in new tab", lambda: app.new_tab(path))]
        if drive and drive.removable and drive.mount and drive.device:
            rows.append(("Safely remove", lambda: app.eject(drive)))
        if path in app.settings["pins"]:
            rows.append(("Unpin from sidebar", lambda: app.pin(path)))
        if path == core.TRASH:
            rows.append(("Empty Trash…", app.empty_trash))
        if rows:
            app.pop_menu(rows, at=self.viewport().mapToGlobal(at))

    def _aim(self, event):
        item = self.itemAt(event.position().toPoint())
        path = item.data(PATH) if item else ""
        paths = paths_in(event.mimeData())
        if not path or path in (core.PC, core.NET) or path in paths or not paths:
            return ""
        return "" if all(os.path.dirname(p) == path for p in paths) else path

    def dragEnterEvent(self, event):
        if paths_in(event.mimeData()):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        path = self._aim(event)
        if path:
            moves = drop_moves(event, paths_in(event.mimeData()), path)
            event.setDropAction(Qt.DropAction.MoveAction if moves else Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):
        path = self._aim(event)
        if path:
            paths = paths_in(event.mimeData())
            moves = drop_moves(event, paths, path)
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.app.drop(paths, path, moves)


def drive_look(d):
    if d.network:
        return "net",
    return "drive", "#eb6637" if d.removable else "#2f79c9" if d.windows else "#5b6470"


def card(pic, title, note="", extra=None):
    out = QPushButton()
    out.setObjectName("card")
    out.setAccessibleName(title)
    image = QLabel()
    image.setPixmap(pic)
    words = QVBoxLayout()
    words.setSpacing(4)
    words.addStretch(1)
    words.addWidget(label(title, "strong"))
    if extra:
        words.addWidget(extra)
    if note:
        words.addWidget(label(note, "dim"))
    words.addStretch(1)
    box = QHBoxLayout(out)
    box.setContentsMargins(12, 8, 12, 8)
    box.setSpacing(12)
    box.addWidget(image)
    box.addLayout(words, 1)
    for w in out.findChildren(QWidget):
        w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    out.setMinimumHeight(84 if note else 58)
    return out


class Computer(QScrollArea):
    """This PC."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.cards, self.across = [], 0

    def rebuild(self):
        app = self.app
        body = QWidget()
        body.setObjectName("page")
        box = QVBoxLayout(body)
        box.setContentsMargins(20, 16, 20, 20)
        box.setSpacing(10)
        ratio = app.devicePixelRatioF()
        self.cards = []
        for title, items in (("Drives", app.drives), ("Your folders", [core.HOME, *app.dirs.values()])):
            box.addWidget(label(title, "strong"))
            grid = QGridLayout()
            grid.setSpacing(10)
            box.addLayout(grid)
            box.addSpacing(12)
            group = []
            for item in items:
                if isinstance(item, core.Drive):
                    group.append(self.drive_card(item, ratio))
                else:
                    b = card(icons.pixmap(*app.folder_look(item), size=38, ratio=ratio), core.place_name(item, []))
                    b.clicked.connect(lambda _, p=item: app.go(p))
                    group.append(b)
            self.cards.append((grid, group))
        box.addStretch(1)
        self.setWidget(body)
        self.across = 0
        self.lay()

    def drive_card(self, d, ratio):
        app = self.app
        name = d.title(app.settings["letters"])
        space = d.space() if d.mount else None
        bar = None
        if space:
            used, free, total = space
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setRange(0, 1000)
            bar.setValue(round(1000 * used / total) if total else 0)
            if total and free / total < .1:
                bar.setStyleSheet("QProgressBar::chunk { background: #c22f2f; }")
            note = f"{core.size_text(free)} free of {core.size_text(total)}"
        else:
            note = f"{core.size_text(d.size)}, click to open" if not d.mount else "Not responding"
        b = card(icons.pixmap(*drive_look(d), size=48, ratio=ratio), name, note, bar)
        b.clicked.connect(lambda: app.go(d.mount) if d.mount else app.open_drive(d))
        return b

    def lay(self):
        across = max(1, (self.viewport().width() - 40) // 270)
        if across == self.across:
            return
        self.across = across
        for grid, group in self.cards:
            for n in range(12):
                grid.setColumnStretch(n, 1 if n < across else 0)
            for i, w in enumerate(group):
                grid.addWidget(w, i // across, i % across)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.lay()


class Preview(QScrollArea):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("preview")
        self.setWidgetResizable(True)
        self.setMinimumWidth(200)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.token = 0
        app.thumbs.ready.connect(self.arrived)
        self.shown = None

    def arrived(self, path):
        if self.shown and self.shown.path == path and self.isVisible():
            self.show_items([self.shown])

    def show_items(self, chosen):
        app, pane = self.app, self.app.pane()
        self.token += 1
        token, ratio = self.token, app.devicePixelRatioF()
        e = chosen[0] if len(chosen) == 1 else None
        self.shown = e
        body = QWidget()
        body.setObjectName("previewBody")
        box = QVBoxLayout(body)
        box.setContentsMargins(16, 18, 14, 14)
        box.setSpacing(12)
        thumb = app.thumbs.get(e) if e else None
        if thumb:
            wide = max(120, min(300, self.viewport().width() - 34))
            pic = thumb.scaled(round(wide * ratio), round(wide * ratio), Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            pic.setDevicePixelRatio(ratio)
        else:
            pic = icons.pixmap(*(icons.look_of(e, app.dirs) if e else app.folder_look(pane.path)), size=112, ratio=ratio)
        image = QLabel()
        image.setPixmap(pic)
        image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(image)
        name = e.name if e else f"{core.count_text(len(chosen))} selected" if chosen else \
            core.place_name(pane.path, app.drives, app.settings["letters"])
        title = label(breakable(name), "title", True)
        title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(title)
        facts = QGridLayout()
        facts.setHorizontalSpacing(12)
        facts.setVerticalSpacing(6)
        facts.setColumnStretch(1, 1)
        box.addLayout(facts)

        def fact(k, v):
            n = facts.rowCount()
            facts.addWidget(label(k, "dim"), n, 0, Qt.AlignmentFlag.AlignTop)
            out = label(breakable(v), wrap=True)
            facts.addWidget(out, n, 1)
            return out
        if e:
            fact("Type", core.type_text(e))
            if e.folder:
                count = fact("Contains", "…")
                background(lambda: len([n for n in os.listdir(e.path) if app.settings["hidden"] or not n.startswith(".")]),
                           lambda n: token == self.token and count.setText(core.count_text(n)),
                           lambda _: token == self.token and count.setText("Can't be opened"))
            else:
                fact("Size", core.size_text(e.size))
            fact("Deleted" if e.trashed else "Modified", core.date_text(e.mtime))
            fact("Was in" if e.trashed else "Location", os.path.dirname(e.trashed.original if e.trashed else e.path))
            if not e.folder and core.kind(e) in ("text", "code") and e.size:
                sample = label("", "sample", True)
                sample.hide()
                box.addWidget(sample)

                def read():
                    with open(e.path, "rb") as f:
                        data = f.read(1200)
                    return "" if b"\0" in data else data.decode("utf-8", "replace")

                def put(text):
                    if token == self.token and text.strip():
                        sample.setText("\n".join(line[:200] for line in text.strip().splitlines()[:16]))
                        sample.show()
                background(read, put)
            if e.folder and not e.trashed:
                box.addWidget(label("Folder color", "strong"))
                box.addLayout(swatches(app, [e], 5))
        elif len(chosen) > 1:
            fact("Total size", core.size_text(sum(x.size for x in chosen)) +
                 (" plus folders" if any(x.folder for x in chosen) else ""))
        elif pane.path not in core.SPECIAL:
            fact("Contains", core.count_text(len(pane.model.rows)))
            fact("Location", pane.path)
        box.addStretch(1)
        self.setWidget(body)


def choose_icon(app, chosen, parent):
    """Ready-made symbols, or any picture, for one or more folders."""
    box = Dialog(parent)
    box.setWindowTitle("Choose an icon")
    out = QVBoxLayout(box)
    out.setContentsMargins(22, 18, 22, 16)
    out.setSpacing(12)
    out.addWidget(label("Click an icon, or use a picture of your own.", "strong"))
    grid = QGridLayout()
    grid.setSpacing(4)
    now = icons.look_of(chosen[0], app.dirs)
    color = chosen[0].color if chosen[0].color in icons.COLORS else now[1] if now[0] == "folder" else "yellow"

    def pick(value):
        app.set_folder_icon(chosen, value)
        box.accept()
    for i, (symbol, words) in enumerate(icons.CHOICES.items()):
        b = QToolButton()
        b.setObjectName("swatch")
        b.setCheckable(True)
        b.setChecked(now[0] == "folder" and now[2] == symbol)
        b.setIcon(icons.icon("folder", color, symbol))
        b.setIconSize(QSize(48, 48))
        b.setToolTip(words)
        b.setAccessibleName(words)
        b.clicked.connect(lambda _, s=symbol: pick(f"symbol:{s}"))
        grid.addWidget(b, i // 8, i % 8)
    out.addLayout(grid)

    def browse():
        kinds = " ".join(f"*.{t}" for t in sorted({bytes(t).decode() for t in QImageReader.supportedImageFormats()} |
                                                  {"svg", "svgz", "ico"}) if t != "pdf")
        start = app.dirs.get("Pictures", core.HOME)
        path, _ = QFileDialog.getOpenFileName(box, "Choose a picture", start, f"Pictures ({kinds} {kinds.upper()})")
        if path:
            try:
                pick(icons.keep_picture(path))
            except ValueError:
                app.trouble("That file isn't a picture that can be used. Try a PNG, JPG, SVG or ICO file.")
            except OSError as e:
                app.trouble(ops.explain(e, path))
    mine, normal, cancel = QPushButton("Use my own picture…"), QPushButton("Back to normal"), QPushButton("Cancel")
    mine.setObjectName("go")
    mine.clicked.connect(browse)
    normal.setEnabled(any(e.icon for e in chosen))
    normal.clicked.connect(lambda: pick(""))
    cancel.clicked.connect(box.reject)
    out.addLayout(row(mine, normal, None, cancel, gap=8))
    mine.setFocus()
    box.exec()


def breakable(text):
    """Lets long names wrap: an invisible break point after some characters, and in very long words."""
    out, run = [], 0
    for ch in text:
        out.append(ch)
        run = 0 if ch.isspace() else run + 1
        if ch in "/_-." or run >= 18:
            out.append("\u200b")
            run = 0
    return "".join(out)


def swatches(app, chosen, across=5, after=None):
    grid = QGridLayout()
    grid.setSpacing(3)
    now = {icons.look_of(e, app.dirs)[1] for e in chosen}
    for i, name in enumerate(icons.COLORS):
        b = QToolButton()
        b.setObjectName("swatch")
        b.setCheckable(True)
        b.setChecked(now == {name})
        b.setToolTip(name.capitalize())
        b.setAccessibleName(f"{name.capitalize()} folder")
        b.setIcon(icons.icon("folder", name))
        b.setIconSize(QSize(28, 28))
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        b.clicked.connect(lambda _, n=name: (app.paint_folders(chosen, n), after and after()))
        grid.addWidget(b, i // across, i % across)
    grid.setColumnStretch(across, 1)
    return grid


# ---------------------------------------------------------------- file jobs in the background

class Runner(QObject):
    """Runs one file job at a time on its own thread, and asks the window about name clashes."""
    progressed = pyqtSignal(float, float, str)
    asked = pyqtSignal(str, str, bool, object)
    ended = pyqtSignal(object, object, object)
    count = pyqtSignal()

    def __init__(self, window):
        super().__init__(window)
        self.queue, self.job = [], None
        self.asked.connect(self.answer)
        self.ended.connect(self.finish)
        self.window = window

    def start(self, words, work, then):
        """work(job) runs on the thread; then(job, error) runs in the window."""
        self.queue.append((words, work, then))
        self.next()

    def next(self):
        if self.job or not self.queue:
            return
        self.words, work, then = self.queue.pop(0)
        last = [0.0]

        def progress(done, total, name):
            now = time.monotonic()
            if now - last[0] > .08:
                last[0] = now
                self.progressed.emit(float(done), float(total), name)
        remembered = {}

        def ask(src, dst, both):
            if both not in remembered:
                box = {"event": threading.Event(), "answer": "cancel", "all": False}
                self.asked.emit(src, dst, both, box)
                box["event"].wait()
                if not box["all"]:
                    return box["answer"]
                remembered[both] = box["answer"]
            return remembered[both]
        job = self.job = ops.Job(ask=ask, progress=progress)

        def run():
            error = None
            try:
                work(job)
            except Exception as e:
                error = e
            self.ended.emit(job, error, then)
        threading.Thread(target=run, daemon=True).start()
        self.count.emit()

    def answer(self, src, dst, both, box):
        try:
            box["answer"], box["all"] = ask_clash(self.window, src, dst, both)
        finally:
            box["event"].set()

    def finish(self, job, error, then):
        self.job = None
        self.count.emit()
        then(job, error)
        self.next()


def ask_clash(window, src, dst, both):
    """Returns (answer, for all)."""
    name = os.path.basename(dst)
    box = QMessageBox(window)
    kind = icons.look_of(core.Entry(name, dst, both, 0, 0, False), {})
    box.setIconPixmap(icons.pixmap(*kind, size=52, ratio=window.devicePixelRatioF()))
    box.setTextFormat(Qt.TextFormat.PlainText)
    R = QMessageBox.ButtonRole
    if both:
        box.setWindowTitle("Folder already there")
        box.setText(f"There is already a folder named “{name}” here.")
        box.setInformativeText("Combine puts everything together in one folder. You'll be asked about any files that have "
                               "the same name.")
        first = box.addButton("Combine", R.AcceptRole)
    else:
        def facts(path):
            try:
                st = os.lstat(path)
                return f"{core.size_text(st.st_size)}, changed {core.date_text(st.st_mtime)}"
            except OSError:
                return "unknown"
        box.setWindowTitle("File already there")
        box.setText(f"There is already an item named “{name}” here.")
        box.setInformativeText(f"New one: {facts(src)}\nAlready here: {facts(dst)}\n\nIf you replace it, the old one goes "
                               "to the Trash.")
        first = box.addButton("Replace", R.AcceptRole)
    keep = box.addButton("Keep both", R.ActionRole)
    skip = box.addButton("Skip", R.ActionRole)
    stop = box.addButton("Stop", R.RejectRole)
    tick = QCheckBox("Do this for all the others")
    box.setCheckBox(tick)
    box.setDefaultButton(keep)
    box.setEscapeButton(stop)
    box.exec()
    answers = {first: "replace", keep: "both", skip: "skip"}
    return answers.get(box.clickedButton(), "cancel"), tick.isChecked()


class Toast(QFrame):
    """The dark message at the bottom, with Undo."""

    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("toast")
        self.words = label()
        self.button = QPushButton("Undo")
        self.button.setObjectName("go")
        self.close_ = QToolButton()
        self.close_.setIcon(icons.tool("x", "#ffffff", size=16))
        self.close_.setAccessibleName("Dismiss")
        self.close_.clicked.connect(self.hide)
        self.button.clicked.connect(lambda: (self.hide(), window.undo()))
        self.setLayout(row(self.words, self.button, self.close_, gap=12, margins=(16, 8, 8, 8)))
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.hide)
        self.hide()

    def say(self, text, undo=False):
        self.words.setText(self.words.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle,
                                                               max(200, self.parent().width() - 260)))
        self.button.setVisible(undo)
        self.adjustSize()
        self.place()
        self.show()
        self.raise_()
        self.timer.start(9000 if undo else 5000)

    def place(self):
        self.adjustSize()
        self.move((self.parent().width() - self.width()) // 2, self.parent().height() - self.height() - 48)


class Properties(Dialog):
    WIDTH = 430

    def draw(self):
        look = icons.look_of(self.chosen[0], self.app.dirs)
        self.image.setIcon(icons.plain(icons.pixmap(*look, size=64, ratio=self.app.devicePixelRatioF())))

    def __init__(self, app, chosen):
        super().__init__(app)
        self.setWindowTitle("Properties")
        self.stop = False
        e = chosen[0] if len(chosen) == 1 else None
        grid = QGridLayout(self)
        grid.setContentsMargins(24, 22, 24, 18)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(9)
        grid.setColumnMinimumWidth(1, 280)
        self.app, self.chosen = app, chosen
        drives = {d.mount for d in app.drives}
        self.image = QToolButton()
        self.image.setIconSize(QSize(64, 64))
        grid.addWidget(self.image, 0, 0)
        self.draw()
        if all(x.folder and not x.trashed and x.path not in drives for x in chosen):
            self.image.setObjectName("change")
            self.image.setText("Change icon")
            self.image.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            self.image.setToolTip("Click to choose a different icon")
            self.image.setCursor(Qt.CursorShape.PointingHandCursor)
            self.image.clicked.connect(lambda: (choose_icon(app, chosen, self), self.draw()))
        else:
            self.image.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.image.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        grid.addWidget(label(breakable(e.name) if e else f"{core.count_text(len(chosen))} selected", "title", True), 0, 1)

        def fact(k, v):
            n = grid.rowCount()
            grid.addWidget(label(k, "dim"), n, 0, Qt.AlignmentFlag.AlignTop)
            out = label(v, wrap=True)
            out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(out, n, 1)
            return out
        if e:
            fact("Type", core.type_text(e))
            fact("Location", breakable(os.path.dirname(e.trashed.original if e.trashed else e.path)))
            if e.link:
                try:
                    fact("Links to", breakable(os.readlink(e.path)))
                except OSError:
                    pass
        size = fact("Size", "Adding it up…")
        if e:
            try:
                import grp
                import pwd
                import stat
                st = os.stat(e.path)
                fact("Modified", core.date_text(st.st_mtime))
                fact("Last opened", core.date_text(st.st_atime))

                def who(call, key):
                    try:
                        return call(key)[0]
                    except KeyError:
                        return str(key)
                fact("Owner", f"{who(pwd.getpwuid, st.st_uid)} (group {who(grp.getgrgid, st.st_gid)})")
                can = [w for w, bit in (("open", os.R_OK), ("change", os.W_OK)) if os.access(e.path, bit)]
                fact("You can", " and ".join(can) + " it" if can else "not open or change it")
                fact("Permissions", stat.filemode(st.st_mode))
            except OSError:
                pass

        def add_up():
            total = files = folders = 0
            for item in chosen:
                if not item.folder or item.link:
                    total, files = total + item.size, files + 1
                    continue
                for root, dirs, names in os.walk(item.path):
                    folders += len(dirs)
                    for n in names:
                        if self.stop:
                            return None
                        try:
                            total += os.lstat(os.path.join(root, n)).st_size
                            files += 1
                        except OSError:
                            pass
            return total, files, folders

        def show(result):
            if result and not self.stop:
                total, files, folders = result
                size.setText(core.size_text(total) + (f" ({total:,} bytes)" if total >= 1000 else "") + (
                    "" if e and not e.folder else f"\n{core.count_text(files, 'file')}, {core.count_text(folders, 'folder')}"))
                self.fit()
        self.finished.connect(lambda: setattr(self, "stop", True))
        background(add_up, show)
        painted = [x for x in chosen if x.folder and not x.trashed]
        if painted:
            n = grid.rowCount()
            grid.addWidget(label("Folder color", "dim"), n, 0, Qt.AlignmentFlag.AlignTop)
            grid.addLayout(swatches(app, painted, after=self.draw), n, 1)
        done = QPushButton("Close")
        done.clicked.connect(self.accept)
        done.setDefault(True)
        grid.addLayout(row(None, done), grid.rowCount(), 0, 1, 2)
        done.setFocus()
