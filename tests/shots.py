"""Drives the real window on throwaway files and saves pictures of it. Usage: shots.py <folder>"""
import os
import sys
import tempfile
import time
from pathlib import Path

home = Path("/home/you")                # tidy paths in the guide's pictures; needs a throwaway machine
if os.path.exists(home) or os.getuid():
    home = Path(tempfile.mkdtemp(), "home", "you")
home.mkdir(parents=True)
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local/share"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QPainter, QLinearGradient  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from smcexplorer import core, gui, ops, updates  # noqa: E402

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
for n in ("Desktop", "Documents", "Downloads", "Music", "Pictures", "Videos", "My Projects", "3D Prints"):
    (home / n).mkdir()
(home / "Shopping list.txt").write_text("Milk\nEggs\nCoffee filters\nAA batteries\n")
d = home / "Documents"
for n, k in (("Budget 2027.xlsx", 48), ("Cover letter.docx", 36), ("Garage sale sign.pdf", 212), ("Receipts.zip", 9200),
             ("Practice recording.mp3", 7400), ("backup.py", 4), ("Snow day.mp4", 82000), ("Phone stand.stl", 900),
             ("photo 2.txt", 1), ("photo 10.txt", 1), ("A really long file name that keeps going and going for the test.pdf", 5)):
    with open(d / n, "wb") as f:
        f.truncate(k * 1000)
for n in ("Taxes", "House", "Manuals"):
    (d / n).mkdir()
(d / "Taxes" / "2025 return.pdf").write_text("x")
(home / "My Projects" / "SMC Explorer").mkdir()
(home / "My Projects" / "TuxPad").mkdir()
for i, item in enumerate(sorted(home.rglob("*"), reverse=True)):
    os.utime(item, (time.time() - 86400 * 1.37 * i - 3000,) * 2)
gapp = gui.App(sys.argv[:1])
gapp.setStyle("Fusion")
for i, (a, b) in enumerate((("#ffb36b", "#4a6fa5"), ("#9bd1ff", "#2f6b3f"), ("#f7d6e0", "#7b4b94"), ("#ffe08a", "#c0562b"))):
    img = QImage(1200, 800 if i % 2 else 1500, QImage.Format.Format_RGB32)
    p = QPainter(img)
    g = QLinearGradient(0, 0, 0, img.height())
    g.setColorAt(0, QColor(a))
    g.setColorAt(1, QColor(b))
    p.fillRect(img.rect(), g)
    p.setBrush(QColor("#fff5cc"))
    p.drawEllipse(700, 150, 220, 220)
    p.end()
    img.save(str(home / "Pictures" / f"Lake {i + 1}.jpg"))
core.drives = lambda blocks=None: [core.Drive("Linux System", "/", letter="C"),
                                   core.Drive("Windows", "", "/dev/none", "D", size=500_000_000_000, windows=True),
                                   core.Drive("PHOTOS", str(home / "3D Prints"), "/dev/none2", "E", True)]
updates.look = lambda: None
from smcexplorer import network  # noqa: E402
network.find_computers = lambda: [("DESKTOP-PC", "smb://desktop-pc/"), ("Attic NAS", "smb://attic-nas.local/"), ("octopi", "sftp://octopi.local/")]


def wait(ms=300):
    QTest.qWait(ms)


w = gui.open_window()
w.resize(1180, 740)
wait(900)
n = [0]


def shot(name, widget=None):
    wait(120)
    (widget or w).grab().save(str(out / f"{name}.png"))
    print("saved", name)


def key(k, mod=Qt.KeyboardModifier.NoModifier, who=None):
    QTest.keyClick(who or gapp.focusWidget() or w, k, mod)
    wait(250)


C, S = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
P = lambda *names: [str(home.joinpath(*names))]
fails = []
sys.excepthook = lambda k, e, t: (gui.oops(k, e, t), fails.append(repr(e)))


def check(what, ok, seen=""):
    print(("ok   " if ok else "FAIL ") + what + ("" if ok or seen == "" else f": {seen}"))
    if not ok:
        fails.append(what)


w.pane().select(P("My Projects"))
w.paint_folders(w.pane().selected(), "red")
shot("home")
check("color kept on the folder", core.read_tag(P("My Projects")[0], core.COLOR, w.settings) == "red")

# rename by keyboard
w.pane().select(P("Shopping list.txt"))
shot("preview-text")
key(Qt.Key.Key_F2)
box = gapp.focusWidget()
check("rename box selects the name only", getattr(box, "selectedText", lambda: "")() == "Shopping list")
QTest.keyClicks(box, "Groceries")
shot("rename")
key(Qt.Key.Key_Return, who=box)
wait(500)
check("renamed", (home / "Groceries.txt").exists() and not (home / "Shopping list.txt").exists())
check("renamed file still selected", [e.name for e in w.pane().selected()] == ["Groceries.txt"])
key(Qt.Key.Key_Z, C)
wait(500)
check("undo rename", (home / "Shopping list.txt").exists())

# new folder, typed name
key(Qt.Key.Key_N, C | S)
wait(500)
box = gapp.focusWidget()
QTest.keyClicks(box, "Garden")
key(Qt.Key.Key_Return, who=box)
wait(500)
check("new folder named", (home / "Garden").is_dir())

# copy, paste, cut, paste, delete, undo with keys
w.pane().focus()
w.pane().select(P("Shopping list.txt"))
key(Qt.Key.Key_C, C)
w.go(str(home / "Garden"))
wait(500)
key(Qt.Key.Key_V, C)
wait(700)
check("pasted into an empty folder", (home / "Garden/Shopping list.txt").exists() and (home / "Shopping list.txt").exists())
check("pasted file selected", [e.name for e in w.pane().selected()] == ["Shopping list.txt"])
key(Qt.Key.Key_X, C)
check("cut item fades", bool(w.cut))
w.go(str(home / "3D Prints"))
wait(400)
key(Qt.Key.Key_V, C)
wait(700)
check("moved", (home / "3D Prints/Shopping list.txt").exists() and not (home / "Garden/Shopping list.txt").exists())
w.pane().focus()
w.pane().select(P("3D Prints", "Shopping list.txt"))
key(Qt.Key.Key_Delete)
wait(700)
check("trashed", not (home / "3D Prints/Shopping list.txt").exists() and len(ops.list_trash()) == 1)
w.go(core.TRASH)
wait(500)
w.pane().select([w.pane().model.rows[0].path])
shot("trash")
w.restore()
wait(700)
check("restored", (home / "3D Prints/Shopping list.txt").exists() and not ops.list_trash())
for _ in range(3):                  # the restore, the delete, then the move
    w.undo()
    wait(600)
check("undo three steps", (home / "Garden/Shopping list.txt").exists() and not ops.list_trash())

# back and forward
w.go(str(home / "Documents"))
wait(500)
names = [e.name for e in w.pane().model.rows]
check("folders first, numbers in order", names[:3] == ["House", "Manuals", "Taxes"] and
      names.index("photo 2.txt") < names.index("photo 10.txt"))
key(Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
wait(400)
check("back", w.pane().path != str(home / "Documents"))
key(Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)
wait(400)
check("forward", w.pane().path == str(home / "Documents"))
w.pane().select(P("Documents", "Budget 2027.xlsx") + P("Documents", "Cover letter.docx"))
shot("documents")
for v in gui.VIEWS:
    w.set_view(v)
    wait(300)
    shot("view-" + v)

# double click opens a folder, in icon view
w.set_view("l")
wait(300)
v = w.pane().view()
at = v.visualRect(w.pane().model.index(w.pane().model.where[P("Documents", "Taxes")[0]], 0)).center()
QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, pos=at)
QTest.mouseDClick(v.viewport(), Qt.MouseButton.LeftButton, pos=at)
wait(500)
check("double click opens", w.pane().path == str(home / "Documents/Taxes"))
w.go(str(home / "Pictures"))
wait(1500)
w.pane().select(P("Pictures", "Lake 2.jpg"))
wait(400)
shot("pictures")

# changes made by other programs appear by themselves
(home / "Pictures" / "from-outside.txt").write_text("hi")
wait(1200)
check("notices outside changes", str(home / "Pictures/from-outside.txt") in w.pane().model.where)

# search
w.go(core.HOME)
wait(300)
w.set_view("details")
w.find.setText("lake")
wait(1200)
check("search finds files in subfolders", len(w.pane().model.rows) == 4)
shot("search")
w.find.setText("")
wait(900)

# typed address
w.typed("~/Music")
wait(300)
check("typed address", w.pane().path == str(home / "Music"))
shot("empty")
w.typed("/nope")
shot("bad-address")
w.toast.hide()
w.address.edit()
shot("address")
w.go(core.PC)
wait(400)
w.new_tab(str(home / "Pictures"))
wait(300)
w.tabs.setCurrentIndex(0)
wait(300)
w.flip("letters")
wait(200)
shot("this-pc")
w.flip("letters")
w.go(core.NET); wait(200)
shot("network")
w.go(core.HOME)
wait(400)
w.pane().select(P("My Projects"))
w.set_theme("dark")
wait(300)
shot("dark")
w.set_view("l"); wait(200); shot("dark-icons"); w.set_view("details")
w.set_theme("light")
w.set_view("l"); wait(300); shot("light-icons"); w.set_view("details")

# menus and dialogs
from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtWidgets import QMenu  # noqa: E402


def during(act, name):
    """Take a picture of a menu or dialog that act() opens, then close it."""
    def snap():
        top = gapp.activePopupWidget() or gapp.activeModalWidget()
        if top:
            top.grab().save(str(out / f"{name}.png"))
            print("saved", name)
            top.close()
        else:
            check(f"{name} opened", False)
    QTimer.singleShot(500, snap)
    act()
    wait(700)


during(lambda: w.item_menu(w.mapToGlobal(QPoint(300, 300)), True), "menu-folder")
w.pane().select(P("Shopping list.txt"))
during(lambda: w.item_menu(w.mapToGlobal(QPoint(300, 300)), False), "menu-empty")
w.pane().select(P("My Projects"))
during(w.properties, "properties")
during(lambda: w.about(True), "about")
during(w.color_menu, "colors")

# Locked ZIP
def lock():
    box = gapp.activeModalWidget()
    QTest.keyClicks(box.one, "secret 1")
    QTest.keyClicks(box.two, "secret")
    wait(50)
    check("Make ZIP waits for both", not box.ok.isEnabled())
    QTest.keyClicks(box.two, " 1")
    box.grab().save(str(out / "lock.png"))
    box.ok.click()


w.pane().select(P("Shopping list.txt"))
QTimer.singleShot(300, lock)
w.compress(True)
wait(1500)
import zipfile  # noqa: E402
made = home / "Shopping list.zip"
check("a locked ZIP is made", made.exists() and zipfile.ZipFile(made).infolist()[0].flag_bits & 1)
key(Qt.Key.Key_Escape)
made.unlink(missing_ok=True)
wait(600)

# Background picture
from smcexplorer import parts  # noqa: E402
art = QImage(1600, 1000, QImage.Format.Format_RGB32)
p = QPainter(art)
g = QLinearGradient(0, 0, 1600, 1000)
for at, color in ((0, "#0a3d91"), (.5, "#e2558f"), (1, "#ffb347")):
    g.setColorAt(at, QColor(color))
p.fillRect(art.rect(), g)
p.end()
photo = home / "sunset.png"
art.save(str(photo))
spot = lambda: w.stack.grab().toImage().pixelColor(w.stack.width() - 40, w.stack.height() - 40).name()
plain = spot()
w.use_background(str(photo))
wait(300)
faint = spot()
check("the picture shows behind the files", faint != plain, (plain, faint))
w.grab().save(str(out / "background.png"))
kept = lambda: [p.name for p in (home / ".local/share/smc-explorer").glob("background-*")]


def options(act, name):
    def go():
        box = gapp.activeModalWidget()
        act(box)
        wait(150)
        box.grab().save(str(out / f"{name}.png"))
        state["now"] = spot()
        (box.reject if name.endswith("cancel") else box.finish)()
    state = {}
    QTimer.singleShot(300, go)
    parts.Options(w).exec()
    wait(200)
    return state["now"]


strong = options(lambda b: b.strength.setValue(90), "options-cancel")
check("opacity shows at once, and Cancel takes it back", strong not in (faint, plain) and spot() == faint, (strong, spot()))
options(lambda b: b.show_picture(""), "options-remove-cancel")
check("Cancel brings a removed picture back", spot() == faint and len(kept()) == 1, (spot(), kept()))
options(lambda b: b.strength.setValue(60), "options-picture")
check("OK keeps it", core.Settings()["picture_strength"] == 60 and core.picture_path(core.Settings()))
w.set_view("l"); wait(300)
w.grab().save(str(out / "background-icons.png"))
w.go(core.PC); wait(500)
w.grab().save(str(out / "background-pc.png"))
w.go(str(home)); wait(300)
w.set_view("details")
options(lambda b: b.show_picture(""), "options-removed")
check("and it can be removed", spot() == plain and not kept(), (spot(), kept()))
photo.unlink()
wait(600)

# Open with
LIST = str(home / "Shopping list.txt")
apps = home / ".local/share/applications"
apps.mkdir(parents=True, exist_ok=True)
tool, said = home / "write down", home / ".said"
tool.write_text(f"#!/bin/sh\nprintf '%s|' \"$0\" \"$@\" >> '{said}'\n")
tool.chmod(0o755)
(apps / "plain.desktop").write_text(f'[Desktop Entry]\nType=Application\nName=Plain Viewer\nIcon=krita\nExec="{tool}" plain\n')
(apps / "noter.desktop").write_text(f'[Desktop Entry]\nType=Application\nName=Noter\nExec="{tool}" noter %F\nMimeType=text/plain;\n')
w.apps = core.apps()
w.pane().select(P("Shopping list.txt"))


def typed(text, act=None, name=""):
    """Open the search window, type, check what is on top, and press Enter."""
    seen = []

    def snap():
        box = gapp.activeModalWidget()
        if text:
            QTest.keyClicks(box.box, text)
        QTest.qWait(100)
        seen.extend(box.list.item(i).text() for i in range(box.list.count()))
        if name:
            box.grab().save(str(out / f"{name}.png"))
        if act:
            act(box)
        QTest.keyClick(box.box, Qt.Key.Key_Return) if box.picked else box.close()
    QTimer.singleShot(400, snap)
    w.pick_app([LIST])
    wait(700)
    return seen


seen = typed("", name="open-with")
check("suggested first", seen[0] == "Suggested" and "Noter" in seen[:seen.index("All programs")], seen[:4])
seen = typed("plain", name="open-with-typed")
check("typing finds a program that doesn't announce itself", seen == ["Plain Viewer"], seen)
check("and opens the file in it", said.exists() and f"plain|{LIST}|" in said.read_text(), said.exists() and said.read_text())
check("it is remembered for that kind of file", [a.name for a in w.likely_apps(LIST)[1]][0] == "Plain Viewer")
seen = typed("no such program")
check("nothing found", seen == [], seen)
seen = typed(f"'{tool}' -x", name="open-with-command")
check("a command can be typed", seen == [f"Run “'{tool}' -x”"] and "-x|" in said.read_text(), seen)
during(lambda: w.item_menu(w.mapToGlobal(QPoint(300, 300)), True), "menu-file")
menu = QMenu(w)
w.open_with(menu, w.pane().selected())
check("the menu has them, with icons", [a.text() for a in menu.actions()][:2] == ["write down", "Plain Viewer"] and
      all(not a.icon().isNull() for a in menu.actions() if a.text()), [a.text() for a in menu.actions()])
menu.popup(w.mapToGlobal(QPoint(300, 300))); wait(300); menu.grab().save(str(out / "menu-open-with.png")); menu.close()
tool.unlink(); said.unlink()
w.pane().select(P("My Projects"))
during(w.b_view.showMenu, "menu-view")
during(w.b_more.showMenu, "menu-more")

# dragging, by handing the list real drop events
from PyQt6.QtCore import QPointF  # noqa: E402
from PyQt6.QtGui import QDropEvent  # noqa: E402
from smcexplorer.files import mime_of  # noqa: E402

(home / "drag me.txt").write_text("d")
(home / "drag me 2.txt").write_text("d2")
w.go(core.HOME)
w.pane().load(True)
wait(500)


def drop(target, at, names, keys=Qt.KeyboardModifier.NoModifier):
    data = mime_of([str(home / n) for n in names])
    A = Qt.DropAction
    target.dropEvent(QDropEvent(QPointF(at), A.CopyAction | A.MoveAction, data, Qt.MouseButton.LeftButton, keys))
    wait(700)


v = w.pane().view()
row_of = lambda n: v.visualRect(w.pane().model.index(w.pane().model.where[str(home / n)], 0)).center()
drop(v, row_of("Garden"), ["drag me.txt"])
check("drag onto a folder moves", (home / "Garden/drag me.txt").exists() and not (home / "drag me.txt").exists())
drop(v, row_of("Garden"), ["drag me 2.txt"], C)
check("Ctrl-drag copies", (home / "Garden/drag me 2.txt").exists() and (home / "drag me 2.txt").exists())
before = sorted(os.listdir(home))
drop(v, QPoint(200, v.viewport().height() - 5), ["drag me 2.txt"])
check("dropping where it already is does nothing", sorted(os.listdir(home)) == before)
side = [w.side.item(i) for i in range(w.side.count()) if w.side.item(i).data(gui.core and __import__(
    "smcexplorer.parts", fromlist=["PATH"]).PATH) == core.TRASH][0]
drop(w.side, w.side.visualItemRect(side).center(), ["drag me 2.txt"])
check("drag to the Trash", not (home / "drag me 2.txt").exists() and any(i.name == "drag me 2.txt" for i in ops.list_trash()))
drop(v, row_of("Garden"), ["Garden"])
check("a folder dropped on itself does nothing", (home / "Garden").is_dir())

# custom icons, through the real dialogs
from PyQt6.QtWidgets import QFileDialog, QPushButton, QToolButton  # noqa: E402
from smcexplorer import icons  # noqa: E402

w.pane().select(P("Garden"))
steps = []


def in_dialogs():
    top = gapp.activeModalWidget()
    if not isinstance(top, gui.Properties):
        return steps.append("no properties")
    QTimer.singleShot(400, in_chooser)
    QTest.mouseClick(top.image, Qt.MouseButton.LeftButton)          # blocks until the chooser closes
    wait(100)
    top.grab().save(str(out / "properties-icon.png"))
    top.close()


def in_chooser():
    top = gapp.activeModalWidget()
    top.grab().save(str(out / "chooser.png"))
    steps.append(top.windowTitle())
    choice[0](top)


def by_name(kind, words):
    return lambda top: [b for b in top.findChildren(kind) if words in (b.text(), b.accessibleName())][0].click()


tag = lambda: core.read_tag(P("Garden")[0], core.ICON, w.settings)
garden = lambda: icons.look_of(w.pane().model.rows[w.pane().model.where[P("Garden")[0]]], w.dirs)
choice = [by_name(QToolButton, "Star")]
QTimer.singleShot(400, in_dialogs)
w.properties()
check("clicking the icon in Properties opens the chooser", steps == ["Choose an icon"])
check("symbol chosen", tag() == "symbol:star" and garden()[2] == "star")
mine = str(home / "Pictures" / "Lake 2.jpg")
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (mine, ""))
choice[0] = by_name(QPushButton, "Use my own picture…")
QTimer.singleShot(400, in_dialogs)
w.properties()
check("own picture chosen", garden()[0] == "picture" and (core.icons_dir() / tag()).is_file())
os.rename(mine, mine + ".moved")
icons.usable.cache_clear()
icons.pixmap.cache_clear()
check("still works after the original is moved", garden()[0] == "picture")
os.rename(mine + ".moved", mine)
w.pane().select(P("Garden"))
w.set_view("l")
shot("custom-icon")
w.set_view("details")
w.renamed(w.pane().selected()[0], "Yard")
wait(600)
check("icon kept after a rename", core.read_tag(P("Yard")[0], core.ICON, w.settings).endswith(".png"))
w.undo()
wait(600)
for bad in (str(home / "Shopping list.txt"), str(home / "nope.png")):
    try:
        icons.keep_picture(bad)
        check("refuses what isn't a picture", False)
    except ValueError:
        pass
svg = home / "Pictures" / "logo.svg"
svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 10"><rect width="20" height="10" fill="red"/></svg>')
name = icons.keep_picture(str(svg))
check("SVG picture works", QImage(str(core.icons_dir() / name)).width() == 256)
w.pane().select(P("Garden"))
w.paint_folders(w.pane().selected(), "green")
check("choosing a color brings the folder back", garden()[:2] == ("folder", "green"))
w.set_folder_icon(w.pane().selected(), "missing.png")
check("a missing picture falls back to the folder", garden()[0] == "folder")
w.set_folder_icon(w.pane().selected(), "")
check("back to normal", tag() == "" and garden()[2] == "")

# compress and extract, through the window
import subprocess  # noqa: E402
from PyQt6.QtWidgets import QInputDialog  # noqa: E402

w.go(str(home / "Documents"))
wait(500)
w.pane().select(P("Documents", "Taxes") + P("Documents", "Budget 2027.xlsx"))
w.compress()
wait(900)
box = gapp.focusWidget()
check("new ZIP is ready to name", getattr(box, "selectedText", lambda: "")() == "Documents")
QTest.keyClicks(box, "For the accountant")
key(Qt.Key.Key_Return, who=box)
wait(600)
check("ZIP made and named", (home / "Documents/For the accountant.zip").exists())
w.pane().select(P("Documents", "For the accountant.zip"))
check("Extract button shows for an archive", w.b_extract.isVisible() and not w.b_color.isVisible())
w.toast.hide()
shot("extract")
QTest.mouseClick(w.b_extract, Qt.MouseButton.LeftButton)
wait(900)
check("extracted and selected", [e.name for e in w.pane().selected()] == ["For the accountant"] and
      (home / "Documents/For the accountant/Taxes/2025 return.pdf").read_text() == "x")
w.undo()
wait(600)
check("undo extract", not (home / "Documents/For the accountant").exists())
subprocess.run(["7z", "a", "-pletmein", str(home / "Documents/locked.7z"), str(home / "Shopping list.txt")],
               stdout=subprocess.DEVNULL, check=True)
answers, asked = [("wrong", True), ("letmein", True)], []
QInputDialog.getText = staticmethod(lambda *a, **k: (asked.append(a[2]), answers.pop(0))[1])
w.pane().load(True)
wait(500)
w.pane().select(P("Documents", "locked.7z"))
w.extract_here()
wait(1800)
check("asks again after a wrong password", len(asked) == 2 and "didn't work" in asked[1])
check("extracted with a password", (home / "Documents/Shopping list.txt").exists())
(home / "Documents/broken.zip").write_bytes(b"PK junk")
w.pane().load(True)
wait(500)
w.pane().select(P("Documents", "broken.zip"))
during(w.extract_here, "damaged")
during(lambda: w.item_menu(w.mapToGlobal(QPoint(300, 200)), True), "menu-archive")
w.go(core.HOME)
wait(500)

# options, invert selection, new tabs, where it opens
from smcexplorer import parts  # noqa: E402

w.go(core.HOME)
wait(500)
total = len(w.pane().model.rows)
w.pane().select(P("Garden") + P("Music"))
key(Qt.Key.Key_A, C | S)
check("invert selection", len(w.pane().selected()) == total - 2 and "Garden" not in [e.name for e in w.pane().selected()])
w.invert()
check("invert twice", {e.name for e in w.pane().selected()} == {"Garden", "Music"})
w.set_view("l")
w.invert()
check("invert in icon view", len(w.pane().selected()) == total - 2)
w.set_view("details")
w.pane().view().clearSelection()
during(w.properties, "properties-here")

(home / "taken.txt").write_text("1")
w.pane().load(True)
wait(500)
said = []
real, w.trouble = w.trouble, said.append
w.pane().select(P("taken.txt"))
w.renamed(w.pane().selected()[0], "Shopping list.txt")
wait(300)
w.trouble = real
check("renaming to a taken name explains itself", len(said) == 1 and "already exists" in said[0])
(home / "taken.txt").unlink()


def options(change):
    def act():
        box = gapp.activeModalWidget()
        change(box)
        box.grab().save(str(out / "options.png"))
        box.finish()
    QTimer.singleShot(400, act)
    parts.Options(w).exec()
    wait(400)


options(lambda b: (b.tabs.setChecked(True), b.start.setCurrentIndex(b.start.findData("folder")),
                   b.folder.setText(str(home / "Documents")), b.hidden_.setChecked(True)))
s = core.Settings()
check("options saved", s["new_tabs"] and s["hidden"] and s["start"] == "folder" and s["start_folder"] == str(home / "Documents"))
tabs, here = w.tabs.count(), w.pane()
v = w.pane().view()
w.pane().view().scrollToTop()
wait(300)
at = v.visualRect(w.pane().model.index(w.pane().model.where[P("Garden")[0]], 0)).center()
QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, pos=at)
QTest.mouseDClick(v.viewport(), Qt.MouseButton.LeftButton, pos=at)
wait(500)
left = [x for x in gapp.allWidgets() if isinstance(x, parts.Dialog)]
check(f"closed dialogs are gone {left}", not left)
check("double click opens a new tab", w.tabs.count() == tabs + 1 and w.pane().path == P("Garden")[0] and here.path == core.HOME)
w.close_tab(w.tabs.currentIndex())
other = gui.open_window()
wait(500)
check("new window opens to the chosen folder", other.pane().path == str(home / "Documents"))
other.close()
for start, last, want in (("pc", "", core.PC), ("net", "", core.NET), ("last", str(home / "Music"), str(home / "Music")),
                          ("last", "/gone", core.HOME), ("home", "", core.HOME)):
    w.settings.update(start=start, last=last)
    check(f"opens to {start} {last}", w.start_place() == want)
options(lambda b: (b.tabs.setChecked(False), b.start.setCurrentIndex(0), b.hidden_.setChecked(False)))
check("options turned back", not w.settings["new_tabs"] and not w.settings["hidden"])
during(lambda: parts.Connect(w).exec(), "connect")
w.go(core.NET)
wait(900)
w.preview.show_items([])
shot("network")
w.go(core.HOME)
wait(400)

# name clash dialog
(home / "Garden" / "clash.txt").write_text("a")
(home / "Music" / "clash.txt").write_text("other")
during(lambda: (w.transfer(P("Garden", "clash.txt"), str(home / "Music"), False), wait(1500)), "clash")
wait(500)
check("stopping a clash changes nothing", (home / "Music/clash.txt").read_text() == "other")

# large folder
big = home / "big"
big.mkdir()
for i in range(20000):
    (big / f"file {i}.txt").touch()
t = time.time()
w.go(str(big))
while len(w.pane().model.rows) < 20000 and time.time() - t < 20:
    wait(10)
print(f"20,000 files shown in {time.time() - t:.2f} s")
t = time.time(); w.set_view("l"); wait(1); print(f"icon view in {time.time() - t:.2f} s")
t = time.time(); w.set_sort("size", True); wait(1); print(f"sorted in {time.time() - t:.2f} s")
w.set_sort("name", False)
w.set_view("details")
w.resize(640, 460)
w.go(core.HOME)
wait(400)
shot("small")
print("FAILED: " + "; ".join(fails) if fails else "ALL OK")
w.close()
if home == Path("/home/you"):
    __import__("shutil").rmtree(home)
os._exit(bool(fails))
