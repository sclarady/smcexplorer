# SPDX-License-Identifier: GPL-3.0-or-later
"""Everything that changes files on disk. No window code here, so it can be tested alone.

Rules this file keeps:
  * Nothing is ever overwritten. "Replace" puts the old file in the Trash first.
  * A copy is written under a temporary name and gets its real name only when complete.
  * A move to another drive deletes the original only after the copy has been checked.
  * Only the Trash functions at the end can delete for good, and only inside a Trash.
"""
import ctypes
import errno
import os
import re
import shutil
import stat
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, unquote

CHUNK = 1024 * 1024
PART = ".smc-part-"


class Problem(OSError):
    """A failure already worded for the person using the app."""

    def __str__(self):
        return self.args[0]


class Cancelled(Exception):
    pass


ROOT_HINT = ""          # the window adds how to do it as root, where that's possible


def explain(error, path=""):
    """An error in plain words."""
    if isinstance(error, Problem):
        return str(error)
    name = os.path.basename(str(path or getattr(error, "filename", "") or "")) or "this item"
    known = {
        errno.EACCES: f"You don't have permission to change or read “{name}”." + ROOT_HINT,
        errno.EPERM: f"The system doesn't allow that for “{name}”.",
        errno.ENOENT: f"“{name}” is no longer there.",
        errno.EEXIST: f"“{name}” already exists there.",
        errno.ENOSPC: "The drive is full.",
        errno.EDQUOT: "Your storage limit has been reached.",
        errno.EROFS: "That drive can only be read, not changed.",
        errno.ENAMETOOLONG: "That name is too long.",
        errno.EINVAL: f"This drive doesn't allow the name “{name}”.",
        errno.EFBIG: f"“{name}” is too big for this type of drive.",
        errno.EBUSY: f"“{name}” is in use.",
        errno.EIO: f"The drive had a problem reading or writing “{name}”.",
        errno.ENOTSUP: f"That drive can't store “{name}”, or doesn't allow this.",
        errno.ENOTCONN: "The connection to the other computer was lost.",
        errno.EHOSTDOWN: "The other computer isn't answering.",
        errno.ETIMEDOUT: "The other computer took too long to answer.",
        errno.ENODEV: "The drive is no longer connected.",
        errno.ENOTDIR: f"“{name}” is not a folder.",
    }
    return known.get(getattr(error, "errno", None), f"“{name}”: {getattr(error, 'strerror', None) or error}")


# ---------------------------------------------------------------- shared folders on the network

def gvfs_root():
    """Where Linux shows the network folders that are open."""
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "gvfs")


def share_of(path):
    """The top of the network folder that path is in, or ""."""
    root = gvfs_root() + "/"
    return root + path[len(root):].partition("/")[0] if path.startswith(root) and len(path) > len(root) else ""


def place_id(path):
    """The same for two paths only if things can be moved between them without copying.
    Linux says all network folders are one drive, so those are told apart by name."""
    return share_of(path) or os.lstat(path).st_dev


# ---------------------------------------------------------------- names and renaming

def _load_renameat2():
    try:
        call = ctypes.CDLL(None, use_errno=True).renameat2
        call.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        return call
    except (OSError, AttributeError):
        return None


_renameat2 = _load_renameat2()


def rename_new(src, dst):
    """Rename, refusing to replace anything already at dst."""
    if _renameat2:
        if _renameat2(-100, os.fsencode(src), -100, os.fsencode(dst), 1) == 0:
            return
        code = ctypes.get_errno()
        if code not in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP):
            raise OSError(code, os.strerror(code), str(dst if code == errno.EEXIST else src))
    # Some drives (older FAT and network ones) can't promise it, so look first.
    if os.path.lexists(dst):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(dst))
    os.rename(src, dst)


def split_name(name, folder=False):
    """("photo", ".jpg"). Folders and dot-files have no ending."""
    if folder:
        return name, ""
    for double in (".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst"):
        if name.lower().endswith(double) and len(name) > len(double):
            return name[:-len(double)], name[-len(double):]
    return os.path.splitext(name)


def free_name(folder, name, is_folder=False):
    """A path in folder that isn't taken: name, then "name (2)", "name (3)"…"""
    path = os.path.join(folder, name)
    stem, ending = split_name(name, is_folder)
    number = 2
    while os.path.lexists(path):
        path = os.path.join(folder, f"{stem} ({number}){ending}")
        number += 1
    return path


def check_name(name):
    if not name.strip() or name in (".", ".."):
        raise Problem("Please type a name.")
    if "/" in name or "\0" in name:
        raise Problem("A name can't contain a slash ( / ).")
    if len(os.fsencode(name)) > 255:
        raise Problem("That name is too long.")


def is_real_dir(path):
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def inside(path, folder):
    """True if path is folder or somewhere below it."""
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def protect(path):
    """Refuse to move, rename or trash the places everything else depends on."""
    full = os.path.abspath(path)
    if os.path.islink(full):
        return
    home = os.path.realpath(os.path.expanduser("~"))
    real = os.path.realpath(full)
    if real == "/" or inside(home, real) or os.path.dirname(real) == "/" or os.path.ismount(real) \
            or share_of(real) == real:
        raise Problem(f"“{os.path.basename(real) or 'Linux System'}” is needed by the system, so it can't be moved, "
                      "renamed or deleted.")


def rename(path, name):
    """Returns (new path, undo steps)."""
    check_name(name)
    protect(path)
    new = os.path.join(os.path.dirname(path), name)
    if new == path:
        return path, []
    _rename_free(path, new)
    return new, [("move", new, path)]


def _rename_free(path, new):
    name = os.path.basename(new)
    try:
        rename_new(path, new)
    except FileExistsError:
        # On USB sticks "photo" and "Photo" are the same file, so changing only capitals looks like a clash.
        if name.lower() == os.path.basename(path).lower() and os.path.samefile(path, new) \
                and name not in os.listdir(os.path.dirname(path)):
            os.rename(path, new)
        else:
            raise Problem(f"“{name}” already exists here.") from None


def new_names(items, how, a="", b="", start=1, zeros=False, any_case=False):
    """New names for items, a list of (name, is a folder), in order. Endings such as .jpg are kept.

    how: "number" (a, then a number), "replace" (a becomes b) or "add" (a in front, b behind)."""
    out, wide = [], len(str(start + len(items) - 1)) if zeros else 1
    for n, (name, folder) in enumerate(items, start):
        stem, end = split_name(name, folder)
        if how == "number":
            stem = f"{a.strip()} {n:0{wide}}".strip()
        elif how == "replace" and a:
            stem = re.sub(re.escape(a), lambda _: b, stem, flags=re.I if any_case else 0)
        elif how == "add":
            stem = a + stem + b
        out.append(stem + end)
    return out


def names_trouble(paths, names):
    """{position: what is wrong} for a set of new names, before anything is changed."""
    bad, seen = {}, {}
    old = set(paths)
    for i, (path, name) in enumerate(zip(paths, names)):
        new = os.path.join(os.path.dirname(path), name)
        try:
            check_name(name)
            if name != name.strip():
                raise Problem("A name can't start or end with a space.")
        except Problem as e:
            bad[i] = str(e)
            continue
        if new in seen:
            bad[i] = bad[seen[new]] = "Two items would get this name."
        elif new != path and new not in old and os.path.lexists(new) and not (new.lower() == path.lower() and os.path.samefile(path, new)):
            bad[i] = "Something else here has this name."
        seen.setdefault(new, i)
    return bad


def rename_many(job, paths, names):
    """Gives every item its new name, or changes nothing. Names can be swapped around among the items."""
    trouble = names_trouble(paths, names)
    if trouble:
        i = min(trouble)
        raise Problem(f"“{names[i]}”: {trouble[i]}")
    left = {p: os.path.join(os.path.dirname(p), n) for p, n in zip(paths, names) if n != os.path.basename(p)}
    for path in left:
        protect(path)
    done, job.total = [], len(left)

    def move(now, new):
        _rename_free(now, new)
        done.append(("move", new, now))
    try:
        while left:
            job._check()
            ready = [p for p, new in left.items() if new not in left or new == p]
            if not ready:                               # they are waiting for each other, so one steps aside
                path = next(iter(left))
                aside = os.path.join(os.path.dirname(path), PART + uuid.uuid4().hex)
                move(path, aside)
                left[aside] = left.pop(path)
                continue
            for path in ready:
                move(path, left.pop(path))
                job._tick(1, os.path.basename(path))
    except (OSError, Cancelled):
        for _, new, old in reversed(done):
            rename_new(new, old)
        raise
    job.made += [os.path.join(os.path.dirname(p), n) for p, n in zip(paths, names)]
    job.undo += done


def new_folder(folder, name="New folder"):
    check_name(name)
    path = free_name(folder, name, True)
    os.mkdir(path)
    return path, [("trash", path)]


def new_file(folder, name, content=b""):
    check_name(name)
    path = free_name(folder, name)
    with open(path, "xb") as f:
        f.write(content)
    return path, [("trash", path)]


# ---------------------------------------------------------------- copy and move

def _force_remove(path):
    """Remove our own unfinished copy, including any read-only folders in it."""
    if is_real_dir(path):
        for root, folders, _ in os.walk(path):
            for each in [root] + [os.path.join(root, f) for f in folders]:
                if not os.path.islink(each):
                    try:
                        os.chmod(each, 0o700)
                    except OSError:
                        pass
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            os.unlink(path)
        except OSError:
            pass


def _flush(path):
    """Wait until the drive has really stored what was written."""
    fd = os.open(path, os.O_RDONLY)
    try:
        try:
            if ctypes.CDLL(None, use_errno=True).syncfs(fd) == 0:
                return
        except (OSError, AttributeError):
            pass
        os.sync()
    finally:
        os.close(fd)


@dataclass
class Job:
    """One copy, move, trash or undo. Set .cancelled from another thread to stop it."""
    ask: object = None          # ask(source, existing, both_folders) -> "replace" | "both" | "skip" | "cancel"
    progress: object = None     # progress(bytes done, bytes in total, name)
    cancelled: bool = False
    errors: list = field(default_factory=list)
    undo: list = field(default_factory=list)
    made: list = field(default_factory=list)
    done: int = 0
    total: int = 0
    skipped: int = 0
    seen: dict = field(default_factory=dict)    # each copied file's size and time when it was read

    # ---- reporting
    def _check(self):
        if self.cancelled:
            raise Cancelled

    def _tick(self, amount, name):
        self.done += amount
        if self.progress:
            self.progress(self.done, self.total, name)

    def _fail(self, error, path):
        self.errors.append(explain(error, path))

    # ---- measuring
    def _measure(self, path):
        size = 0
        st = os.lstat(path)
        if not stat.S_ISDIR(st.st_mode):
            return st.st_size if stat.S_ISREG(st.st_mode) else 0
        for root, _, files in os.walk(path):
            self._check()
            for name in files:
                try:
                    each = os.lstat(os.path.join(root, name))
                    size += each.st_size if stat.S_ISREG(each.st_mode) else 0
                except OSError:
                    pass
        return size

    # ---- the public entry point
    def transfer(self, sources, dest, move=False):
        """Copy or move sources into the folder dest."""
        if not os.path.isdir(dest):
            raise Problem("That folder is no longer there.")
        sources = [os.path.abspath(s) for s in dict.fromkeys(sources)]
        sources = [s for s in sources if not any(s != o and s.startswith(o + "/") for o in sources)]
        try:
            here, crossed = place_id(os.path.realpath(dest)), False
            for src in sources:
                try:
                    if not (move and place_id(src) == here):
                        self.total += self._measure(src)
                except OSError:
                    pass                    # reported when its turn comes
            if self.total and self.total > shutil.disk_usage(dest).free:
                raise Problem("There isn't enough free space on that drive. Nothing was copied or moved.")
            for src in sources:
                try:
                    if move:
                        protect(src)
                    crossed |= self._dev(src) != here
                    made = self._one(src, os.path.join(dest, os.path.basename(src)), move)
                    if made:
                        self.made.append(made)
                except OSError as e:
                    self._fail(e, src)
            if not move and crossed:
                _flush(dest)                # so a USB drive is up to date when this says it's finished
        except Cancelled:
            pass
        return self

    @staticmethod
    def _dev(path):
        try:
            return place_id(path)
        except OSError:
            return -1

    def _one(self, src, dst, move):
        """Put src at dst. Returns the path it ended up at, or None if it was skipped."""
        self._check()
        folder = stat.S_ISDIR(os.lstat(src).st_mode)
        parent, name = os.path.split(dst)
        if folder and inside(parent, src):
            raise Problem(f"“{os.path.basename(src)}” can't be put inside itself.")
        same_place = os.path.realpath(os.path.dirname(src)) == os.path.realpath(parent)
        if same_place and move:
            return None
        replace = False
        if os.path.lexists(dst):
            both = folder and is_real_dir(dst)
            if same_place:
                answer = "both"
            elif os.path.samestat(os.lstat(src), os.lstat(dst)):
                raise Problem(f"“{name}” is the same item in both places.")
            else:
                answer = self.ask(src, dst, both) if self.ask else "both"
            if answer == "cancel":
                raise Cancelled
            if answer == "skip":
                self.skipped += 1
                return None
            if answer == "both":
                dst = free_name(parent, name, folder)
            elif both:
                return self._merge(src, dst, move)
            else:
                protect(dst)
                replace = True
        if move and self._dev(src) == self._dev(os.path.realpath(parent)):
            try:
                self._place(src, dst, replace)
                self.undo.append(("move", dst, src))
                self._tick(0, name)
                return dst
            except OSError as e:
                if e.errno != errno.EXDEV:
                    raise
        temp = os.path.join(parent, PART + uuid.uuid4().hex)
        problems = len(self.errors)
        try:
            self._copy(src, temp)
            clean = len(self.errors) == problems
            if move and clean:
                _flush(parent)
                self._verify(src, temp)
            self._place(temp, dst, replace)
        except BaseException:
            _force_remove(temp)
            raise
        if not move:
            self.undo.append(("trash", dst))
            return dst
        if not clean:
            self.undo.append(("trash", dst))
            self.errors.append(f"Some of “{name}” couldn't be copied, so the original was left where it was.")
            return dst
        try:
            shutil.rmtree(src) if folder else os.unlink(src)
            self.undo.append(("move", dst, src))
        except OSError:
            self.undo.append(("trash", dst))
            self.errors.append(f"“{name}” was copied, but the original couldn't be fully removed.")
        return dst

    def _place(self, src, dst, replace):
        """Give src its final name. The file it replaces goes to the Trash, and comes back if this fails."""
        old = None
        if replace:
            old = trash(dst)
        try:
            rename_new(src, dst)
        except OSError:
            if old:
                restore(old)
            raise
        if old:
            self.undo.append(("restore", old))

    def _merge(self, src, dst, move):
        for name in sorted(os.listdir(src)):
            try:
                self._one(os.path.join(src, name), os.path.join(dst, name), move)
            except OSError as e:
                self._fail(e, os.path.join(src, name))
        if move and not os.listdir(src):
            os.rmdir(src)
            self.undo.append(("mkdir", src))
        return dst

    def _copy(self, src, dst):
        self._check()
        st = os.lstat(src)
        if stat.S_ISLNK(st.st_mode):
            os.symlink(os.readlink(src), dst)
        elif stat.S_ISREG(st.st_mode):
            self._copy_file(src, dst)
        elif stat.S_ISDIR(st.st_mode):
            names = sorted(os.listdir(src))
            os.mkdir(dst, 0o700)
            for name in names:
                try:
                    self._copy(os.path.join(src, name), os.path.join(dst, name))
                except OSError as e:
                    if e.errno in (errno.ENOSPC, errno.EDQUOT, errno.EROFS, errno.ENODEV):
                        raise
                    self._fail(e, os.path.join(src, name))
        else:
            raise Problem(f"“{os.path.basename(src)}” is a special system file and can't be copied.")
        try:
            shutil.copystat(src, dst, follow_symlinks=False)
        except OSError:
            pass                            # USB sticks can't store Linux permissions

    def _copy_file(self, src, dst):
        name = os.path.basename(src)
        try:
            with open(src, "rb") as a, open(dst, "xb") as b:
                before = os.fstat(a.fileno())
                holes = before.st_blocks * 512 < before.st_size and not share_of(dst)  # keep disk images from growing
                while True:
                    self._check()
                    data = a.read(CHUNK)
                    if not data:
                        break
                    if holes and not data.strip(b"\0"):
                        b.seek(len(data), 1)
                    else:
                        b.write(data)
                    self._tick(len(data), name)
                    if b.tell() > before.st_size:
                        break                       # still being written to: caught just below
                if holes:
                    b.truncate()
                after = os.fstat(a.fileno())
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    raise Problem(f"“{name}” changed while it was being copied. Please try it again.")
                self.seen[src] = before.st_size, before.st_mtime_ns
        except BaseException:
            if os.path.lexists(dst):
                os.unlink(dst)
            raise

    def _verify(self, src, dst):
        """Before an original is removed: the copy must have every item at the same size, and
        no original may have changed since it was read."""
        self._check()
        a, b = os.lstat(src), os.lstat(dst)
        name = os.path.basename(src)
        same = stat.S_IFMT(a.st_mode) == stat.S_IFMT(b.st_mode)
        if same and stat.S_ISREG(a.st_mode):
            same = a.st_size == b.st_size and self.seen.get(src) == (a.st_size, a.st_mtime_ns)
        elif same and stat.S_ISLNK(a.st_mode):
            same = os.readlink(src) == os.readlink(dst)
        elif same:
            names = os.listdir(src)
            same = sorted(names) == sorted(os.listdir(dst))
            if same:
                for each in names:
                    self._verify(os.path.join(src, each), os.path.join(dst, each))
        if not same:
            raise Problem(f"The copy of “{name}” didn't match, so the original was left where it was.")

    # ---- trash and undo
    def trash_all(self, paths):
        for path in paths:
            try:
                self._check()
                protect(path)
                self._tick(0, os.path.basename(path))
                self.undo.append(("restore", trash(path)))
            except Cancelled:
                break
            except OSError as e:
                self._fail(e, path)
        return self

    def restore_all(self, items):
        for item in items:
            try:
                path = restore(item)
                self.made.append(path)
                self.undo.append(("trash", path))
            except OSError as e:
                self._fail(e, item.original)
        return self

    def run_undo(self, steps):
        """Take back earlier steps, newest first. Copies being undone go to the Trash."""
        for step in reversed(steps):
            try:
                self._check()
                if step[0] == "trash":
                    if os.path.lexists(step[1]):
                        trash(step[1])
                elif step[0] == "restore":
                    self.made.append(restore(step[1]))
                elif step[0] == "mkdir":
                    os.makedirs(step[1], exist_ok=True)
                elif step[0] == "mode":
                    os.chmod(step[1], step[2])
                elif step[0] == "move":
                    now, was = step[1], step[2]
                    os.makedirs(os.path.dirname(was), exist_ok=True)
                    if os.path.lexists(was):
                        raise Problem(f"“{os.path.basename(was)}” couldn't go back, because something else has that "
                                      "name now.")
                    if self._dev(now) != self._dev(os.path.dirname(was)):
                        self.total += self._measure(now)
                    self.made.append(self._one(now, was, True) or self._back(now, was))
            except Cancelled:
                break
            except OSError as e:
                self._fail(e, step[1] if isinstance(step[1], str) else step[1].original)
        return self

    @staticmethod
    def _back(now, was):
        """Undo of a rename: same folder, different name."""
        rename_new(now, was)
        return was


# ---------------------------------------------------------------- the Trash (freedesktop.org standard, shared with Dolphin)

@dataclass(frozen=True)
class TrashItem:
    file: str
    info: str
    original: str
    deleted: float

    @property
    def name(self):
        return os.path.basename(self.original)


def home_trash():
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "Trash")


def mount_of(path):
    path = os.path.realpath(path)
    if share_of(path):
        return share_of(path)
    while not os.path.ismount(path):
        path = os.path.dirname(path)
    return path


def drive_trash(top, create=False):
    """The Trash folder on another drive, or None."""
    uid = os.getuid()
    shared = os.path.join(top, ".Trash")
    try:
        st = os.lstat(shared)
        if stat.S_ISDIR(st.st_mode) and st.st_mode & stat.S_ISVTX:
            path = os.path.join(shared, str(uid))
            if create:
                os.makedirs(path, 0o700, exist_ok=True)
            if is_real_dir(path):
                return path
    except OSError:
        pass
    path = os.path.join(top, f".Trash-{uid}")
    if create and not os.path.lexists(path):
        os.mkdir(path, 0o700)
    return path if is_real_dir(path) else None


def _put(path, can, stored):
    files, infos = os.path.join(can, "files"), os.path.join(can, "info")
    os.makedirs(files, 0o700, exist_ok=True)
    os.makedirs(infos, 0o700, exist_ok=True)
    stem, ending = split_name(os.path.basename(path), is_real_dir(path))
    if len(os.fsencode(stem + ending)) > 225:           # room for " (2)" and ".trashinfo"
        ending = ending if len(os.fsencode(ending)) < 40 else ""
        while len(os.fsencode(stem + ending)) > 225:
            stem = stem[:-1]
    now, number = time.time(), 1
    while True:
        name = stem + (f" ({number})" if number > 1 else "") + ending
        info, file = os.path.join(infos, name + ".trashinfo"), os.path.join(files, name)
        number += 1
        if os.path.lexists(file):
            continue
        try:
            fd = os.open(info, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        with os.fdopen(fd, "w") as f:
            f.write(f"[Trash Info]\nPath={quote(os.fsencode(stored))}\n"
                    f"DeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(now))}\n")
        try:
            rename_new(path, file)
        except FileExistsError:
            os.unlink(info)
            continue
        except OSError:
            os.unlink(info)
            raise
        return TrashItem(file, info, path, now)


def trash(path):
    """Move path to the Trash. Raises if it can't; it never deletes instead."""
    path = os.path.join(os.path.realpath(os.path.dirname(os.path.abspath(path))), os.path.basename(path))
    os.lstat(path)
    if any(inside(os.path.dirname(path), can) for can in all_trashes()):
        raise Problem("That is already in the Trash.")
    try:
        return _put(path, home_trash(), path)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    top = mount_of(os.path.dirname(path))
    try:
        can = drive_trash(top, create=True)
        if not can:
            raise PermissionError(errno.EACCES, "")
        return _put(path, can, os.path.relpath(path, top))
    except OSError as e:
        if e.errno in (errno.EACCES, errno.EPERM, errno.EROFS, errno.EXDEV):
            raise Problem(f"“{os.path.basename(path)}” wasn't deleted, because this drive has no Trash that can be "
                          "used.") from None
        raise


def restore(item):
    """Put a trashed item back. If its old name is taken it gets a number."""
    folder = os.path.dirname(item.original)
    os.makedirs(folder, exist_ok=True)
    path = free_name(folder, item.name, is_real_dir(item.file))
    rename_new(item.file, path)
    try:
        os.unlink(item.info)
    except OSError:
        pass
    return path


def all_trashes(tops=()):
    cans = [home_trash()]
    for top in tops:
        can = drive_trash(top)
        if can:
            cans.append(can)
    return cans


def list_trash(tops=()):
    """Every item in the Trash, here and on the drives mounted at tops."""
    found = []
    for can in all_trashes(tops):
        infos = os.path.join(can, "info")
        try:
            names = os.listdir(infos)
        except OSError:
            continue
        for name in names:
            if not name.endswith(".trashinfo"):
                continue
            info, file = os.path.join(infos, name), os.path.join(can, "files", name[:-10])
            try:
                values = dict(line.split("=", 1) for line in Path(info).read_text(errors="replace").splitlines()
                              if "=" in line)
                original = os.fsdecode(unquote(values["Path"], errors="surrogateescape"))
                if not os.path.lexists(file):
                    continue
            except (OSError, KeyError, ValueError):
                continue
            if not os.path.isabs(original):
                original = os.path.normpath(os.path.join(mount_of(can), original))
            try:
                when = time.mktime(time.strptime(values.get("DeletionDate", "")[:19], "%Y-%m-%dT%H:%M:%S"))
            except ValueError:
                when = 0
            found.append(TrashItem(file, info, original, when))
    return found


def delete_for_good(item):
    """The only permanent delete in the app. It works only on an item inside a Trash."""
    folder = os.path.dirname(item.file)
    can = os.path.dirname(folder)
    if os.path.basename(folder) != "files" or not (
            can == home_trash() or os.path.basename(can) == f".Trash-{os.getuid()}"
            or os.path.basename(os.path.dirname(can)) == ".Trash") or os.path.dirname(item.info) != can + "/info":
        raise Problem("That isn't in the Trash.")
    if is_real_dir(item.file):
        if os.path.ismount(item.file):
            raise Problem("A drive can't be deleted.")
        for root, folders, _ in os.walk(item.file):     # folders marked read-only would otherwise stay behind
            for each in folders:
                full = os.path.join(root, each)
                if not os.path.islink(full) and not os.access(full, os.W_OK | os.X_OK):
                    os.chmod(full, 0o700)
        if not os.access(item.file, os.W_OK | os.X_OK):
            os.chmod(item.file, 0o700)
        shutil.rmtree(item.file)
    else:
        os.unlink(item.file)
    os.unlink(item.info)
