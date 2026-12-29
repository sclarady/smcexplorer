# SPDX-License-Identifier: GPL-3.0-or-later
"""The pieces around the file list: address bar, sidebar, preview, This PC, and the small dialogs."""
import os
import shlex
import threading
import time

from PyQt6.QtCore import QEvent, QObject, QSize, QStringListModel, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QImageReader, QPainter, QPixmap
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QCompleter, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QScrollArea,
                             QSizePolicy, QSlider, QStackedLayout, QToolButton, QVBoxLayout, QWidget)

from . import __version__, archives, core, icons, network, ops, root, updates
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
            top = ops.share_of(path)            # a network folder is only looked for if it is connected
            if any(d.mount == top for d in app.drives) if top else os.path.isdir(path):
                add(os.path.basename(path) or path, path, app.folder_look(path))
        rule()
        add("This PC", core.PC, ("pc",))
        for d in app.drives:
            if not d.network:
                add(d.title(s["letters"]), d.mount, drive_look(d), d, True)
        if not root.active:
            add("Network", core.NET, ("net",))
        for d in app.drives:
            if d.network:
                add(d.name, d.mount, ("folder", "violet"), d, True)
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
        if drive and drive.network and ops.share_of(drive.mount):
            rows.append(("Disconnect", lambda: app.disconnect_from(drive)))
        if path and path not in core.SPECIAL:
            rows.append(("What's using space…", lambda: app.space_in(path)))
        if path == core.NET:
            rows.append(("Connect to a shared folder…", app.connect_to))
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


class Cards(QScrollArea):
    """A page of big buttons in groups, as many across as fit."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.cards, self.across = [], 0

    def fill(self, groups, top=None):
        """groups: [(title, [cards], note shown when there are none)]"""
        body = QWidget()
        body.setObjectName("page")
        box = QVBoxLayout(body)
        box.setContentsMargins(20, 16, 20, 20)
        box.setSpacing(10)
        if top:
            box.addLayout(top)
            box.addSpacing(8)
        self.cards = []
        for title, group, note in groups:
            if not group and not note:
                continue
            box.addWidget(label(title, "strong"))
            grid = QGridLayout()
            grid.setSpacing(10)
            box.addLayout(grid)
            if not group:
                box.addWidget(label(note, "dim", True))
            box.addSpacing(12)
            self.cards.append((grid, group))
        box.addStretch(1)
        self.setWidget(body)
        self.across = 0
        self.lay()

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


class Computer(Cards):
    """This PC."""

    def rebuild(self, spaces):
        """spaces: {mount: (used, free, total)}, measured in the background because a network folder can be slow."""
        app, ratio = self.app, self.app.devicePixelRatioF()
        own = []
        for path in [core.HOME, *app.dirs.values()]:
            b = card(icons.pixmap(*app.folder_look(path), size=38, ratio=ratio), core.place_name(path, []))
            b.clicked.connect(lambda _, p=path: app.go(p))
            own.append(b)
        self.fill([("Drives", [self.drive_card(d, spaces, ratio) for d in app.drives if not d.network], ""),
                   ("Network folders", [self.drive_card(d, spaces, ratio) for d in app.drives if d.network], ""),
                   ("Your folders", own, "")])

    def drive_card(self, d, spaces, ratio):
        app = self.app
        name = d.title(app.settings["letters"])
        space = spaces.get(d.mount) if d.mount else None
        bar = None
        if space and space[2]:
            used, free, total = space
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setRange(0, 1000)
            bar.setValue(round(1000 * used / total))
            if free / total < .1:
                bar.setStyleSheet("QProgressBar::chunk { background: #c22f2f; }")
            note = f"{core.size_text(free)} free of {core.size_text(total)}"
        else:
            note = f"{core.size_text(d.size)}, click to open" if not d.mount else "Connected" if d.network else "Not responding"
        b = card(icons.pixmap(*drive_look(d), size=48, ratio=ratio), name, note, bar)
        b.clicked.connect(lambda: app.go(d.mount) if d.mount else app.open_drive(d))
        if d.mount:
            b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda at: app.pop_menu(
                [("Open", lambda: app.go(d.mount)), ("Open in new tab", lambda: app.new_tab(d.mount)),
                 ("What's using space…", lambda: app.space_in(d.mount))], at=b.mapToGlobal(at)))
        return b


class Network(Cards):
    """Shared folders that are open or saved, and computers found nearby."""

    def __init__(self, app):
        super().__init__(app)
        self.found, self.when, self.looking = [], 0.0, False

    def rebuild(self):
        app, ratio = self.app, self.app.devicePixelRatioF()
        if not self.looking and time.monotonic() - self.when > 120:
            self.look()
        add, again = QPushButton("Connect to a shared folder…"), QPushButton("Look again")
        add.setObjectName("go")
        add.clicked.connect(lambda: app.connect_to())
        again.setEnabled(not self.looking)
        again.clicked.connect(lambda: (self.look(), self.rebuild()))
        open_, urls = [], set()
        for d in app.drives:
            if d.network:
                b = card(icons.pixmap("net", size=44, ratio=ratio), d.name, "Connected")
                b.clicked.connect(lambda _, d=d: app.go(d.mount))
                if ops.share_of(d.mount):
                    b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                    b.customContextMenuRequested.connect(lambda at, d=d, b=b: app.pop_menu(
                        [("Open", lambda: app.go(d.mount)), ("Disconnect", lambda: app.disconnect_from(d))],
                        at=b.mapToGlobal(at)))
                open_.append(b)
                urls.add(d.mount)
        saved = []
        for n in app.settings["network"]:
            if app.saved_path(n) in urls:
                continue
            b = card(icons.pixmap("net", size=44, ratio=ratio), n["name"], "Click to connect")
            b.clicked.connect(lambda _, n=n: app.connect_saved(n))
            b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda at, n=n, b=b: app.pop_menu(
                [("Connect", lambda: app.connect_saved(n)), ("Remove from this list", lambda: app.forget_saved(n))],
                at=b.mapToGlobal(at)))
            saved.append(b)
        near = []
        for name, url in self.found:
            b = card(icons.pixmap("pc", size=44, ratio=ratio), name, "SSH" if url.startswith("sftp") else "Shared folders")
            b.clicked.connect(lambda _, u=url: app.connect_to(u))
            near.append(b)
        self.fill([("Connected", open_, ""), ("Saved", saved, ""),
                   ("Computers nearby", near, "Looking…" if self.looking else
                    "None found. Some computers don't announce themselves, so you can also connect by typing an address.")],
                  row(add, again, None, gap=8))

    def look(self):
        self.looking = True

        def done(found):
            self.found, self.when, self.looking = found, time.monotonic(), False
            if self.app.pane().path == core.NET or self.isVisible():
                self.rebuild()
        background(network.find_computers, done, lambda _: done([]))


class Lock(Dialog):
    """Asks for the password of a new ZIP."""
    WIDTH = 450

    def __init__(self, app, name):
        super().__init__(app)
        self.setWindowTitle("ZIP with a password")
        out = QVBoxLayout(self)
        out.setContentsMargins(24, 20, 24, 18)
        out.setSpacing(10)
        out.addWidget(label(f"Make “{breakable(name)}”", "strong", True))
        form = QGridLayout()
        form.setVerticalSpacing(8)
        self.one, self.two = QLineEdit(), QLineEdit()
        for n, (words, box) in enumerate((("Password", self.one), ("Type it again", self.two))):
            tag = label(words)
            tag.setBuddy(box)
            box.setAccessibleName(words)
            box.setEchoMode(QLineEdit.EchoMode.Password)
            box.textChanged.connect(self.check)
            form.addWidget(tag, n, 0)
            form.addWidget(box, n, 1)
        self.show_ = QCheckBox("Show the password")
        self.show_.toggled.connect(self.reveal)
        form.addWidget(self.show_, 2, 1)
        out.addLayout(form)
        self.words = label("", "", True)
        out.addWidget(self.words)
        self.older = QCheckBox("Let Windows open it without another program")
        out.addWidget(self.older)
        out.addWidget(label("That uses an older, weak lock that can be broken. Without it, Windows needs a free program such as 7-Zip.", "dim", True))
        out.addWidget(label("If you forget the password, the files in the ZIP can't be recovered. The names of the files can still be seen, "
                            "and your originals stay as they are.", "dim", True))
        self.ok, cancel = QPushButton("Make ZIP"), QPushButton("Cancel")
        self.ok.setObjectName("go")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        out.addLayout(row(None, self.ok, cancel, gap=8))
        self.check()

    def reveal(self, on):
        for box in (self.one, self.two):
            box.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)

    def check(self):
        one, two = self.one.text(), self.two.text()
        why = archives.password_trouble(one) or ("Those two don't match." if two and not one.startswith(two) or len(two) > len(one) else "")
        self.ok.setEnabled(bool(one) and one == two and not why)
        if why != self.words.text() or not self.isVisible():
            self.words.setText(why)
            self.words.setVisible(bool(why))
            if self.isVisible():
                self.fit()


class OpenWith(Dialog):
    """Every program on the computer, with a box to type in. Also takes a command, or a program's own file."""
    WIDTH = 480

    def __init__(self, app, paths, likely):
        super().__init__(app)
        self.app, self.paths, self.likely, self.picked = app, paths, likely, None
        self.setWindowTitle("Open with")
        out = QVBoxLayout(self)
        out.setContentsMargins(22, 18, 22, 16)
        out.setSpacing(10)
        name = os.path.basename(paths[0])
        out.addWidget(label(f"Open “{breakable(name)}” with" if len(paths) == 1 else f"Open {len(paths)} files with", "strong", True))
        self.box = QLineEdit()
        self.box.setPlaceholderText("Type the name of a program")
        self.box.setAccessibleName("Program")
        self.box.setClearButtonEnabled(True)
        self.box.textChanged.connect(self.fill)
        self.box.installEventFilter(self)
        out.addWidget(self.box)
        self.list = QListWidget()
        self.list.setAccessibleName("Programs")
        self.list.setObjectName("programs")
        self.list.setIconSize(QSize(24, 24))
        self.list.setMinimumHeight(300)
        self.list.currentItemChanged.connect(lambda *_: self.chosen())
        self.list.itemActivated.connect(lambda _: self.go())
        out.addWidget(self.list, 1)
        self.note = label("", "dim", True)
        out.addWidget(self.note)
        self.terminal = QCheckBox("It works in a terminal window (like nano or vim)")
        out.addWidget(self.terminal)
        kind = app.kind_words(paths[0]) if len({app.likely_apps(p)[0] for p in paths[:50]}) == 1 else ""
        self.always = QCheckBox(f"Always use it for this kind of file ({kind})")
        self.always.setVisible(bool(kind))
        out.addWidget(self.always)
        browse, self.yes, no = QPushButton("Browse…"), QPushButton("Open"), QPushButton("Cancel")
        browse.setToolTip("Pick the program's own file, such as an AppImage")
        self.yes.setObjectName("go")
        self.yes.setDefault(True)
        browse.setAutoDefault(False)
        no.setAutoDefault(False)
        browse.clicked.connect(self.browse)
        self.yes.clicked.connect(self.go)
        no.clicked.connect(self.reject)
        out.addLayout(row(browse, None, self.yes, no, gap=8))
        self.fill()
        background(core.apps, self.renew)               # a program may have been installed since the window opened

    def renew(self, found):
        try:
            if found.keys() != self.app.apps.keys():
                self.app.apps = found
                self.fill()
        except RuntimeError:
            pass                                        # closed meanwhile

    def put(self, app, words=""):
        item = QListWidgetItem(icons.app_icon(app.icon, self.app.colors["ink"]), words or app.name)
        item.setData(PATH, app)
        item.setSizeHint(QSize(0, max(34, self.fontMetrics().height() + 14)))
        self.list.addItem(item)

    def head(self, words):
        item = QListWidgetItem(words)
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        item.setSizeHint(QSize(0, self.fontMetrics().height() + 14))
        self.list.addItem(item)

    def fill(self):
        text = self.box.text().strip()
        self.list.clear()
        every, names = [], set()
        for a in sorted(self.app.apps.values(), key=lambda a: (core.natural(a.name), not a.takes)):
            if a.name not in names:
                names.add(a.name)
                every.append(a)
        typed = None
        if text:
            fits = core.find_apps(every, text)
            for a in fits:
                self.put(a)
            typed = core.command(text)
            if typed and not any(os.path.basename(text.split()[0]).lower() in a.words.lower().split() for a in fits):
                self.put(typed, f"Run “{text}”")
        else:
            if self.likely:
                self.head("Suggested")
                for a in self.likely:
                    self.put(a)
                self.head("All programs")
            for a in every:
                self.put(a)
        for n in range(self.list.count()):
            if self.list.item(n).data(PATH):
                self.list.setCurrentRow(n)
                break
        self.chosen()

    def chosen(self):
        item = self.list.currentItem()
        self.picked = item.data(PATH) if item else None
        self.yes.setEnabled(bool(self.picked))
        self.note.setText("" if self.list.count() else "No program by that name was found. If you know where it is, choose Browse.")
        for w, on in ((self.note, not self.list.count()), (self.terminal, bool(self.picked and self.picked.key.startswith("run:")))):
            if w.isVisibleTo(self) != on:
                w.setVisible(on)
                if self.isVisible():
                    self.fit()

    def eventFilter(self, who, event):
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_PageDown, Qt.Key.Key_PageUp):
            self.list.keyPressEvent(event)              # move through the list while typing
            return True
        return super().eventFilter(who, event)

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a program", core.HOME)
        if not path:
            return
        found = core.read_app(path, "file:" + path) if path.endswith(".desktop") else core.command(shlex.quote(path))
        if not found:
            self.app.trouble("That file isn't set up to run as a program. For an AppImage, open its Properties in Dolphin, "
                             "choose Permissions, and allow running it.")
            return
        self.picked = found
        self.accept()

    def go(self):
        if not self.picked:
            return
        if self.picked.key.startswith("run:") and self.terminal.isChecked():
            self.picked = core.command(self.picked.key[4:], True)
        self.accept()


class Update(Dialog):
    """Downloads the new version, installs it, and offers to start it."""
    WIDTH = 440

    def __init__(self, app, found):
        super().__init__(app)
        self.app, self.found, self.stage, self.state = app, found, "", {}
        self.setWindowTitle("Update SMC Explorer")
        out = QVBoxLayout(self)
        out.setContentsMargins(24, 20, 24, 18)
        out.setSpacing(12)
        self.title = label("", "strong", True)
        self.words = label("", wrap=True)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.yes, self.no = QPushButton(), QPushButton()
        self.yes.setObjectName("go")
        self.yes.clicked.connect(self.act)
        self.no.clicked.connect(self.reject)
        for w in (self.title, self.words, self.bar):
            out.addWidget(w)
        out.addStretch(1)
        out.addLayout(row(None, self.yes, self.no, gap=8))
        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self.count)
        if found.url and updates.can_install():
            self.start()
        else:
            self.show_stage("page", f"SMC Explorer {found} is available",
                            f"You have {__version__}. This one has to be downloaded from its web page.", "Open the download page", "Not now")

    def show_stage(self, stage, title, words, yes="", no=""):
        self.stage = stage
        self.title.setText(title)
        self.words.setText(words)
        self.bar.setVisible(stage in ("download", "install"))
        self.yes.setText(yes)
        self.yes.setVisible(bool(yes))
        self.no.setText(no)
        self.no.setVisible(bool(no))
        if self.isVisible():
            self.fit()

    def start(self):
        self.state = state = {"done": 0}
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.show_stage("download", f"Downloading SMC Explorer {self.found}…", f"You have {__version__}.", no="Cancel")
        self.timer.start()
        background(lambda: updates.fetch(self.found, state), self.fetched, self.failed)

    def count(self):
        self.bar.setValue(self.state["done"] * 1000 // self.found.size)

    def fetched(self, path):
        self.timer.stop()
        self.bar.setRange(0, 0)
        self.show_stage("install", f"Installing SMC Explorer {self.found}…", "Type your password if your system asks for it.")
        background(lambda: updates.install(path, self.found), self.finished_update, self.failed)

    def finished_update(self, _):
        self.app.updated()
        self.show_stage("done", f"SMC Explorer {self.found} is installed", "It starts the next time you open SMC Explorer, or you can restart it now.",
                        "Restart now", "Later")

    def failed(self, why):
        self.timer.stop()
        if self.state.get("stop"):
            return
        if isinstance(why, updates.Trouble):
            words = str(why)
        else:
            words = "Something went wrong with the update."
        self.show_stage("again" if isinstance(why, updates.Declined) else "page", "Not updated", words + f" You still have {__version__}.",
                        "Try again" if isinstance(why, updates.Declined) else "Open the download page", "Close")

    def act(self):
        if self.stage == "again":
            self.start()
            return
        restart = self.stage == "done"
        self.accept()
        QTimer.singleShot(0, self.app.restart if restart else self.app.open_download_page)

    def reject(self):
        if self.stage == "install":                 # it can't be stopped halfway, so the window stays
            return
        self.state["stop"] = True
        super().reject()


class Connect(Dialog):
    """Asks for a shared folder's address, then for a name and password only if they're needed."""
    WIDTH = 470

    def __init__(self, app, url="", user="", ask_now=""):
        super().__init__(app)
        self.app, self.path, self.busy, self.closed = app, "", False, False
        self.setWindowTitle("Connect to a shared folder")
        out = QVBoxLayout(self)
        out.setContentsMargins(24, 20, 24, 18)
        out.setSpacing(10)
        out.addWidget(label("Address", "strong"))
        self.address = QLineEdit(url)
        self.address.setPlaceholderText("\\\\computer\\folder")
        self.address.setAccessibleName("Address")
        self.address.textEdited.connect(self.edited)
        out.addWidget(self.address)
        out.addWidget(label("Type just the computer's name to see what it shares. For a Linux computer or a Raspberry Pi with SSH, "
                            "use sftp://name@computer.", "dim", True))
        self.list = QListWidget()
        self.list.setAccessibleName("Shared folders")
        self.list.setIconSize(QSize(24, 24))
        self.list.setMinimumHeight(150)
        self.list.itemDoubleClicked.connect(lambda _: self.go())
        out.addWidget(self.list)
        self.login = QWidget()
        form = QGridLayout(self.login)
        form.setContentsMargins(0, 4, 0, 0)
        form.setVerticalSpacing(8)
        self.user, self.password = QLineEdit(user), QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.keep = QCheckBox("Remember this password")
        for n, (words, box) in enumerate((("User name", self.user), ("Password", self.password))):
            tag = label(words)
            tag.setBuddy(box)
            box.setAccessibleName(words)
            form.addWidget(tag, n, 0)
            form.addWidget(box, n, 1)
        form.addWidget(self.keep, 2, 1)
        out.addWidget(self.login)
        self.save = QCheckBox("Keep it on the Network page")
        self.save.setChecked(True)
        out.addWidget(self.save)
        self.words = label("", "", True)
        out.addWidget(self.words)
        self.ok, cancel = QPushButton("Connect"), QPushButton("Cancel")
        self.ok.setObjectName("go")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.go)
        cancel.clicked.connect(self.reject)
        out.addLayout(row(None, self.ok, cancel, gap=8))
        self.list.hide()
        self.login.setVisible(bool(ask_now))
        self.words.setText(ask_now)
        self.finished.connect(lambda _: setattr(self, "closed", True))
        if url and not ask_now:
            QTimer.singleShot(0, self.go)
        elif ask_now:
            (self.password if user else self.user).setFocus()

    def edited(self):
        self.list.clear()
        self.list.hide()
        self.words.setText("")

    def say(self, text):
        self.words.setText(text)
        self.fit()

    def go(self, trust=False):
        if self.busy:
            return
        try:
            url, user = network.tidy(self.address.text())
        except OSError as e:
            return self.say(str(e))
        if user and not self.user.text():
            self.user.setText(user)
        user, password = self.user.text().strip(), self.password.text()
        if not self.login.isHidden() and not user:
            self.user.setFocus()
            return self.say("Type a user name and password for that computer.")
        picked = self.list.currentItem()
        if url.startswith("smb:") and not network.parts_of(url) and picked and not self.list.isHidden():
            url = network.tidy(f"{url}{network.quote(picked.text(), safe='')}")[0]
        listing = url.startswith("smb:") and not network.parts_of(url)
        if url.startswith("sftp:") and not user:
            self.login.show()
            self.user.setFocus()
            return self.say("Type your user name and password on that computer.")
        self.busy = True
        self.ok.setEnabled(False)
        self.say("Asking what it shares…" if listing else "Connecting…")

        def work():
            if listing:
                return network.shares(url, user, password)
            path = network.connect(url, user, password, trust)
            kept = network.remember(url, user, password) if self.keep.isChecked() and password else None
            return path, kept

        def done(result):
            if self.closed:
                return
            self.busy = False
            self.ok.setEnabled(True)
            if listing:
                self.list.clear()
                for name in result:
                    QListWidgetItem(icons.icon("folder", "blue"), name, self.list)
                self.list.setVisible(bool(result))
                self.list.setCurrentRow(0)
                self.list.setFocus()
                return self.say("Choose a folder, then press Connect." if result else "That computer isn't sharing any folders "
                                                                                      "with this sign-in.")
            self.path, kept = result
            if self.save.isChecked():
                self.app.save_network(url, user)
            if kept is False:
                self.app.trouble("Connected, but the password couldn't be saved. You'll be asked for it next time.")
            self.accept()

        def failed(e):
            if self.closed:
                return
            self.busy = False
            self.ok.setEnabled(True)
            if isinstance(e, network.NeedLogin):
                self.login.show()
                self.say("That name or password wasn't accepted." if e.wrong else "This computer wants a user name and password.")
                (self.password if self.user.text() else self.user).setFocus()
                self.password.selectAll()
            elif isinstance(e, network.NeedTrust):
                box = QMessageBox(QMessageBox.Icon.Question, "New computer", "", parent=self)
                box.setTextFormat(Qt.TextFormat.PlainText)
                box.setText("You haven't connected to this computer before.")
                box.setInformativeText(f"{e}\n\nIf this is your own computer on your own network, it's normal to see this once.")
                yes = box.addButton("Connect", QMessageBox.ButtonRole.AcceptRole)
                box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
                box.exec()
                if box.clickedButton() is yes:
                    self.go(True)
                else:
                    self.say("")
            else:
                self.say(ops.explain(e))
        background(work, done, failed)


STARTS = {"home": "Home", "pc": "This PC", "net": "Network", "last": "The last folder I was in", "tabs": "The tabs I had open last time", "folder": "A folder I choose"}


class Options(Dialog):
    WIDTH = 460

    def __init__(self, app):
        super().__init__(app)
        from . import updates
        self.setWindowTitle("Options")
        self.app, s = app, app.settings
        out = QVBoxLayout(self)
        out.setContentsMargins(24, 20, 24, 18)
        out.setSpacing(9)

        def head(words):
            if out.count():
                out.addSpacing(10)
            out.addWidget(label(words, "strong"))

        def tick(words, on):
            b = QCheckBox(words)
            b.setChecked(on)
            out.addWidget(b)
            return b
        head("Opening")
        self.start = QComboBox()
        self.start.setAccessibleName("Open SMC Explorer to")
        for key, words in STARTS.items():
            self.start.addItem(words, key)
        self.start.setCurrentIndex(max(0, self.start.findData(s["start"])))
        tag = label("Open SMC Explorer to")
        tag.setBuddy(self.start)
        out.addLayout(row(tag, self.start, None, gap=10))
        self.folder = QLineEdit(s["start_folder"] or core.HOME)
        self.folder.setAccessibleName("Folder to open")
        choose = QPushButton("Choose…")
        choose.clicked.connect(self.choose)
        self.pick = QWidget()
        self.pick.setLayout(row(self.folder, choose, gap=8))
        out.addWidget(self.pick)
        self.start.currentIndexChanged.connect(self.changed)
        self.tabs = tick("Open each folder in a new tab", s["new_tabs"])
        head("Showing files")
        self.hidden_ = tick("Hidden files", s["hidden"])
        self.extensions = tick("File name extensions", s["extensions"])
        self.letters = tick("Drive letters", s["letters"])
        self.preview = tick("Preview pane", s["preview"])
        head("Look")
        self.theme = QComboBox()
        self.theme.setAccessibleName("Theme")
        for key, words in (("light", "Light"), ("dark", "Dark"), ("system", "Match the system")):
            self.theme.addItem(words, key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(s["theme"])))
        tag = label("Theme")
        tag.setBuddy(self.theme)
        out.addLayout(row(tag, self.theme, None, gap=10))
        self.frame_ = tick("Standard window title bar", s["frame"])
        head("Background picture")
        self.was = s["picture"], s["picture_strength"]
        add, self.drop = QPushButton("Choose…"), QPushButton("Remove")
        add.setAccessibleName("Choose a background picture")
        self.drop.setAccessibleName("Remove the background picture")
        add.clicked.connect(self.choose_picture)
        self.drop.clicked.connect(lambda: self.show_picture(""))
        self.strength = QSlider(Qt.Orientation.Horizontal)
        self.strength.setRange(5, 100)
        self.strength.setPageStep(10)
        self.strength.setValue(s["picture_strength"])
        self.strength.setMinimumWidth(150)
        self.strength.setAccessibleName("Opacity")
        self.percent = label()
        self.percent.setMinimumWidth(self.fontMetrics().horizontalAdvance("100%") + 4)
        tag = label("Opacity")
        tag.setBuddy(self.strength)
        self.strength.valueChanged.connect(lambda _: self.show_picture(s["picture"]))
        out.addLayout(row(add, self.drop, None, tag, self.strength, self.percent, gap=8))
        self.show_picture(s["picture"])
        head("Updates")
        self.updates = tick("Tell me about new versions", updates.load()["check"])
        self.words = label("", "", True)
        out.addWidget(self.words)
        ok, cancel = QPushButton("OK"), QPushButton("Cancel")
        ok.setObjectName("go")
        ok.setDefault(True)
        ok.clicked.connect(self.finish)
        cancel.clicked.connect(self.reject)
        out.addLayout(row(None, ok, cancel, gap=8))
        self.changed()

    def changed(self):
        self.pick.setVisible(self.start.currentData() == "folder")
        self.words.setText("")
        if self.isVisible():
            self.fit()

    def show_picture(self, name):
        """Shown behind the files straight away; Cancel puts the old one back."""
        self.app.set_picture(name, self.strength.value())
        for w in (self.drop, self.strength):
            w.setEnabled(bool(name))
        self.percent.setText(f"{self.strength.value()}%")

    def choose_picture(self):
        kinds = " ".join(f"*.{t}" for t in sorted(self.app.thumbs.TYPES))
        path, _ = QFileDialog.getOpenFileName(self, "Choose a picture", self.app.dirs.get("Pictures", core.HOME), f"Pictures ({kinds})")
        if path:
            try:
                self.show_picture(icons.keep_background(path))
            except (OSError, ValueError) as e:
                QMessageBox.warning(self, "SMC Explorer", str(e) if isinstance(e, ValueError) else ops.explain(e, path))

    def reject(self):
        self.app.set_picture(*self.was)
        icons.tidy_backgrounds(self.was[0])
        super().reject()

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a folder", self.folder.text())
        if path:
            self.folder.setText(path)

    def finish(self):
        folder = os.path.abspath(os.path.expanduser(self.folder.text().strip() or core.HOME))
        if self.start.currentData() == "folder" and not os.path.isdir(folder):
            self.words.setText("That folder can't be found. Check the spelling, or press Choose.")
            return self.fit()
        icons.tidy_backgrounds(self.app.settings["picture"])
        self.app.apply_options({
            "picture": self.app.settings["picture"], "picture_strength": self.strength.value(),
            "start": self.start.currentData(), "start_folder": folder if self.start.currentData() == "folder" else
            self.app.settings["start_folder"], "new_tabs": self.tabs.isChecked(), "hidden": self.hidden_.isChecked(),
            "extensions": self.extensions.isChecked(), "letters": self.letters.isChecked(), "preview": self.preview.isChecked(),
            "theme": self.theme.currentData(), "frame": self.frame_.isChecked()}, self.updates.isChecked())
        self.accept()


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
            if not pane.blocked:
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
        self.move((self.parent().width() - self.width()) // 2, self.parent().split.geometry().bottom() - self.height() - 16)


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
                for where, dirs, names in os.walk(item.path):
                    folders += len(dirs)
                    for n in names:
                        if self.stop:
                            return None
                        try:
                            total += os.lstat(os.path.join(where, n)).st_size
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
