"""Right-clicking drives: Properties, icons and new windows. Usage: drives.py <folder>"""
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

from PyQt6.QtCore import QTimer  # noqa: E402
def ok(what, good):
    print("ok  " if good else "FAIL", what)
    if not good: fails.append(what)
def dlg(f, act):
    def go():
        b=gapp.activeModalWidget()
        try: f(b)
        except Exception as e: fails.append(repr(e)); print("FAIL",repr(e)); b.reject()
    QTimer.singleShot(500, go); act(); wait(700)
def menu(f, act):
    def go():
        m=gapp.activePopupWidget()
        try: f(m)
        finally:
            while gapp.activePopupWidget(): gapp.activePopupWidget().close()
    QTimer.singleShot(400, go); act(); wait(300)
def texts(m): return [a.text().split("\t")[0] for a in m.actions()]
from smcexplorer import parts
from PyQt6.QtWidgets import QLabel, QPushButton, QToolButton
NEW = ["Open", "Open in new tab", "Open in new window"]


def side(name):
    return next(w.side.item(n) for n in range(w.side.count()) if name in w.side.item(n).text())


def side_menu(name, f):
    menu(f, lambda: w.side.menu(w.side.visualItemRect(side(name)).center()))


def words(b):
    return " | ".join(x.text().replace("\u200b", "") for x in b.findChildren(QLabel))


def press(m, text):
    next(a for a in m.actions() if a.text().split("\t")[0] == text).trigger()


def card_named(name):
    return next(b for b in w.pane().findChildren(QPushButton) if b.accessibleName().startswith(name) and b.isVisible())


side_menu("PHOTOS", lambda m: (shot("menu-drive", m), ok(f"open drive {texts(m)}", texts(m) == [*NEW, "Safely remove", "What's using space…", "Change drive icon…", "Properties"])))
side_menu("Windows", lambda m: ok(f"closed drive {texts(m)}", texts(m) == [*NEW, "Change drive icon…", "Properties"]))
side_menu("Linux System", lambda m: ok("system drive", "Safely remove" not in texts(m) and "Properties" in texts(m)))
side_menu("Music", lambda m: ok(f"folder {texts(m)}", texts(m)[:3] == NEW and "Properties" in texts(m)))
side_menu("This PC", lambda m: ok("This PC", texts(m) == NEW))
# new windows
side_menu("PHOTOS", lambda m: press(m, "Open in new window"))
wait(600)
ok("new window", len(gui.windows) == 2 and gui.windows[1].pane().path == str(home / "3D Prints") if w in gui.windows else gui.windows[-1].pane().path == str(home / "3D Prints"))
other = gui.windows[-1]
real, core.open_drive = core.open_drive, lambda device: str(home / "Pictures")
side_menu("Windows", lambda m: press(m, "Open in new window"))
wait(900)
ok("closed drive opens in a new window", gui.windows[-1] is not other and gui.windows[-1].pane().path == str(home / "Pictures"))
gui.windows[-1].close()
w.activateWindow()
if w not in gui.windows:
    gui.windows.append(w)
wait(300)
# the icon
def choose(b):
    shot("drive-icons", b)
    next(x for x in b.findChildren(QToolButton) if x.accessibleName() == "Green drive").click()
    wait(100)
    shot("drive-icons-green", b)
    next(x for x in b.findChildren(QToolButton) if x.toolTip() == "USB stick").click()
dlg(choose, lambda: parts.choose_drive_icon(w, w.drives[2], w))
k = w.drives[2].key()
ok("kept", core.Settings()["drive_icons"] == {k: "drive:usb::green"})
ok("other window too", other.settings["drive_icons"] == {k: "drive:usb::green"})
ok("look", w.folder_look(str(home / "3D Prints"))[0] == "usb")
other.close()
ok("closing the other keeps it", core.Settings()["drive_icons"] == {k: "drive:usb::green"})
dlg(lambda b: next(x for x in b.findChildren(QToolButton) if x.toolTip() == "Games").click(), lambda: parts.choose_drive_icon(w, w.drives[1], w))
w.go(core.PC)
wait(700)
shot("drives-pc")
menu(lambda m: (shot("menu-card", m), ok("card menu", "Properties" in texts(m) and "Change drive icon…" in texts(m))),
     lambda: card_named("PHOTOS").customContextMenuRequested.emit(QPoint(20, 20)))
menu(lambda m: ok("closed card menu", "Properties" in texts(m)), lambda: card_named("Windows").customContextMenuRequested.emit(QPoint(20, 20)))
menu(lambda m: ok("folder card menu", texts(m) == [*NEW, "Properties"]), lambda: card_named("Music").customContextMenuRequested.emit(QPoint(20, 20)))


def open_(b):
    wait(300)
    shot("p-drive", b)
    t = words(b)
    ok("drive Properties " + str([b.tabs.tabText(i) for i in range(b.tabs.count())]), "Free" in t and "Removable drive" in t and "…" not in t)
    b.tabs.setCurrentIndex(b.tabs.count() - 1)
    wait(100)
    shot("p-drive-details", b)
    b.tabs.setCurrentIndex(0)

    def normal():
        x = gapp.activeModalWidget()
        next(y for y in x.findChildren(QPushButton) if y.text() == "Back to normal").click()
    QTimer.singleShot(400, normal)
    b.image.click()
    wait(200)
    ok("back to normal from Properties", k not in core.Settings()["drive_icons"])
    b.reject()


dlg(open_, lambda: w.properties_of(w.drives[2].mount, w.drives[2]))


def closed(b):
    shot("p-drive-closed", b)
    ok("closed drive Properties", "Not open yet" in words(b) and b.tabs.count() == 2)
    b.reject()


dlg(closed, lambda: w.properties_of("", w.drives[1]))
w.go(str(home / "3D Prints"))
wait(500)
w.pane().select([])
dlg(lambda b: (ok("Alt+Enter in the drive", b.drive is w.drives[2]), b.reject()), w.properties)
dlg(lambda b: (ok("system drive, root", b.drive.mount == "/" and "inside" not in b.controls), b.reject()), lambda: w.properties_of("/"))
dlg(lambda b: (ok("sidebar folder", b.drive is None and b.one.path == str(home / "Music")), b.reject()), lambda: w.properties_of(str(home / "Music")))
print("FAILS", fails, flush=True)
os._exit(bool(fails))
