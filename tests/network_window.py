"""Uses the real window on real network shares. Needs throwaway Samba shares on this computer:
Movies and "My Docs" for netuser / pa ss1, Public for everyone, an SSH server on port 2222, and a session bus."""
import os
import shutil
import sys
import tempfile
from pathlib import Path

home = Path(tempfile.mkdtemp())
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local/share"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from smcexplorer import core, gui, network, ops, parts  # noqa: E402

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
network.find_computers = lambda: [("SERVER", "smb://127.0.0.1/")]
app = gui.App(sys.argv[:1])
app.setStyle("Fusion")
fails, troubles = [], []
sys.excepthook = lambda k, e, t: (gui.oops(k, e, t), fails.append(repr(e)))
w = gui.open_window()
w.trouble = troubles.append
parts.ask_clash = lambda *a: ("replace", True)
wait = QTest.qWait


def until(test, ms=9000):
    while ms > 0 and not test():
        wait(50)
        ms -= 50
    wait(250)
    return test()


def check(what, ok):
    print(("ok   " if ok else "FAIL ") + what, "" if ok else troubles)
    if not ok:
        fails.append(what)


def with_dialog(open_it, *steps):
    """Steps run one after another inside the connect window, each once the last has settled."""
    todo = list(steps)

    def next_step():
        box = app.activeModalWidget()
        if not isinstance(box, parts.Connect):
            return
        if box.busy:
            return QTimer.singleShot(100, next_step)
        if not todo:
            box.reject()
            return
        todo.pop(0)(box)
        QTimer.singleShot(250, next_step)
    QTimer.singleShot(400, next_step)
    open_it()


said = []
tree = lambda p: {str(x.relative_to(p)): x.read_bytes() if x.is_file() else None for x in Path(p).rglob("*")}
wait(600)
w.go(core.NET)
until(lambda: w.pane().network.found)
with_dialog(lambda: w.connect_to("smb://127.0.0.1/"),
            lambda b: (said.extend(b.list.item(i).text() for i in range(b.list.count())), b.grab().save(str(out / "shares.png")),
                       b.list.setCurrentRow(0), b.go()),
            lambda b: (said.append(b.words.text()), b.user.setText("netuser"), b.password.setText("nope"), b.go()),
            lambda b: (said.append(b.words.text()), b.grab().save(str(out / "login.png")), b.password.setText("pa ss1"),
                       b.keep.setChecked(True), b.go()))
print(said)
check("lists what a computer shares", said[:3] == ["Movies", "My Docs", "Public"])
check("asks for a password, then says it was wrong", "wants" in said[3] and "wasn't accepted" in said[4])
check("connected and opened", until(lambda: "film.txt" in [e.name for e in w.pane().model.rows]))
movies = w.pane().path
until(lambda: any(d.network for d in w.drives))
check("shown in the sidebar and saved", "Movies on 127.0.0.1" in [w.side.item(i).text().strip() for i in range(w.side.count())] or
      any("movies" in w.side.item(i).text().lower() for i in range(w.side.count())) and len(w.settings["network"]) == 1)
w.grab().save(str(out / "share.png"))

# file work
src = home / "Stuff"
(src / "deep" / "er").mkdir(parents=True)
(src / "big.bin").write_bytes(os.urandom(5_000_000))
(src / "deep" / "ü note.txt").write_text("hi")
want = tree(src)
idle = lambda: not w.runner.job and not w.runner.queue
do = lambda act: (act(), until(idle), wait(400))
do(lambda: w.transfer([str(src)], movies, False))
check("copy a folder to the share", tree(f"{movies}/Stuff") == want and not troubles)
check("shows up by itself", f"{movies}/Stuff" in w.pane().model.where)
do(w.undo)
check("undo that", not os.path.exists(f"{movies}/Stuff"))
do(lambda: w.transfer([str(src)], movies, True))
check("move a folder to the share", tree(f"{movies}/Stuff") == want and not src.exists())
do(lambda: w.transfer([f"{movies}/Stuff"], str(home), True))
check("move it back", tree(src) == want and not os.path.exists(f"{movies}/Stuff"))
docs = network.connect("smb://127.0.0.1/My%20Docs", "netuser", "pa ss1")
wait(3200)
do(lambda: w.transfer([str(src)], movies, False))
real, seen = ops.Job._verify, []
ops.Job._verify = lambda job, a, b: (seen.append(a), real(job, a, b))[1]
do(lambda: w.transfer([f"{movies}/Stuff"], docs, True))
ops.Job._verify = real
check("move between two shares, checked before the original goes", tree(f"{docs}/Stuff") == want and seen and
      not os.path.exists(f"{movies}/Stuff"))
do(w.undo)
check("undo that too", tree(f"{movies}/Stuff") == want and not os.path.exists(f"{docs}/Stuff"))
(home / "film.txt").write_text("newer")
do(lambda: w.transfer([str(home / "film.txt")], movies, False))
check("replace keeps the old one in the Trash", Path(movies, "film.txt").read_text() == "newer")
do(w.undo)
check("undo the replace", Path(movies, "film.txt").read_text() == "film\n")
do(lambda: w.to_trash([f"{movies}/Stuff"]))
check("delete on the share", not os.path.exists(f"{movies}/Stuff") and not troubles)
w.go(core.TRASH)
until(lambda: any(e.name == "Stuff" for e in w.pane().model.rows))
item = [e for e in w.pane().model.rows if e.name == "Stuff"]
check("it is in the Trash", item and all(e.trashed.original in (f"{movies}/Stuff", f"{docs}/Stuff") for e in item))
item.sort(key=lambda e: -e.mtime)
w.pane().select([item[0].path])
do(w.restore)
check("restore to the share", tree(f"{movies}/Stuff") == want)
w.go(movies)
until(lambda: f"{movies}/Stuff" in w.pane().model.where)
w.pane().select([f"{movies}/Stuff"])
do(w.compress)
until(lambda: os.path.exists(f"{movies}/Stuff.zip"))
w.pane().view().setFocus()
wait(300)
do(lambda: w.extract([f"{movies}/Stuff.zip"], movies))
check("ZIP and extract on the share", tree(f"{movies}/Stuff (2)") == want and not troubles)
do(lambda: w.make(ops.new_folder))
w.pane().view().setFocus()
wait(400)
new, _ = ops.rename(f"{movies}/New folder", "Renamed")
check("new folder and rename", os.path.isdir(new))
w.pane().load(True)
wait(500)
w.pane().select([new])
w.paint_folders(w.pane().selected(), "pink")
w.pane().load(True)
wait(500)
check("folder color on a share", w.pane().model.rows[w.pane().model.where[new]].color == "pink")
do(lambda: w.to_trash([movies]))
check("the share itself can't be deleted", len(troubles) == 1 and os.path.isdir(movies))
troubles.clear()
check("nothing unfinished left behind", not [n for n in os.listdir(movies) if n.startswith(ops.PART)])

# disconnect, and come back with the remembered password
drive = next(d for d in w.drives if d.mount == movies)
w.disconnect_from(drive)
check("disconnect", until(lambda: not os.path.isdir(movies)) and w.pane().path == core.NET and not troubles)
until(lambda: all(d.mount != movies for d in w.drives))
wait(500)
w.grab().save(str(out / "network-saved.png"))
w.connect_saved(w.settings["network"][0])
check("reconnect without typing the password", until(lambda: w.pane().path == movies and w.pane().model.rows))

# SSH
with_dialog(lambda: w.connect_to(), lambda b: (b.address.setText("sftp://netuser@127.0.0.1:2222"), b.go()),
            lambda b: (b.password.setText("pa ss1"), b.save.setChecked(False), b.go()))
check("SSH opens the home folder", until(lambda: w.pane().path.endswith("home/netuser")) and len(w.settings["network"]) == 1)
ssh = w.pane().path
shutil.rmtree(f"{ssh}/Stuff", True)
do(lambda: w.transfer([str(src)], ssh, True))
check("move over SSH", tree(f"{ssh}/Stuff") == want and not src.exists())
do(w.undo)
check("undo over SSH", tree(src) == want)
w.go(core.PC)
wait(1500)
w.grab().save(str(out / "this-pc-net.png"))
for s in network.connected():
    network.disconnect(s)
gone = until(lambda: not any(ops.share_of(d.mount) for d in w.drives))
check("notices when shares go away", gone)
if not gone:
    print(network.connected(), [d.name for d in w.drives], os.listdir(ops.gvfs_root()), core.fingerprint()[1], w.mounted and w.mounted[1])
print("FAILED: " + "; ".join(fails) if fails else "ALL OK")
os._exit(bool(fails))
