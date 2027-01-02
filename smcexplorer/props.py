# SPDX-License-Identifier: GPL-3.0-or-later
"""The Properties window: General, Permissions, Checksums and Details."""
import grp
import os
import pwd
import stat

from PyQt6.QtCore import QObject, QSize, Qt, QThreadPool, pyqtSignal
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QGridLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QScrollArea, QStackedLayout,
                             QTabBar, QToolButton, QVBoxLayout, QWidget)

from . import core, facts, icons, ops, root
from .files import background
from .parts import Dialog, breakable, choose_drive_icon, choose_icon, drive_look, label, row, swatches

LEVELS = ("No access", "Can open it", "Can open and change it")
SYSTEMS = {"ext4": "ext4 (Linux)", "ext3": "ext3 (Linux)", "ext2": "ext2 (Linux)", "btrfs": "Btrfs (Linux)", "xfs": "XFS (Linux)", "ntfs": "NTFS (Windows)",
           "ntfs3": "NTFS (Windows)", "fuseblk": "NTFS (Windows)", "vfat": "FAT32 (works everywhere)", "exfat": "exFAT (works everywhere)",
           "iso9660": "CD or DVD", "udf": "DVD or Blu-ray", "cifs": "Windows share", "smb3": "Windows share", "nfs": "NFS share", "nfs4": "NFS share"}
LEFT = Qt.AlignmentFlag.AlignTop
pool = QThreadPool()            # its own, so that adding up a big checksum doesn't hold up pictures and folders
pool.setMaxThreadCount(4)


class Far(QObject):
    """Carries how far a checksum is from its thread to the window."""
    moved = pyqtSignal(str, int)


class Properties(Dialog):
    WIDTH = 500

    def __init__(self, app, chosen, page="", drive=None):
        super().__init__(app)
        self.setWindowTitle("Properties")
        self.app, self.chosen, self.stop, self.drive = app, chosen, False, drive
        self.one = chosen[0] if len(chosen) == 1 else None
        self.finished.connect(lambda: setattr(self, "stop", True))
        out = QVBoxLayout(self)
        out.setContentsMargins(18, 14, 18, 16)
        out.setSpacing(0)
        self.tabs = QTabBar()
        self.tabs.setObjectName("sheets")
        self.tabs.setAccessibleName("Pages")
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        out.addWidget(self.tabs)
        sheet = QFrame()
        sheet.setObjectName("sheet")
        self.pages = QStackedLayout(sheet)
        out.addWidget(sheet, 1)
        self.say_ok, self.cancel, self.use = QPushButton("OK"), QPushButton("Cancel"), QPushButton("Apply")
        self.say_ok.setDefault(True)
        self.say_ok.clicked.connect(lambda: (self.save(), self.accept()))
        self.cancel.clicked.connect(self.reject)
        self.use.clicked.connect(self.save)
        self.use.setEnabled(False)
        out.addSpacing(14)
        out.addLayout(row(None, self.say_ok, self.cancel, self.use, gap=8))
        self.controls, self.wraps = {}, []
        if drive:
            self.about_drive()
        else:
            self.general()
        if chosen and not any(e.trashed or e.broken for e in chosen):
            self.permissions()
        if self.one and not self.one.folder and not self.one.broken and self.regular():
            self.checksums()
        if drive:
            self.drive_details()
        elif self.one and not self.one.broken:
            self.details()
        self.tabs.currentChanged.connect(self.pages.setCurrentIndex)
        for n in range(self.tabs.count()):
            if self.tabs.tabText(n) == page:
                self.tabs.setCurrentIndex(n)
        self.say_ok.setFocus()

    def fit(self):
        for each in self.wraps:                     # wide texts that wrap: Qt gives them too little room inside pages
            each.ensurePolished()
            each.setMinimumHeight(each.heightForWidth(self.WIDTH - 76) if each.text() else 0)
        for n in range(self.pages.count()):         # they remember heights from before a text changed
            page = self.pages.widget(n)
            if page.layout():
                page.layout().invalidate()
            page.updateGeometry()
        self.pages.invalidate()
        super().fit()

    def regular(self):
        try:
            return stat.S_ISREG(os.stat(self.one.path).st_mode)     # reading a pipe or a device would never end
        except OSError:
            return False

    def page(self, name):
        body = QWidget()
        grid = QGridLayout(body)
        grid.setContentsMargins(18, 18, 18, 14)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(1, 1)
        self.tabs.addTab(name)
        self.pages.addWidget(body)
        return grid

    @staticmethod
    def fact(grid, words, value):
        n = grid.rowCount()
        grid.addWidget(label(words, "dim"), n, 0, LEFT)
        out = label(breakable(value), wrap=True)
        out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(out, n, 1, LEFT)
        return out

    def wide(self, grid, what):
        if isinstance(what, QLabel):
            self.wraps.append(what)
        grid.addWidget(what, grid.rowCount(), 0, 1, 2) if isinstance(what, QWidget) else grid.addLayout(what, grid.rowCount(), 0, 1, 2)

    # ---------------------------------------------------------------- General
    def draw(self):
        look = drive_look(self.drive, self.app.settings) if self.drive else icons.look_of(self.chosen[0], self.app.dirs)
        self.image.setIcon(icons.plain(icons.pixmap(*look, size=64, ratio=self.app.devicePixelRatioF())))

    def picture(self, grid, change):
        """The icon at the top, which can be clicked when change is given."""
        self.image = QToolButton()
        self.image.setIconSize(QSize(64, 64))
        grid.addWidget(self.image, 0, 0)
        self.draw()
        if change:
            self.image.setObjectName("change")
            self.image.setText("Change icon")
            self.image.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            self.image.setToolTip("Click to choose a different icon")
            self.image.setCursor(Qt.CursorShape.PointingHandCursor)
            self.image.clicked.connect(lambda: (change(), self.draw()))
        else:
            self.image.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.image.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def about_drive(self):
        d, app = self.drive, self.app
        grid = self.page("General")
        grid.setColumnMinimumWidth(1, 280)
        self.picture(grid, lambda: choose_drive_icon(app, d, self))
        grid.addWidget(label(breakable(d.title(app.settings["letters"])), "title", True), 0, 1)
        self.fact(grid, "Type", d.kind())
        self.fact(grid, "Location", d.mount or "Not open yet. Click the drive to open it.")
        if not d.mount:
            self.fact(grid, "Size", core.size_text(d.size))
        else:
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setRange(0, 1000)
            bar.setValue(0)
            grid.setRowMinimumHeight(grid.rowCount(), 4)
            self.wide(grid, bar)
            used, free, total = (self.fact(grid, words, "…") for words in ("Used", "Free", "Total"))

            def show(space):
                if not space or not space[2]:
                    return [x.setText("The drive isn't responding" if x is used else "") for x in (used, free, total)]
                for box, size in zip((used, free, total), space):
                    box.setText(f"{core.size_text(size)} ({size:,} bytes)")
                bar.setValue(round(1000 * space[0] / space[2]))
                bar.setAccessibleName(f"{round(100 * space[0] / space[2])}% used")
                if space[1] / space[2] < .1:
                    bar.setStyleSheet("QProgressBar::chunk { background: #c22f2f; }")
                used.setText(f"{used.text()}, {round(100 * space[0] / space[2])}%")
                self.fit()
            background(d.space, show)
        grid.setRowStretch(grid.rowCount(), 1)

    def drive_details(self):
        d, grid = self.drive, self.page("Details")
        for words, value in (("File system", SYSTEMS.get(d.system, d.system)), ("Device", d.device), ("Drive ID", d.uuid),
                             ("Partition size", core.size_text(d.size) if d.size else ""), ("Address", ops.share_of(d.mount) if d.network else "")):
            if value:
                self.fact(grid, words, value)
        if grid.count() == 0:
            self.fact(grid, "Type", d.kind())
        grid.setRowStretch(grid.rowCount(), 1)

    def general(self):
        app, chosen, e = self.app, self.chosen, self.one
        grid = self.page("General")
        grid.setColumnMinimumWidth(1, 280)
        drives = {d.mount for d in app.drives}
        self.picture(grid, (lambda: choose_icon(app, chosen, self)) if all(
            x.folder and not x.trashed and x.path not in drives for x in chosen) else None)
        grid.addWidget(label(breakable(e.name) if e else f"{core.count_text(len(chosen))} selected", "title", True), 0, 1)
        if e:
            self.fact(grid, "Type", core.type_text(e))
            self.fact(grid, "Location", os.path.dirname(e.trashed.original if e.trashed else e.path))
            if e.link:
                try:
                    self.fact(grid, "Links to", os.readlink(e.path))
                except OSError:
                    pass
        self.size = self.fact(grid, "Size", "Adding it up…")
        if e:
            try:
                st = os.stat(e.path)
                self.fact(grid, "Modified", core.date_text(st.st_mtime))
                self.fact(grid, "Last opened", core.date_text(st.st_atime))
                can = [w for w, bit in (("open", os.R_OK), ("change", os.W_OK)) if os.access(e.path, bit)]
                self.fact(grid, "You can", " and ".join(can) + " it" if can else "not open or change it")
            except OSError:
                pass
        background(self.add_up, self.show_size)
        painted = [x for x in chosen if x.folder and not x.trashed]
        if painted:
            n = grid.rowCount()
            grid.addWidget(label("Folder color", "dim"), n, 0, LEFT)
            grid.addLayout(swatches(app, painted, after=self.draw), n, 1)
        grid.setRowStretch(grid.rowCount(), 1)

    def add_up(self):
        total = files = folders = hidden = 0
        newest, kinds = (0, ""), {}
        for item in self.chosen:
            if not item.folder or item.link:
                total, files = total + item.size, files + 1
                continue
            for where, dirs, names in os.walk(item.path):
                folders += len(dirs)
                hidden += sum(n.startswith(".") for n in dirs)
                for n in names:
                    if self.stop:
                        return None
                    try:
                        st = os.lstat(os.path.join(where, n))
                    except OSError:
                        continue
                    total += st.st_size
                    files += 1
                    hidden += n.startswith(".")
                    if st.st_mtime > newest[0]:
                        newest = (st.st_mtime, os.path.join(where, n))
                    kind = core.KIND_OF.get(n.rpartition(".")[2].lower() if "." in n[1:] else "", "")
                    kinds[kind] = kinds.get(kind, 0) + 1
        return total, files, folders, hidden, newest, kinds

    def show_size(self, result):
        if not result or self.stop:
            return
        total, files, folders, hidden, newest, kinds = result
        e = self.one
        self.size.setText(core.size_text(total) + (f" ({total:,} bytes)" if total >= 1000 else "") + (
            "" if e and not e.folder else f"\n{core.count_text(files, 'file')}, {core.count_text(folders, 'folder')}"))
        if e and e.folder and not e.link:
            facts_ = [("Files", f"{files:,}"), ("Folders", f"{folders:,}"), ("Hidden", core.count_text(hidden))]
            top = sorted(((n, k) for k, n in kinds.items() if k), reverse=True)[:5]
            if top:
                facts_.append(("Most common", "\n".join(f"{core.KINDS[k][0]}: {n:,}" for n, k in top)))
            if newest[1]:
                facts_.append(("Newest file", f"{os.path.relpath(newest[1], e.path)}\n{core.date_text(newest[0])}"))
            self.show_details(facts_)
        self.fit()

    # ---------------------------------------------------------------- Permissions
    def permissions(self):
        self.locked = ""
        modes, owners, groups, folders, mine = [], set(), set(), [], True
        for e in self.chosen:
            try:
                st = os.stat(e.path)
            except OSError:
                return
            modes.append(st.st_mode)
            owners.add(st.st_uid)
            groups.add(st.st_gid)
            folders.append(stat.S_ISDIR(st.st_mode))
            mine = mine and (st.st_uid == os.geteuid() or os.geteuid() == 0)
        grid = self.page("Permissions")

        def name(call, keys):
            if len(keys) > 1:
                return "Different ones"
            key = next(iter(keys))
            try:
                return call(key)[0]
            except KeyError:
                return f"number {key}"
        who = {"owner": f"Owner ({name(pwd.getpwuid, owners)})", "group": f"Group ({name(grp.getgrgid, groups)})", "others": "Everyone else"}
        self.was = {}
        for key, shift in facts.WHO:
            found = {facts.level(m, shift, f) for m, f in zip(modes, folders)}
            now = found.pop() if len(found) == 1 else None
            box = QComboBox()
            box.setAccessibleName(who[key])
            for n, words in enumerate(LEVELS):
                if key != "owner" or n or now == 0:             # nobody should lock themselves out by a slip
                    box.addItem(words, n)
            if now is None:
                box.addItem("Different ones" if len(self.chosen) > 1 else "Something else", None)
            box.setCurrentIndex(box.findData(now))
            box.currentIndexChanged.connect(self.touched)
            tag, n = label(breakable(who[key]), wrap=True), grid.rowCount()
            tag.setMinimumWidth(150)
            tag.setBuddy(box)
            grid.addWidget(tag, n, 0)
            grid.addWidget(box, n, 1)
            self.controls[key], self.was[key] = box, now
        if not any(folders):
            ran = {bool(m & 0o111) for m in modes}
            box = QCheckBox("Allow executing file as a program" if self.one else "Allow executing files as programs")
            box.setTristate(len(ran) > 1)
            box.setCheckState(Qt.CheckState.PartiallyChecked if len(ran) > 1 else Qt.CheckState.Checked if ran == {True} else Qt.CheckState.Unchecked)
            box.stateChanged.connect(self.touched)
            grid.setRowMinimumHeight(grid.rowCount(), 4)
            self.wide(grid, box)
            self.wide(grid, label("Needed for AppImages and scripts. Only allow it for files you trust.", "dim", True))
            self.controls["runs"], self.was["runs"] = box, box.checkState()
        if all(folders) and all(self.may_go_inside(e) for e in self.chosen):
            box = QCheckBox("Also change everything inside " + ("this folder" if self.one else "these folders"))
            box.toggled.connect(self.touched)
            grid.setRowMinimumHeight(grid.rowCount(), 4)
            self.wide(grid, box)
            self.controls["inside"] = box
        self.mode = self.fact(grid, "In numbers", "") if self.one else None
        self.show_mode()
        if not mine:
            for box in self.controls.values():
                box.setEnabled(False)
            self.wide(grid, label("Only the owner can change these." + (" To do it as root, the administrator, right-click the folder it's in, choose "
                                  "Open as root, and open Properties there." if root.available() else ""), "dim", True))
        grid.setRowStretch(grid.rowCount(), 1)

    @staticmethod
    def may_go_inside(e):
        """Not for the home folder, drives and the system's own folders: programs stop working when everything in them changes."""
        try:
            ops.protect(e.path)
        except OSError:
            return False
        return not e.link and not e.path.startswith(("/usr/", "/etc/", "/var/", "/boot/", "/opt/"))

    def show_mode(self):
        if self.mode:
            mode = os.stat(self.one.path).st_mode
            self.mode.setText(f"{stat.S_IMODE(mode):03o} ({stat.filemode(mode)})")

    def wanted(self):
        """(levels to set, whether files may run or None, everything inside too)"""
        inside = "inside" in self.controls and self.controls["inside"].isChecked()
        levels = {k: self.controls[k].currentData() for k, _ in facts.WHO if k in self.controls and
                  self.controls[k].currentData() is not None and (inside or self.controls[k].currentData() != self.was[k])}
        runs = None
        if "runs" in self.controls and self.controls["runs"].checkState() not in (self.was["runs"], Qt.CheckState.PartiallyChecked):
            runs = self.controls["runs"].isChecked()
        return levels, runs, inside

    def touched(self, *_):
        levels, runs, _ = self.wanted()
        self.use.setEnabled(bool(levels) or runs is not None)

    def save(self):
        levels, runs, inside = self.wanted()
        if not levels and runs is None:
            return
        paths = [e.path for e in self.chosen]
        self.use.setEnabled(False)

        def after(_):
            if self.stop:
                return
            self.was.update({k: self.controls[k].currentData() for k, _ in facts.WHO})
            if "runs" in self.controls:
                self.was["runs"] = self.controls["runs"].checkState()
            if "inside" in self.controls:
                self.controls["inside"].setChecked(False)
            try:
                if self.one:                        # what it really is now, in case it couldn't be changed
                    mode, folder = os.stat(self.one.path).st_mode, self.one.folder
                    for key, shift in facts.WHO:
                        box, now = self.controls[key], facts.level(mode, shift, folder)
                        self.was[key] = now
                        box.setCurrentIndex(box.findData(now))
                    if "runs" in self.controls:
                        self.was["runs"] = Qt.CheckState.Checked if mode & 0o111 else Qt.CheckState.Unchecked
                        self.controls["runs"].setCheckState(self.was["runs"])
                self.show_mode()
            except OSError:
                pass
            self.touched()
        self.app.run_job("Changing permissions", lambda job: facts.set_modes(job, paths, levels, runs, inside),
                         lambda job: f"Changed the permissions of {self.app.named(paths)}" if job.undo else "", after=after)

    # ---------------------------------------------------------------- Checksums
    def checksums(self):
        grid = self.page("Checksums")
        self.wide(grid, label("A checksum is a fingerprint of the file. If it matches the one on the download page, the file arrived complete "
                              "and unchanged.", "dim", True))
        self.paste = QLineEdit()
        self.paste.setPlaceholderText("Paste the checksum from the website here")
        self.paste.setAccessibleName("Checksum to compare with")
        self.paste.setClearButtonEnabled(True)
        self.paste.textChanged.connect(self.compare)
        self.wide(grid, self.paste)
        self.verdict = label("", "verdict", True)
        self.wide(grid, self.verdict)
        self.sums, self.found, self.far = {}, {}, Far(self)
        self.far.moved.connect(self.moved)
        for kind, _ in facts.SUMS:
            n = grid.rowCount()
            value, button = label("Not calculated", "dim"), QPushButton("Calculate")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value.setMinimumWidth(250)
            button.setAutoDefault(False)
            button.setAccessibleName(f"Calculate {kind}")
            button.setMinimumWidth(92)
            button.clicked.connect(lambda _, k=kind: self.pressed(k))
            grid.addWidget(label(kind), n, 0)
            grid.addLayout(row(value, button, gap=10), n, 1)
            self.sums[kind] = (value, button)
        grid.setRowStretch(grid.rowCount(), 1)

    def pressed(self, kind):
        if self.found.get(kind):
            QApplication.clipboard().setText(self.found[kind])
            self.sums[kind][1].setText("Copied")
        else:
            self.add_sum(kind)

    def moved(self, kind, percent):
        if not self.found.get(kind):
            self.sums[kind][0].setText(f"{percent}% done")

    def add_sum(self, kind):
        value, button = self.sums[kind]
        if not button.isEnabled() or self.found.get(kind):
            return
        button.setEnabled(False)
        value.setText("Working…")
        path, last = self.one.path, [-1]

        def going(share):
            if not self.stop and int(share * 100) != last[0]:
                last[0] = int(share * 100)
                self.far.moved.emit(kind, last[0])
            return not self.stop

        def done(text):
            if self.stop or not text:
                return
            self.found[kind] = text
            value.setObjectName("")
            value.style().polish(value)
            value.setText("\n".join(text[i:i + 32] for i in range(0, len(text), 32)))
            button.setEnabled(True)
            button.setText("Copy")
            button.setAccessibleName(f"Copy {kind}")
            self.compare()
            self.fit()

        def failed(error):
            if not self.stop:
                value.setText("It couldn't be read")
                value.setToolTip(ops.explain(error, path))
                button.setEnabled(True)
                self.compare()
        background(lambda: facts.checksum(path, kind, going), done, failed, pool)

    def compare(self, *_):
        text, given = self.paste.text(), facts.read_sum(self.paste.text())
        colors, color = self.app.colors, "dim"
        if not text.strip():
            words = ""
        elif not given:
            words = "That isn't a complete MD5, SHA-1, SHA-256 or SHA-512 checksum."
        elif not self.found.get(given[0]):
            words = f"Working out the {given[0]} checksum…"
            self.add_sum(given[0])
            if self.sums[given[0]][1].isEnabled():
                words = "The file couldn't be read."
        elif self.found[given[0]] == given[1]:
            words, color = f"✓ It matches. This is exactly the file that {given[0]} checksum belongs to.", "grn"
        else:
            words, color = "✗ It doesn't match. The file is damaged, or a different version. Download it again before you use it.", "red"
        self.verdict.setText(words)
        self.verdict.setStyleSheet(f"color: {colors[color]}; font-weight: {600 if color != 'dim' else 400};")
        self.fit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and hasattr(self, "paste") and self.paste.hasFocus():
            return                                  # Enter after pasting shouldn't close the window
        super().keyPressEvent(event)

    # ---------------------------------------------------------------- Details
    def details(self):
        body = QWidget()
        body.setObjectName("sheetBody")
        self.facts = QGridLayout(body)
        self.facts.setContentsMargins(18, 18, 18, 14)
        self.facts.setHorizontalSpacing(18)
        self.facts.setVerticalSpacing(9)
        self.facts.setColumnStretch(1, 1)
        area = QScrollArea()
        area.setObjectName("sheetArea")
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setMinimumHeight(260)
        area.setWidget(body)
        self.tabs.addTab("Details")
        self.pages.addWidget(area)
        self.waiting = label("Looking…", "dim")
        self.facts.addWidget(self.waiting, 0, 0, 1, 2)
        e = self.one
        if not e.folder:
            if not self.regular():
                return self.show_details([("Kind", "A device or a connection between programs, not an ordinary file")])
            background(lambda: facts.details(e, root.active), self.show_details,
                       lambda error: self.show_details([("Kind", ops.explain(error, e.path))]))
        elif e.link:
            self.show_details([("Kind", "A link to a folder")])

    def show_details(self, found):
        if self.stop:
            return
        self.waiting.hide()
        for words, value in found:
            self.fact(self.facts, words, "".join(c if c >= " " or c == "\n" else " " for c in value))
        self.facts.setRowStretch(self.facts.rowCount(), 1)
