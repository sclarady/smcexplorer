"""Opens every dialog and checks that no text or picture is cut off. Run with QT_FONT_DPI=96, 120, 144 for larger text."""
import os
import sys
import tempfile
from pathlib import Path

home = tempfile.mkdtemp()
os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_DATA_HOME=home + "/.local/share")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QLabel  # noqa: E402
from smcexplorer import gui, parts, updates  # noqa: E402

updates.look = lambda: ""
Path(home, "A folder with quite a long name that has to wrap in the window").mkdir()
app = gui.App(sys.argv[:1])
app.setStyle("Fusion")
if os.environ.get("SMC_FONT"):
    from PyQt6.QtGui import QFont
    app.setFont(QFont(os.environ["SMC_FONT"], 10))
w = gui.open_window()
QTest.qWait(700)
w.pane().select([w.pane().model.rows[0].path])
bad = 0


def look(name, act):
    def check():
        global bad
        box = app.activeModalWidget()
        if name.endswith("Checksums"):
            for _, button in box.sums.values():
                button.click()
            box.paste.setText("0" * 64)
            QTest.qWait(500)
        box.resize(box.width(), box.height() - 60)      # as a desktop might; it must refuse to go too small
        QTest.qWait(150)
        for each in box.findChildren(QLabel):
            pix = each.pixmap()
            need = pix.deviceIndependentSize().height() if not pix.isNull() else \
                each.heightForWidth(each.width()) if each.wordWrap() else each.sizeHint().height()
            if each.isVisible() and (each.text() or not pix.isNull()):
                if each.height() < need - 1 or not box.rect().contains(each.geometry()):
                    bad += 1
                    print(f"CUT OFF in {name}: {each.text()[:50]!r} has {each.height()}, needs {need}")
        if len(sys.argv) > 1:
            box.grab().save(f"{sys.argv[1]}/{name}.png")
        box.close()
    QTimer.singleShot(1200, check)
    act()


look("about", w.about)
look("about-checking", lambda: w.about(True))
look("drive-icon", lambda: parts.choose_drive_icon(w, w.drives[0], w))
look("drive-properties", lambda: w.properties_of("/"))
look("properties", w.properties)
from smcexplorer import core, props  # noqa: E402
script = Path(home, "A script with quite a long name.sh")
script.write_text("#!/bin/sh\n")
for page in ("Permissions", "Checksums", "Details"):
    look("properties-" + page, lambda: props.Properties(w, [core.make_entry(str(script), script.name, w.settings)], page).exec())
look("options", lambda: parts.Options(w).exec())
look("connect", lambda: parts.Connect(w, "smb://x/y", "me", "This computer wants a user name and password.").exec())
look("open-with", lambda: parts.OpenWith(w, [str(Path(home, "A file with a really long name that goes on.txt"))], []).exec())
look("lock", lambda: parts.Lock(w, "A file with a really long name that goes on and on.zip").exec())


def bad_password():
    box = parts.Lock(w, "Files.zip")
    QTimer.singleShot(200, lambda: box.one.setText("\u00e9"))
    box.exec()


look("lock-bad", bad_password)
new = updates.Found("9.9.9")
look("update-page", lambda: parts.Update(w, new).exec())


def update_stage(act):
    box = parts.Update(w, new)
    QTimer.singleShot(300, lambda: act(box))
    box.exec()


look("update-failed", lambda: update_stage(lambda b: b.failed(updates.Trouble("The update couldn't be installed. E: " + "A long reason " * 12))))
look("update-done", lambda: update_stage(lambda b: b.finished_update(None)))
from smcexplorer import extras  # noqa: E402
look("rename-many", lambda: extras.RenameMany(w, w.pane().model.rows * 3).exec())
look("space", lambda: extras.SpaceWindow(w, home).exec())
look("chooser", lambda: parts.choose_icon(w, w.pane().selected(), w))
print("ALL FIT" if not bad else f"{bad} CUT OFF")
os._exit(bool(bad))
