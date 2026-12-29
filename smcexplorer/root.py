# SPDX-License-Identifier: GPL-3.0-or-later
"""Opening folders and files as root (the administrator).

Folders: a second window runs as root. It is marked in red, never goes online, and starts apps as the person, not as root.
Files:   a small helper reads the file as root and gives the person a private copy to edit. Each time the copy is saved,
         the helper puts it in the real file's place. The editor itself never gets administrator rights.

The system asks for the password each time, in its own window (see packaging/io.github.sclarady.smcexplorer.policy).
"""
import hashlib
import json
import os
import pwd
import queue
import re
import select
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import uuid

from . import core, ops

HELPER = "/usr/lib/smcexplorer/as-root"
POLICY = "/usr/share/polkit-1/actions/io.github.sclarady.smcexplorer.policy"
BIGGEST = 100 * 1024 * 1024
active = False                  # True in a window that runs as root
person = {}                     # in that window: how to start a program as the person instead of root
sent = {}                       # and what the person's own window told it


def available():
    return not active and os.geteuid() != 0 and bool(shutil.which("pkexec")) and os.path.exists(HELPER) and os.path.exists(POLICY)


def message(settings):
    """What the helper is told: how to reach the person's screen, and how the window should look."""
    look = {k: settings[k] for k in ("view", "sort", "descending", "hidden", "extensions", "letters", "theme", "frame", "preview")}
    return {"env": dict(os.environ), "look": look}


def start(kind, path, settings, talk=False):
    """Runs the helper on a folder or a file, and returns the process. Only the first line sent to it is ours to fill in."""
    if active:
        command, first, extra = [HELPER, kind, path], sent, {"env": {**os.environ, "PKEXEC_UID": str(person["user"])}}
    else:
        command, first, extra = ["pkexec", HELPER, kind, path], message(settings), {}
    p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE if talk else subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, **extra)

    def feed():
        try:
            p.stdin.write(json.dumps(first).encode() + b"\n")
            p.stdin.flush()
            if not talk:
                p.stdin.close()
        except OSError:
            pass                                    # it has already ended
    threading.Thread(target=feed, daemon=True).start()
    return p


class Editing:
    """One file being edited as root, seen from the window. Things it has to say arrive in said."""

    def __init__(self, path, settings):
        self.path, self.copy, self.said, self.over = path, "", queue.SimpleQueue(), False
        self.process = start("file", path, settings, True)
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        for line in self.process.stdout:
            try:
                self.said.put(json.loads(line))
            except ValueError:
                pass
        self.said.put({"ended": self.process.wait()})

    def tell(self, word):
        try:
            self.process.stdin.write(word.encode() + b"\n")
            self.process.stdin.flush()
        except (OSError, ValueError):
            pass

    def finish(self):
        """Saves anything that isn't saved yet, removes the copy, and ends the helper."""
        try:
            self.process.stdin.close()
        except OSError:
            pass


# ---------------------------------------------------------------- everything below runs as root

class Copy:
    """The person's copy of a file, and the way back. Nothing in the copy's folder is trusted, because the person owns it."""

    def __init__(self, path, uid, gid):
        self.path, self.uid = os.path.realpath(path), uid
        self.real = os.path.basename(self.path)
        self.home = os.open(os.path.dirname(self.path), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)    # nobody can swap it for a link now
        if os.readlink(f"/proc/self/fd/{self.home}") != os.path.dirname(self.path):
            raise ops.Problem("That folder has just been moved. Try again.")
        try:
            data = self.read_real()
        except FileNotFoundError:
            raise ops.Problem(f"“{os.path.basename(path)}” is no longer there.") from None
        self.folder = tempfile.mkdtemp(prefix="smcexplorer-root-")
        self.name = os.path.basename(self.path)
        self.copy = os.path.join(self.folder, self.name)
        try:
            with open(self.copy, "xb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(data)
                os.fchown(f.fileno(), uid, gid)
            self.dir = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            os.fchown(self.dir, uid, gid)
        except BaseException:
            shutil.rmtree(self.folder, ignore_errors=True)
            raise
        self.kept = hashlib.sha256(data).digest()        # what the real file holds, as far as we know
        self.stamp = self.look()

    def read_real(self):
        fd = os.open(self.real, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=self.home)
        with open(fd, "rb") as f:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise ops.Problem("That isn't an ordinary file, so it can't be edited.")
            if st.st_size > BIGGEST:
                raise ops.Problem("That file is too big to edit this way. The limit is 100 MB.")
            return f.read(BIGGEST + 1)

    def look(self):
        """Changes whenever the copy does."""
        try:
            st = os.stat(self.name, dir_fd=self.dir, follow_symlinks=False)
            return st.st_ino, st.st_mtime_ns, st.st_size
        except OSError:
            return None                             # an editor is in the middle of replacing it

    def read_copy(self):
        """Only a plain file that belongs to the person is read, never a link to something they couldn't read themselves."""
        fd = os.open(self.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=self.dir)
        with open(fd, "rb") as f:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != self.uid or st.st_nlink != 1 or st.st_size > BIGGEST:
                raise ops.Problem("The copy isn't an ordinary file any more, so it wasn't saved.")
            return f.read(BIGGEST + 1)

    def sync(self, force=False):
        """Saves the copy if it has changed. Returns "", "saved", or "changed" if the real file was changed by something else."""
        now = self.look()
        if now is None or now == self.stamp and not force:
            return ""
        data = self.read_copy()
        mark = hashlib.sha256(data).digest()
        self.stamp = now
        if mark == self.kept and not force:
            return ""
        try:
            if not force and hashlib.sha256(self.read_real()).digest() != self.kept:
                return "changed"
        except FileNotFoundError:
            pass                                    # it was deleted meanwhile, so it is made again
        self.write(data)
        self.kept = mark
        return "saved"

    def write(self, data):
        """Swaps in a finished file with the same owner and permissions, so a power cut can't leave half of one."""
        try:
            st = os.stat(self.real, dir_fd=self.home, follow_symlinks=False)
        except FileNotFoundError:
            st = None
        part = ops.PART + uuid.uuid4().hex
        at = f"/proc/self/fd/{self.home}/"
        try:
            with open(at + part, "xb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(data)
                if st:
                    os.fchown(f.fileno(), st.st_uid, st.st_gid)
                    for tag in os.listxattr(at + self.real):
                        try:
                            os.setxattr(f.fileno(), tag, os.getxattr(at + self.real, tag))
                        except OSError:
                            pass
                os.fchmod(f.fileno(), stat.S_IMODE(st.st_mode) if st else 0o644)
                f.flush()
                os.fsync(f.fileno())
            os.replace(part, self.real, src_dir_fd=self.home, dst_dir_fd=self.home)
        except OSError:
            try:
                os.unlink(part, dir_fd=self.home)
            except OSError:
                pass
            raise

    def remove(self):
        os.close(self.dir)
        os.close(self.home)
        shutil.rmtree(self.folder, ignore_errors=True)


def say(**words):
    try:
        print(json.dumps(words), flush=True)
    except OSError:
        pass                                        # the window has gone; the last save still has to happen


def edit(path, uid, gid):
    try:
        copy = Copy(path, uid, gid)
    except OSError as e:
        say(error=ops.explain(e, path))
        return 1
    say(ready=copy.copy)
    going, unsaved = True, False
    while going:
        force = False
        if select.select([0], [], [], .4)[0]:
            typed = os.read(0, 1000)
            going, force = bool(typed), b"force" in typed
        try:
            did = copy.sync(force)
            if did:
                say(**{did: True})
                unsaved = did == "changed"
        except OSError as e:
            unsaved = True
            say(error=ops.explain(e, path))
    if unsaved:
        say(left=copy.copy)                         # it couldn't be saved, so the person keeps their copy
    else:
        copy.remove()
    return 0


def first_line():
    """What the window sent. It comes from the person, so it only ever decides what is run as the person."""
    text = b""
    while not text.endswith(b"\n") and len(text) < 1_000_000:
        got = os.read(0, 1)
        if not got:
            break
        text += got
    said = json.loads(text)
    env = {k: v for k, v in said.get("env", {}).items() if isinstance(k, str) and isinstance(v, str) and "\0" not in k + v and "=" not in k and k}
    look = said.get("look", {})
    return env, look if isinstance(look, dict) else {}


def our_env(env, user):
    """The few things a window needs to reach the person's screen. Nothing that could load other code."""
    mine = {"HOME": "/root", "USER": "root", "LOGNAME": "root", "SHELL": "/bin/sh", "DBUS_SESSION_BUS_ADDRESS": "disabled:",
            "PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": tempfile.mkdtemp(prefix="smcexplorer-run-"),
            "PKEXEC_UID": str(user)}
    for name, form in (("LANG", r"[\w.@-]+"), ("TZ", r"[\w/+-]+"), ("DISPLAY", r"[\w.:-]+"), ("XDG_SESSION_TYPE", r"\w+"), ("QT_SCALE_FACTOR", r"[\d.]+"),
                       ("QT_SCREEN_SCALE_FACTORS", r"[\w.;=-]+"), ("QT_AUTO_SCREEN_SCALE_FACTOR", r"\d"), ("QT_FONT_DPI", r"\d+")):
        if re.fullmatch(form, env.get(name, "")):
            mine[name] = env[name]
    if os.path.isabs(env.get("XAUTHORITY", "")):
        mine["XAUTHORITY"] = env["XAUTHORITY"]
    screen = os.path.join(env.get("XDG_RUNTIME_DIR", ""), env.get("WAYLAND_DISPLAY", "") or "-")
    try:
        if os.path.isabs(screen) and stat.S_ISSOCK(os.lstat(screen).st_mode):
            mine["WAYLAND_DISPLAY"], mine["QT_QPA_PLATFORM"] = screen, "wayland;xcb"
    except OSError:
        pass
    return mine


def main():
    global active
    if os.geteuid() != 0 or len(sys.argv) != 3 or sys.argv[1] not in ("folder", "file") or not os.path.isabs(sys.argv[2]):
        sys.exit("SMC Explorer starts this by itself, from Open as root.")
    os.umask(0o022)
    kind, path, uid = sys.argv[1], sys.argv[2], int(os.environ["PKEXEC_UID"])
    who = pwd.getpwuid(uid)
    env, look = first_line()
    if kind == "file":
        sys.exit(edit(path, uid, who.pw_gid))
    os.environ.clear()
    os.environ.update(our_env(env, uid))
    env.update(HOME=who.pw_dir, USER=who.pw_name, LOGNAME=who.pw_name)
    person.update(user=uid, group=who.pw_gid, extra_groups=os.getgrouplist(who.pw_name, who.pw_gid), env=env)
    sent.update(env=env, look=look)
    active, core.HOME, core.STARTING = True, who.pw_dir, person
    os.chdir("/")
    from . import gui
    sys.argv = ["smcexplorer", path]
    try:
        gui.main()
    finally:
        shutil.rmtree(os.environ["XDG_RUNTIME_DIR"], ignore_errors=True)
