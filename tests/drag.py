"""Drags files with a real mouse pointer, in every view. Needs xdotool and an X display, such as:

    xvfb-run -s "-screen 0 1600x1100x24" python3 tests/drag.py"""
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

home = Path(tempfile.mkdtemp())
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local/share"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for n in ("Garden", "Music", "Documents"):
    (home / n).mkdir()
from PyQt6.QtCore import QPoint  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from smcexplorer import gui, updates  # noqa: E402
from smcexplorer.files import VIEWS  # noqa: E402

updates.look = lambda: ""
app = gui.App(sys.argv[:1])
app.setStyle("Fusion")
sys.excepthook = gui.oops
w = gui.open_window(str(home))
w.move(50, 50)
wait, fails = QTest.qWait, 0
wait(1500)


def drag(a, b):
    done = []

    def go():
        def x(*words):
            subprocess.run(["xdotool", *map(str, words)], check=True)
        x("mousemove", a.x(), a.y())
        time.sleep(.2)
        x("mousedown", 1)
        for i in range(1, 21):
            x("mousemove", a.x() + (b.x() - a.x()) * i // 20, a.y() + (b.y() - a.y()) * i // 20)
            time.sleep(.03)
        time.sleep(.4)
        x("mouseup", 1)
        time.sleep(.3)
        done.append(1)
    threading.Thread(target=go).start()
    while not done:
        wait(50)
    wait(1000)


def at(pane, name):
    v = pane.view()
    i = pane.model.index(pane.model.where[str(Path(pane.path, name))], 0)
    v.scrollTo(i)
    wait(100)
    r = v.visualRect(i)
    return v.viewport().mapToGlobal(QPoint(r.x() + 40, r.center().y()))


def new(name):
    (home / name).write_text("x")
    wait(1000)
    return name


def check(what, path):
    global fails
    print("ok  " if (home / path).exists() else "FAIL", what, flush=True)
    fails += not (home / path).exists()


for view in VIEWS:
    w.set_view(view)
    f = new(f"{view}.txt")
    drag(at(w.pane(), f), at(w.pane(), "Garden"))
    check(f"{view}: onto a folder", f"Garden/{f}")
f = new("side.txt")
item = next(w.side.item(n) for n in range(w.side.count()) if "Music" in w.side.item(n).text())
drag(at(w.pane(), f), w.side.viewport().mapToGlobal(w.side.visualItemRect(item).center()))
check("onto the sidebar", "Music/side.txt")
w.open_side(str(home / "Documents"))
wait(1000)
left, right = w.holder().panes
for view in ("details", "l"):
    w.set_view(view)
    wait(300)
    check(f"{view}: both sides switch", "" if left.currentWidget() is left.view() else "no")
    for down in (.5, .88):                              # the second time the message with Undo is in the way
        f = new(f"{view}{down}.txt")
        drag(at(left, f), right.mapToGlobal(QPoint(right.width() // 2, int(right.height() * down))))
        check(f"{view}: to the other side", f"Documents/{f}")
        drag(at(right, f), left.mapToGlobal(QPoint(left.width() // 2, int(left.height() * .88))))
        check(f"{view}: and back", f)
print("ALL OK" if not fails else f"{fails} FAILED", flush=True)
os._exit(bool(fails))
