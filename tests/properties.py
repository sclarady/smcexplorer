"""The Properties window, and running programs from it. Usage: properties.py <folder>"""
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
import stat, subprocess, hashlib
from smcexplorer import props, facts
from PyQt6.QtWidgets import QLabel, QMessageBox
mode=lambda p: oct(stat.S_IMODE(os.stat(p).st_mode))
def props_on(paths, f):
    w.go(os.path.dirname(str(paths[0]))); w.refresh(); wait(900); w.pane().select([str(p) for p in paths])
    assert w.pane().selected(), paths
    dlg(f, w.properties)
tool=home/"Downloads/get-photos.sh"; tool.parent.mkdir(exist_ok=True); tool.write_text(f"#!/bin/sh\necho ran in $PWD > {home}/ran\n"); tool.chmod(0o644)
def f(b):
    names=[b.tabs.tabText(i) for i in range(b.tabs.count())]; ok("four tabs "+str(names), names==["General","Permissions","Checksums","Details"])
    shot("p-general",b); b.tabs.setCurrentIndex(1); wait(100); shot("p-perm",b)
    c=b.controls; ok("nothing to apply", not b.use.isEnabled())
    c["runs"].click(); ok("can apply", b.use.isEnabled()); b.use.click(); wait(700)
    ok("runs now "+mode(tool), mode(tool)=="0o755" and not b.use.isEnabled() and "755" in b.mode.text())
    c["others"].setCurrentIndex(0); b.say_ok.click()
props_on([tool],f); wait(800); ok("OK saves "+mode(tool), mode(tool)=="0o750"); shot("p-toast")
w.undo(); wait(700); w.undo(); wait(700); ok("undo "+mode(tool), mode(tool)=="0o644")
# running
def boxed(word,text=None):
    def go(b):
        shot("run-"+word.replace(" ","")[:8],b); ok("asks: "+b.text(), text is None or text in b.text())
        next(x for x in b.buttons() if x.text().replace("&","")==word).click()
    return go
opened=[]; w.open_outside=lambda p:(opened.append(p),True)[1]
e=lambda: next(x for x in w.pane().model.rows if x.path==str(tool))
w.open_entries([e()]); ok("not allowed: opens in editor", opened==[str(tool)])
tool.chmod(0o755); w.refresh(); wait(500)
dlg(boxed("Run","Do you want to run"), lambda: w.open_entries([e()])); wait(500); ok("ran", (home/"ran").exists() and (home/"ran").read_text().strip()==f"ran in {tool.parent}")
dlg(boxed("Open to read"), lambda: w.open_entries([e()])); ok("read", len(opened)==2)
dlg(boxed("Cancel"), lambda: w.open_entries([e()])); ok("cancel", len(opened)==2)
import shutil as sh
elf=home/"Downloads/Tool.AppImage"; sh.copy("/usr/bin/true",elf); elf.chmod(0o644); w.refresh(); wait(600)
ent=next(x for x in w.pane().model.rows if x.path==str(elf))
def second(b): ok("goes to Permissions", b.tabs.currentIndex()==1); b.controls["runs"].click(); b.say_ok.click()
def first(b): QTimer.singleShot(600, lambda: second(gapp.activeModalWidget())); boxed("Open permissions","isn't allowed")(b)
dlg(first, lambda: w.open_entries([ent])); wait(900); ok("appimage allowed", mode(elf)=="0o755")
# checksums
iso=home/"Downloads/linux.iso"; data=os.urandom(1000)*30000; iso.write_bytes(data); good=hashlib.sha256(data).hexdigest()
def f(b):
    b.tabs.setCurrentIndex(2); b.paste.setText(good+"  linux.iso"); wait(700); shot("p-sum",b); ok("match", "It matches" in b.verdict.text() and b.sums["SHA-256"][0].text().replace("\n","")==good)
    b.paste.setText("0"*64); wait(100); shot("p-sumbad",b); ok("no match","doesn't match" in b.verdict.text())
    b.paste.setText("abc"); wait(50); ok("partial","isn't a complete" in b.verdict.text()); b.paste.setText("")
    b.paste.setFocus(); key(Qt.Key.Key_Return, who=b.paste); ok("Enter keeps it open", b.isVisible())
    b.sums["SHA-512"][1].click(); b.sums["MD5"][1].click(); wait(900); shot("p-sumall",b); b.sums["MD5"][1].click(); ok("copied", gapp.clipboard().text()==hashlib.md5(data).hexdigest()); b.reject()
props_on([iso],f)
# folder
def f(b):
    b.tabs.setCurrentIndex(1); wait(100); shot("p-folder",b); ok("no checksum for folder",[b.tabs.tabText(i) for i in range(3)]==["General","Permissions","Details"] and b.tabs.count()==3)
    b.tabs.setCurrentIndex(2); wait(300); shot("p-folderdetails",b); b.tabs.setCurrentIndex(1)
    b.controls["group"].setCurrentIndex(0); b.controls["others"].setCurrentIndex(0); b.controls["inside"].click(); b.say_ok.click()
props_on([home/"Pictures"],f); wait(900)
ok("inside", {mode(p) for p in (home/"Pictures").rglob("*") if p.is_file()}=={"0o600"} and mode(home/"Pictures")=="0o700"); w.undo(); wait(800); ok("inside undone", mode(home/"Pictures")=="0o755")
# many
def f(b): b.tabs.setCurrentIndex(1); wait(100); shot("p-many",b); ok("mixed", b.controls["runs"].isTristate() and not b.use.isEnabled()); b.controls["runs"].setCheckState(Qt.CheckState.Checked); b.say_ok.click()
iso.chmod(0o644); props_on([tool,iso],f); wait(700); ok("both run", mode(iso)=="0o755")
# picture, music
def det(n):
    def f(b): b.tabs.setCurrentIndex(b.tabs.count()-1); wait(500); shot(n,b); b.reject()
    return f
props_on([home/"Pictures/Lake 1.jpg"],det("p-picture"))
subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=d=205","-metadata","title=Road trip","-metadata","artist=The Loons","-metadata","album=Up North",str(home/"Music/Road trip.mp3")])
props_on([home/"Music/Road trip.mp3"],det("p-music"))
def f(b): b.tabs.setCurrentIndex(1) if b.tabs.tabText(1)=="Permissions" else 0; wait(100); shot("p-home",b); ok("home has no 'inside'", "inside" not in b.controls); b.reject()
props_on([home],f) if home.parent.is_dir() else 0
w.apply_options({**{k: w.settings[k] for k in ("hidden","extensions","letters","preview","frame")},"theme":"dark"},False)
props_on([tool],lambda b:(b.tabs.setCurrentIndex(1),wait(100),shot("p-dark",b),b.reject()))
real=core.terminal; print("terminal",core.terminal())
(home/"ran").unlink(); core.run_file(str(tool),True); wait(4000); ok("ran in terminal",(home/"ran").exists())
subprocess.run(["pkill","-P",str(os.getpid()),"konsole"])
print("FAILS",fails,flush=True); os._exit(bool(fails))
