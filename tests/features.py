"""Renaming many, side by side, tabs and what's using space, in the real window. Usage: features.py <folder>"""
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
# rename many
w.go(str(d)); wait(600)
names=["photo 2.txt","photo 10.txt","Snow day.mp4"]
w.pane().select([str(d/n) for n in names]); 
def f(b):
    shot("rename",b)
    b.name.setText("Trip"); wait(250); ok("preview", b.list.topLevelItem(0).text(1)=="Trip 1.txt")
    b.name.setText("a/b"); wait(250); ok("bad name stops it", not b.yes.isEnabled()); shot("rename-bad",b)
    b.how.setCurrentIndex(1); b.old.setText("PHOTO"); b.new.setText("Pic"); wait(250); shot("rename-replace",b)
    ok("replace", b.yes.text()=="Rename 2 items")
    b.how.setCurrentIndex(0); b.name.setText("Trip"); b.go()
dlg(f, lambda: key(Qt.Key.Key_F2)); wait(500)
ok("renamed", all((d/n).exists() for n in ("Trip 1.txt","Trip 2.txt","Trip 3.mp4"))); ok("selected after", len(w.pane().selected())==3); shot("renamed")
w.undo(); wait(700); ok("undone", all((d/n).exists() for n in names))
# side by side
key(Qt.Key.Key_S, C|S); wait(500)
h=w.holder(); ok("two sides", len(h.panes)==2 and h.active is h.panes[1])
w.go(str(home/"Music")); wait(500); shot("sides")
left,right=h.panes
QTest.mouseClick(left.details.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(60,20)); wait(300)
ok("click moves use", w.pane() is left and w.address is not None); 
left.select([str(d/"backup.py")]); wait(100)
menu(lambda m:(shot("menu-sides",m), ok("menu has other side","Copy to the other side" in texts(m)), next(a for a in m.actions() if a.text()=="Copy to the other side").trigger()), lambda: w.item_menu(w.mapToGlobal(QPoint(300,150)),True))
wait(900); ok("copied across",(home/"Music/backup.py").exists()); 
key(Qt.Key.Key_F6); ok("F6", w.pane() is right)
ok("tab name", w.tabs.tabText(0)=="Documents  |  Music"); 
key(Qt.Key.Key_S,C|S); wait(300); ok("one side again", len(h.panes)==1 and w.pane() is right)
key(Qt.Key.Key_S,C|S); wait(300)
# tabs
w.new_tab(str(home/"Pictures")); wait(400); w.go(str(home)); wait(300)
key(Qt.Key.Key_W,C); wait(300); ok("closed", w.tabs.count()==1)
key(Qt.Key.Key_T,C|S); wait(500); ok("reopened with history", w.tabs.count()==2 and w.pane().path==str(home) and w.pane().back==[str(home/"Pictures")])
w.close_tab(0); wait(200); w.reopen_tab(); wait(400); ok("two sides come back in place", w.tabs.currentIndex()==0 and len(w.holder().panes)==2)
menu(lambda m: shot("tab-menu",m), lambda: w.tab_menu(0,w.mapToGlobal(QPoint(50,20))))
w.reopen_tab(); wait(200); shot("nothing-closed")
w.settings["start"]="tabs"; w.show_where(); wait(1900)
ok("written down", core.Settings()["tabs"]==w.open_tabs() and len(w.open_tabs())==2)
w.settings["tabs"]=w.open_tabs()+[["/gone"],[3],7]; w.settings["tab"]=1; w.settings.save()
w2=gui.Window(); w2.show(); wait(600)
ok("restored", [p for p in w2.open_tabs()]==w.open_tabs() and w2.tabs.currentIndex()==1); w2.close(); wait(200)
# space
def big(p,n): p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(os.urandom(1000)*n)
big(home/"Videos/Trips/Canada.mp4",9000); big(home/"Videos/clip.mp4",3000); big(home/"Downloads/setup.iso",15000); big(home/".cache/x/blob",2500)
w.space_in(str(home)); wait(1200); b=w.spaces[0]; b.list.setCurrentItem(b.list.topLevelItem(0)); shot("space",b)
ok("biggest first", b.list.topLevelItem(0).text(0)=="Downloads")
v=next(b.list.topLevelItem(i) for i in range(9) if b.list.topLevelItem(i).text(0)=="Videos"); b.opened(v); wait(200); shot("space-in",b)
b.files.click(); wait(200); shot("space-files",b); b.list.setCurrentItem(b.list.topLevelItem(0)); b.remove(); wait(1200)
ok("trashed", not (home/"Downloads/setup.iso").exists()); shot("space-trashed",b)
b.list.setCurrentItem(b.list.topLevelItem(0)); b.reveal(); wait(700); ok("shown in folder", [e.name for e in w.pane().selected()]==["Canada.mp4"])
b.close(); wait(200); ok("space closed", not w.spaces and not [x for x in gapp.topLevelWidgets() if type(x).__name__ == "SpaceWindow"])
w.space_in("/usr"); wait(50); key(Qt.Key.Key_Escape, who=w.spaces[0]); ok("Escape closes it", not w.spaces)
# menus
w.go(str(home)); wait(500); w.pane().select([str(home/"Music")])
menu(lambda m: shot("menu-folder",m), lambda: w.item_menu(w.mapToGlobal(QPoint(300,30)),True))
menu(lambda m: shot("menu-more",m), lambda: w.b_more.showMenu())
ran=[]; core.open_terminal=ran.append; key(Qt.Key.Key_F4,S); ok("terminal", ran==[str(home)])
dlg(lambda x:(shot("openwith",x), x.reject()), lambda: w.pick_app([str(d/"backup.py")]))
dlg(lambda x:(x.start.showPopup(), wait(200), x.start.hidePopup(), shot("options",x), x.reject()), lambda: gui.Options(w).exec())
w.pin(str(home/"Music")); chosen=[e for e in w.pane().model.rows if e.name in("Music","3D Prints")]
w.follow({str(home/"Music"):str(home/"Tunes")}); ok("pins follow", str(home/"Tunes") in w.settings["pins"])
w.apply_options({**{k: w.settings[k] for k in ("hidden","extensions","letters","preview","frame")},"theme":"dark"},False); w.go(str(d)); wait(500)
w.set_picture(__import__("smcexplorer.icons").icons.keep_background(str(home/"Pictures/Lake 1.jpg")),30); wait(300); shot("sides-dark")
w.resize(905,600); wait(300); shot("mid"); w.resize(700,480); wait(300); shot("small"); w.close()
print("FAILS",fails,flush=True); __import__("shutil").rmtree(home) if home == Path("/home/you") else None; os._exit(bool(fails))
