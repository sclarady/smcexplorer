# SPDX-License-Identifier: GPL-3.0-or-later
"""The list of files: its data, how it is drawn, and dragging."""
import os
from collections import OrderedDict

from PyQt6.QtCore import (QAbstractTableModel, QMimeData, QModelIndex, QObject, QRect, QRunnable, QSize, Qt, QThreadPool,
                          QTimer, QUrl, pyqtSignal)
from PyQt6.QtGui import QColor, QDrag, QImage, QImageReader, QPainter, QPixmap
from PyQt6.QtWidgets import (QAbstractItemView, QLineEdit, QListView, QStyle, QStyledItemDelegate, QTreeView)

from . import core, icons
from .ops import place_id, share_of, split_name

ENTRY = Qt.ItemDataRole.UserRole + 1
VIEWS = {  # name: (words, icon size, cell size, icon above the words, second line)
    "xl": ("Extra large icons", 128, (164, 190), True, False), "l": ("Large icons", 80, (128, 140), True, False),
    "m": ("Medium icons", 52, (108, 108), True, False), "s": ("Small icons", 22, (190, 32), False, False),
    "list": ("List", 22, (260, 30), False, False), "details": ("Details", 24, None, False, False),
    "tiles": ("Tiles", 52, (250, 72), False, True), "content": ("Content", 44, (0, 62), False, True)}
SORTS = {"name": "Name", "date": "Date modified", "type": "Type", "size": "Size"}


class _Signals(QObject):
    done = pyqtSignal(object)
    failed = pyqtSignal(object)


_running = set()


class _Task(QRunnable):
    def __init__(self, work, done, failed):
        super().__init__()
        self.work, self.signals = work, _Signals()
        self.setAutoDelete(False)
        self.signals.done.connect(lambda r: self.end(done, r))
        self.signals.failed.connect(lambda e: self.end(failed, e))
        _running.add(self)

    def end(self, then, value):
        _running.discard(self)
        if then:
            then(value)

    def run(self):
        try:
            result = self.work()
        except Exception as e:      # shown to the person by the caller
            self.signals.failed.emit(e)
        else:
            self.signals.done.emit(result)


def background(work, done=None, failed=None, pool=None):
    """Runs work on another thread, then done(result) or failed(error) in the window. If that window has been closed
    and thrown away by then, nobody is waiting for the answer any more."""
    def quiet(act):
        def tell(what):
            try:
                act(what)
            except RuntimeError as e:
                if "has been deleted" not in str(e):
                    raise
        return act and tell
    done, failed = quiet(done), quiet(failed)
    (pool or QThreadPool.globalInstance()).start(_Task(work, done, failed))


class Thumbs(QObject):
    """Small pictures of picture files, made in the background and kept while the app is open."""
    ready = pyqtSignal(str)
    TYPES = {bytes(t).decode() for t in QImageReader.supportedImageFormats()} - {"svg", "svgz", "pdf"}

    def __init__(self):
        super().__init__()
        self.kept, self.waiting = OrderedDict(), set()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)

    def get(self, e):
        if e.folder or e.broken or e.ending not in self.TYPES or not e.size or \
                e.size > (12_000_000 if share_of(e.path) else 80_000_000):
            return None
        key = (e.path, e.mtime, e.size)
        if key in self.kept:
            self.kept.move_to_end(key)
            return self.kept[key]
        if key not in self.waiting:
            self.waiting.add(key)
            background(lambda: self.make(e.path), lambda image: self.store(key, image), lambda _: self.store(key, None),
                       self.pool)
        return None

    @staticmethod
    def make(path):
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid() and (size.width() > 320 or size.height() > 320):
            reader.setScaledSize(size.scaled(320, 320, Qt.AspectRatioMode.KeepAspectRatio))
        image = reader.read()
        return image if not image.isNull() else None

    def store(self, key, image):
        self.waiting.discard(key)
        self.kept[key] = QPixmap.fromImage(image) if isinstance(image, QImage) else None
        while len(self.kept) > 600:
            self.kept.popitem(last=False)
        if image is not None:
            self.ready.emit(key[0])


class Model(QAbstractTableModel):
    renamed = pyqtSignal(object, str)

    def __init__(self, app):
        super().__init__()
        self.app = app                          # the window: settings, thumbs, cut, dirs
        self.all, self.rows, self.where = [], [], {}
        self.location = ""                      # words for the fifth column, when it is used
        app.thumbs.ready.connect(self.redraw)

    def fill(self, entries):
        self.beginResetModel()
        self.all = entries
        self._arrange()
        self.endResetModel()

    def _arrange(self):
        s = self.app.settings
        rows = [e for e in self.all if s["hidden"] or not e.hidden]
        rows.sort(key=lambda e: core.natural(e.name))
        how = {"date": lambda e: e.mtime, "size": lambda e: e.size,
               "type": lambda e: core.type_text(e).lower()}.get(s["sort"])
        if how:
            rows.sort(key=how, reverse=s["descending"])
        elif s["descending"]:
            rows.reverse()
        rows.sort(key=lambda e: not e.folder)
        self.rows = rows
        self.where = {e.path: i for i, e in enumerate(rows)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 5

    def flags(self, index):
        F = Qt.ItemFlag
        if not index.isValid():
            return F.NoItemFlags
        f = F.ItemIsEnabled | F.ItemIsSelectable | F.ItemIsDragEnabled | F.ItemIsDropEnabled
        return f | F.ItemIsEditable if index.column() == 0 else f

    def headerData(self, n, way, role=Qt.ItemDataRole.DisplayRole):
        if way == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                return ("Name", "Date deleted" if self.location == "Original location" else "Date modified", "Type", "Size",
                        self.location)[n]
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return (Qt.AlignmentFlag.AlignRight if n == 3 else Qt.AlignmentFlag.AlignLeft) | \
                    Qt.AlignmentFlag.AlignVCenter
        return None

    def label(self, e):
        if not self.app.settings["extensions"] and not e.folder and e.ending in core.KIND_OF:
            return os.path.splitext(e.name)[0]
        return e.name

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        e, n, R = self.rows[index.row()], index.column(), Qt.ItemDataRole
        if role == ENTRY:
            return e
        if role == R.DisplayRole:
            if n == 0:
                return self.label(e).replace("\n", " ")
            if n == 1:
                return core.date_text(e.mtime)
            if n == 2:
                return core.type_text(e)
            if n == 3:
                return "" if e.folder else core.size_text(e.size)
            return os.path.dirname(e.trashed.original if e.trashed else e.path)
        if role == R.EditRole and n == 0:
            return e.name
        if role == R.DecorationRole and n == 0:
            return icons.plain(icons.pixmap(*icons.look_of(e, self.app.dirs), size=24,
                                            ratio=self.app.devicePixelRatioF()))
        if role == R.ForegroundRole and (n or self.faded(e)):
            return QColor(self.app.colors["off" if self.faded(e) else "dim"])
        if role == R.TextAlignmentRole:
            return (Qt.AlignmentFlag.AlignRight if n == 3 else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignVCenter
        if role == R.ToolTipRole and n == 0:
            return e.name if len(e.name) > 24 else None
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role == Qt.ItemDataRole.EditRole and index.column() == 0:
            self.renamed.emit(self.rows[index.row()], value)
        return False

    def faded(self, e):
        return e.path in self.app.cut or e.hidden

    def redraw(self, path=None):
        if path is None:
            if self.rows:
                self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 4))
        elif path in self.where:
            i = self.index(self.where[path], 0)
            self.dataChanged.emit(i, i)


class _Rename:
    """The box for typing a new name, with everything but the ending selected."""

    def createEditor(self, parent, option, index):
        box = QLineEdit(parent)
        box.setObjectName("rename")
        return box

    def setEditorData(self, box, index):
        e = index.data(ENTRY)
        if box.text():
            return
        box.setText(e.name)
        many = len(split_name(e.name, e.folder)[0]) or len(e.name)
        later = QTimer(box, singleShot=True)                # the list selects everything first, so wait for that
        later.timeout.connect(lambda: box.setSelection(0, many))
        later.start(0)


class RowDelegate(_Rename, QStyledItemDelegate):
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        view = self.parent()
        if view.target >= 0 and index.row() == view.target:
            option.state |= QStyle.StateFlag.State_Selected
        option.decorationSize = QSize(24, 24)

    def updateEditorGeometry(self, box, option, index):
        box.setGeometry(option.rect.adjusted(34, 3, -2, -3))


class GridDelegate(_Rename, QStyledItemDelegate):
    """Draws every view except Details."""

    def __init__(self, view, app):
        super().__init__(view)
        self.app = app

    def shape(self):
        return VIEWS[self.app.settings["view"]]

    def cell(self):
        _, _, cell, _, _ = self.shape()
        if not cell:
            return QSize(100, 100)
        extra = self.parent().fontMetrics().height() - 17
        width = cell[0] or max(200, self.parent().viewport().width() - 4)
        return QSize(width, cell[1] + max(0, extra) * (2 if cell[1] > 60 else 1))

    def sizeHint(self, option, index):
        return self.cell()

    def parts(self, rect):
        """Where the icon and the words go."""
        _, size, _, above, _ = self.shape()
        r = rect.adjusted(3, 2, -3, -2)
        if above:
            pic = QRect(r.x() + (r.width() - size) // 2, r.y() + 6, size, size)
            return r, pic, QRect(r.x() + 5, pic.bottom() + 6, r.width() - 10, r.bottom() - pic.bottom() - 8)
        pic = QRect(r.x() + 6, r.y() + (r.height() - size) // 2, size, size)
        return r, pic, QRect(pic.right() + 9, r.y(), r.right() - pic.right() - 14, r.height())

    def paint(self, p, option, index):
        e = index.data(ENTRY)
        if not e:
            return
        view, c = self.parent(), self.app.colors
        _, size, _, above, second = self.shape()
        r, pic, text = self.parts(option.rect)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        S = QStyle.StateFlag
        back = "sel" if option.state & S.State_Selected or view.target == index.row() else \
            "hov" if option.state & S.State_MouseOver else ""
        if back:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c[back]))
            p.drawRoundedRect(r, 6, 6)
        if option.state & S.State_HasFocus and not option.state & S.State_Selected:
            p.setPen(QColor(c["acc"]))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, 6, 6)
        faded = index.model().faded(e)
        p.setOpacity(.5 if faded else 1)
        thumb = self.app.thumbs.get(e) if size >= 40 else None
        if thumb:
            fit = thumb.size().scaled(pic.size(), Qt.AspectRatioMode.KeepAspectRatio) \
                if max(thumb.width(), thumb.height()) > size else thumb.size()
            p.drawPixmap(QRect(pic.x() + (size - fit.width()) // 2, pic.y() + (size - fit.height()) // 2, fit.width(),
                               fit.height()), thumb)
        else:
            p.drawPixmap(pic, icons.pixmap(*icons.look_of(e, self.app.dirs), size=size,
                                           ratio=self.app.devicePixelRatioF()))
        p.setOpacity(1)
        p.setPen(QColor(c["dim" if faded else "ink"]))
        fm, A = option.fontMetrics, Qt.AlignmentFlag
        name = index.data()
        if above:
            lines = max(1, text.height() // fm.height())
            name = fm.elidedText(name, Qt.TextElideMode.ElideMiddle, max(30, int(text.width() * lines * .88)))
            p.drawText(text, int(A.AlignHCenter | A.AlignTop) | int(Qt.TextFlag.TextWrapAnywhere.value
                       if " " not in name.strip() or max(map(fm.horizontalAdvance, name.split())) > text.width()
                       else Qt.TextFlag.TextWordWrap.value), name)
        elif second:
            half = text.center().y()
            p.drawText(QRect(text.x(), half - fm.height(), text.width(), fm.height()), A.AlignLeft | A.AlignBottom,
                       fm.elidedText(name, Qt.TextElideMode.ElideMiddle, text.width()))
            words = core.type_text(e) + ("" if e.folder else ", " + core.size_text(e.size))
            if self.app.settings["view"] == "content":
                words += "    " + core.date_text(e.mtime)
            p.setPen(QColor(c["dim"]))
            p.drawText(QRect(text.x(), half + 1, text.width(), fm.height()), A.AlignLeft | A.AlignTop,
                       fm.elidedText(words, Qt.TextElideMode.ElideRight, text.width()))
        else:
            p.drawText(text, A.AlignLeft | A.AlignVCenter,
                       fm.elidedText(name, Qt.TextElideMode.ElideMiddle, text.width()))
        p.restore()

    def updateEditorGeometry(self, box, option, index):
        _, _, text = self.parts(option.rect)
        high = option.fontMetrics.height() + 9
        top = text.y() if self.shape()[3] else text.center().y() - high // 2
        box.setGeometry(text.x() - 3, top, text.width() + 6, high)


def mime_of(paths, cut=False):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(p) for p in paths])
    data.setText("\n".join(paths))
    data.setData("application/x-kde-cutselection", b"1" if cut else b"0")       # so Dolphin and others understand
    listed = "\n".join(bytes(QUrl.fromLocalFile(p).toEncoded()).decode() for p in paths)
    data.setData("x-special/gnome-copied-files", (("cut\n" if cut else "copy\n") + listed).encode())
    return data


def paths_in(data):
    return [u.toLocalFile() for u in data.urls() if u.isLocalFile()] if data.hasUrls() else []


def drop_moves(event, paths, target):
    """Like Windows: move on the same drive, copy to another. Ctrl always copies and Shift always moves."""
    keys = event.modifiers()
    if keys & Qt.KeyboardModifier.ControlModifier:
        return False
    if keys & Qt.KeyboardModifier.ShiftModifier or target == core.TRASH:
        return True
    try:
        return all(place_id(p) == place_id(os.path.realpath(target)) for p in paths)
    except OSError:
        return False


class FileView:
    """What the Details list and the icon views have in common."""

    def prepare(self, app, pane):
        self.app, self.pane, self.target = app, pane, -1
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setMouseTracking(True)
        self.setAutoScroll(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.menu)
        self.doubleClicked.connect(lambda i: app.open_entries([i.data(ENTRY)]))

    def menu(self, at):
        index = self.indexAt(at)
        if not index.isValid():
            self.clearSelection()
        self.app.item_menu(self.viewport().mapToGlobal(at), index.isValid())

    def busy_editing(self):
        return self.state() == QAbstractItemView.State.EditingState

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self.busy_editing() and \
                not event.modifiers() & Qt.KeyboardModifier.AltModifier:
            self.app.open_entries(self.pane.selected())
            return
        super().keyPressEvent(event)

    # ---- dragging
    def startDrag(self, _):
        chosen = self.pane.selected()
        if not chosen or self.pane.path == core.TRASH:
            return
        drag = QDrag(self)
        drag.setMimeData(mime_of([e.path for e in chosen]))
        drag.setPixmap(icons.pixmap(*icons.look_of(chosen[0], self.app.dirs), size=48, ratio=self.app.devicePixelRatioF()))
        self.app.toast.hide()                   # it would take a drop that lands on it
        A = Qt.DropAction
        drag.exec(A.CopyAction | A.MoveAction, A.CopyAction)

    def dragEnterEvent(self, event):
        if paths_in(event.mimeData()):
            self.app.toast.hide()               # for drags from another window
            event.acceptProposedAction()

    def _aim(self, event):
        """(row or -1, folder the drop would go to or "")"""
        paths = paths_in(event.mimeData())
        index = self.indexAt(event.position().toPoint())
        e = index.data(ENTRY) if index.isValid() else None
        if self.pane.path == core.TRASH:
            return -1, core.TRASH if paths else ""
        if e and e.folder and e.path not in paths:
            return index.row(), e.path
        here = self.pane.path if self.pane.real() and not self.pane.words else ""
        if here and all(os.path.dirname(p) == here for p in paths) and \
                not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return -1, ""
        return -1, here

    def dragMoveEvent(self, event):
        super().dragMoveEvent(event)            # scrolls the list near its edges
        row, folder = self._aim(event)
        if row != self.target:
            self.target = row
            self.viewport().update()
        if folder:
            moves = drop_moves(event, paths_in(event.mimeData()), folder)
            event.setDropAction(Qt.DropAction.MoveAction if moves else Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.target = -1
        self.viewport().update()

    def dropEvent(self, event):
        _, folder = self._aim(event)
        self.target = -1
        self.viewport().update()
        self.setState(QAbstractItemView.State.NoState)
        if folder:
            paths = paths_in(event.mimeData())
            moves = drop_moves(event, paths, folder)
            event.setDropAction(Qt.DropAction.CopyAction)       # we do the moving, so the sender must not
            event.accept()
            self.app.drop(paths, folder, moves)
        else:
            event.ignore()


class Details(FileView, QTreeView):
    def __init__(self, app, pane, model):
        super().__init__()
        self.setModel(model)
        self.prepare(app, pane)
        self.setItemDelegate(RowDelegate(self))
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAllColumnsShowFocus(True)
        self.setIconSize(QSize(24, 24))
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        head = self.header()
        head.setStretchLastSection(False)
        head.setSectionsClickable(True)
        head.setSortIndicatorShown(True)
        head.setMinimumSectionSize(60)
        head.setHighlightSections(False)

    def fit(self):
        """The Name column takes whatever room the others leave."""
        room = self.viewport().width()
        paired, by = self.pane.paired, self.app.settings["sort"]
        self.setColumnHidden(2, paired and room < 600 and by != "type")        # side by side there isn't room for everything
        self.setColumnHidden(3, paired and room < 460 and by != "size")
        self.setColumnHidden(1, paired and room < 330 and by != "date")
        others = sum(self.columnWidth(n) for n in (1, 2, 3))
        if not self.isColumnHidden(4):
            self.setColumnWidth(4, max(150, (room - others) // 2))
            others += self.columnWidth(4)
        self.setColumnWidth(0, max(130 if paired else 180, room - others))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


class Icons(FileView, QListView):
    def __init__(self, app, pane, model):
        super().__init__()
        self.setModel(model)
        self.prepare(app, pane)
        self.setItemDelegate(GridDelegate(self, app))
        self.setUniformItemSizes(True)
        self.setLayoutMode(QListView.LayoutMode.Batched)
        self.setBatchSize(500)
        self.setSelectionRectVisible(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

    def arrange(self):
        view = self.app.settings["view"]
        listed = view == "list"
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.TopToBottom if listed else QListView.Flow.LeftToRight)
        self.setWrapping(view != "content")
        if view == "content":
            self.setViewMode(QListView.ViewMode.ListMode)
            self.setFlow(QListView.Flow.TopToBottom)
            self.setWrapping(False)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setDragEnabled(True)               # Static turned it off
        self.viewport().setAcceptDrops(True)    # and this, while the list itself still says it takes drops
        self.setGridSize(self.itemDelegate().cell())

    def resizeEvent(self, event):
        if self.app.settings["view"] == "content":
            self.setGridSize(self.itemDelegate().cell())
        super().resizeEvent(event)
