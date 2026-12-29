# SPDX-License-Identifier: GPL-3.0-or-later
"""Making ZIP files and extracting archives. No window code here.

An archive is unpacked into a hidden temporary folder, checked, and only then given its real name. If it is damaged or
the person stops it, the temporary folder is removed and nothing else has changed.
"""
import bz2
import errno
import gzip
import lzma
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import threading
import time
import uuid
import zipfile
import zlib

from . import ops
from .ops import CHUNK, PART, Problem

TARS = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tbz", ".tar.xz", ".txz")
SINGLE = {".gz": gzip.open, ".bz2": bz2.open, ".xz": lzma.open}
SEVEN = (".7z",)
LIBARCHIVE = (".rar", ".iso", ".cab", ".tar.zst", ".tzst")
ALL = tuple(sorted((".zip", *TARS, *SEVEN, *LIBARCHIVE, *SINGLE), key=len, reverse=True))
PACKED = set("jpg jpeg png gif webp heic mp3 m4a ogg opus flac aac mp4 mkv mov avi webm m4v zip 7z rar gz xz bz2 zst tgz docx "
             "xlsx pptx odt ods odp epub deb rpm apk jar appimage".split())     # already small, so only stored
DAMAGED = (zipfile.BadZipFile, tarfile.TarError, zlib.error, lzma.LZMAError, EOFError, gzip.BadGzipFile, NotImplementedError)


class NeedPassword(Exception):
    """The archive is locked. .wrong is True if a password was given and didn't work."""

    def __init__(self, wrong=False):
        self.wrong = wrong


def ending(name):
    low = name.lower()
    return next((e for e in ALL if low.endswith(e) and len(low) > len(e)), "")


# ---------------------------------------------------------------- extracting

def extract(job, path, dest, password=""):
    """Unpack path into the folder dest. One thing inside is put there directly; several go in a new folder."""
    if not os.path.isdir(dest):
        raise Problem("That folder is no longer there.")
    kind, name = ending(path), os.path.basename(path)
    if not kind:
        raise Problem(f"“{name}” isn't a type of archive that can be extracted here.")
    temp = os.path.join(dest, PART + uuid.uuid4().hex)
    try:
        os.mkdir(temp, 0o700)
        try:
            if kind == ".zip":
                _zip(job, path, temp, password)
            elif kind in TARS and hasattr(tarfile, "data_filter"):
                _tar(job, path, temp)
            elif kind in SINGLE:
                _single(job, path, temp, name[:-len(kind)], SINGLE[kind])
            elif kind in SEVEN or kind == ".rar" and _locked(job, path):
                _seven(job, path, temp, password)
            else:
                _libarchive(job, path, temp)
        except DAMAGED:
            raise Problem(f"“{name}” is damaged or incomplete, so nothing was extracted.") from None
        job._check()
        _tidy(job, temp)
        inside = os.listdir(temp)
        if not inside:
            raise Problem(f"There was nothing to extract in “{name}”.")
        if len(inside) == 1:
            made = _put(os.path.join(temp, inside[0]), dest, inside[0])
            os.rmdir(temp)
        else:
            mask = os.umask(0)
            os.umask(mask)
            _allow(temp, 0o777 & ~mask)
            made = _put(temp, dest, name[:-len(kind)])
    except BaseException:
        ops._force_remove(temp)
        raise
    job.made.append(made)
    job.undo.append(("trash", made))
    return made


def _allow(path, mode):
    try:
        os.chmod(path, mode)
    except OSError:
        pass                                    # network folders and USB sticks don't keep Linux permissions


def _put(item, dest, name):
    while True:
        path = ops.free_name(dest, name, ops.is_real_dir(item))
        try:
            ops.rename_new(item, path)
            return path
        except FileExistsError:
            continue


def _room(job, temp, size):
    job.total += size
    if size > shutil.disk_usage(temp).free:
        raise Problem("There isn't enough free space to extract that. Nothing was extracted.")


def _pour(job, source, target, name):
    while True:
        job._check()
        data = source.read(CHUNK)
        if not data:
            return
        target.write(data)
        job._tick(len(data), name)


def _zip(job, path, temp, password):
    with zipfile.ZipFile(path) as z:
        items = z.infolist()
        if any(i.flag_bits & 1 for i in items) or any(i.compress_type not in (0, 8, 12, 14) for i in items):
            return _seven(job, path, temp, password)        # locked, or packed in a newer way
        _room(job, temp, sum(i.file_size for i in items))
        links, times = [], []
        for i in items:
            job._check()
            name = i.filename
            if not i.flag_bits & 0x800:                     # many programs forget to say that a name is UTF-8
                try:
                    name = name.encode("cp437").decode("utf-8")
                except UnicodeError:
                    pass
            folder = i.is_dir() or name.endswith("\\")
            if i.create_system == 0:
                name = name.replace("\\", "/")
            parts = [p for p in name.split("/") if p not in ("", ".", "..")]
            if not parts or parts[0] == "__MACOSX":
                continue
            target = os.path.join(temp, *parts)
            mode = i.external_attr >> 16
            try:
                os.makedirs(target if folder else os.path.dirname(target), exist_ok=True)
                if folder:
                    times.append((target, i.date_time))
                    continue
                if stat.S_ISLNK(mode) and i.file_size < 4096:
                    links.append((z.read(i), target))       # made last, so nothing can be written through one
                    continue
                target = ops.free_name(os.path.dirname(target), os.path.basename(target))
                with z.open(i) as source, open(target, "xb") as out:
                    _pour(job, source, out, parts[-1])
                if mode & 0o100:
                    _allow(target, os.stat(target).st_mode | 0o111 & (os.stat(target).st_mode >> 2))
                times.append((target, i.date_time))
            except OSError as e:
                _give_up_if_full(e)
                job._fail(e, parts[-1])
        for to, target in links:
            try:
                os.symlink(to, target)
            except (OSError, ValueError):
                job.errors.append(f"The link “{os.path.basename(target)}” couldn't be made.")
        for target, when in reversed(times):
            try:
                stamp = time.mktime((*when, 0, 0, -1))
                os.utime(target, (stamp, stamp))
            except (OSError, ValueError, OverflowError):
                pass


def _give_up_if_full(e):
    if e.errno in (errno.ENOSPC, errno.EDQUOT, errno.EROFS, errno.ENODEV, errno.EIO):
        raise e


class _Counted:
    """The archive file itself, reporting how far it has been read and stopping when asked."""

    def __init__(self, job, file, name):
        self.job, self.file, self.name = job, file, name

    def read(self, size=-1):
        self.job._check()
        data = self.file.read(size)
        self.job._tick(len(data), self.name)
        return data


def _tar(job, path, temp):
    job.total += os.path.getsize(path)
    with open(path, "rb") as f:
        with tarfile.open(fileobj=_Counted(job, f, os.path.basename(path)), mode="r|*") as t:
            for member in t:
                job._check()
                try:
                    t.extract(member, temp, filter="data")
                except tarfile.FilterError:                 # tries to reach outside its folder, or is a device
                    job.errors.append(f"“{os.path.basename(member.name) or member.name}” was skipped, because it isn't safe "
                                      "to extract.")
                except OSError as e:
                    _give_up_if_full(e)
                    job._fail(e, member.name)


def _single(job, path, temp, name, opener):
    """A lone compressed file, such as notes.txt.gz."""
    with opener(path, "rb") as source:
        try:
            with open(os.path.join(temp, name), "xb") as out:
                _pour(job, source, out, name)
        except OSError as e:
            if e.errno is None:                             # bz2 reports damage this way
                raise EOFError from None
            raise


def _run(job, command, typed="", watch=None):
    """Run a helper program. Returns (worked, what it said). The password goes in where other programs can't see it."""
    try:
        with tempfile.TemporaryFile() as said:
            p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=said, stderr=said,
                                 env={**os.environ, "LC_ALL": "C.UTF-8"})

            def feed():
                try:
                    p.stdin.write(typed.encode() + b"\n")
                    p.stdin.close()
                except OSError:
                    pass
            threading.Thread(target=feed, daemon=True).start()
            try:
                while p.poll() is None:
                    job._check()
                    if watch:
                        size = os.fstat(said.fileno()).st_size
                        watch(os.pread(said.fileno(), 400, max(0, size - 400)))
                    time.sleep(.05)
            finally:
                if p.poll() is None:
                    p.kill()
                p.wait()
            said.seek(0)
            return p.returncode == 0, said.read(200_000).decode("utf-8", "replace")
    except FileNotFoundError:
        package = {"7z": "7zip", "bsdtar": "libarchive-tools"}[command[0]]
        raise Problem(f"This needs the “{package}” package, which isn't installed.") from None


def _outside(job, path, temp, worked, said, password):
    name, low = os.path.basename(path), said.lower()
    if worked:
        return
    if "no space left" in low or "not enough space" in low or "disk full" in low:
        raise Problem("The drive is full, so nothing was extracted.")
    if "wrong password" in low or password and "e_invalidarg" in low:
        raise NeedPassword(bool(password))
    if "encrypt" in low or "passphrase" in low or "unsupported method" in low:
        raise Problem(f"“{name}” is protected with a password. Opening this type needs the “7zip-rar” package, which isn't "
                      "installed.")
    raise Problem(f"“{name}” is damaged or incomplete, so nothing was extracted.")


def _seven(job, path, temp, password):
    job._tick(0, os.path.basename(path))
    done = _run(job, ["7z", "x", "-y", "-bd", "-o" + temp, "--", os.path.abspath(path)], password)
    _outside(job, path, temp, *done, password)


def _locked(job, path):
    """Whether a RAR needs a password. bsdtar can't tell, so 7-Zip is asked."""
    try:
        _, said = _run(job, ["7z", "l", "-slt", "--", os.path.abspath(path)])
    except Problem:
        return False
    return "Encrypted = +" in said or "encrypted archive" in said


def _libarchive(job, path, temp):
    job._tick(0, os.path.basename(path))
    done = _run(job, ["bsdtar", "-x", "--no-same-owner", "-f", os.path.abspath(path), "-C", temp])
    _outside(job, path, temp, *done, "")


def _tidy(job, temp):
    """Make everything usable by its new owner, and drop links that point outside the archive's own folder."""
    real = os.path.realpath(temp)
    for root, folders, files in os.walk(temp):
        for name in folders + files:
            path = os.path.join(root, name)
            st = os.lstat(path)
            if stat.S_ISLNK(st.st_mode):
                to = os.readlink(path)
                if os.path.isabs(to) or not ops.inside(os.path.join(root, to), real):
                    os.unlink(path)
                    job.errors.append(f"The link “{name}” was skipped, because it points outside the archive.")
            elif stat.S_ISDIR(st.st_mode):
                if st.st_mode & 0o700 != 0o700:
                    _allow(path, stat.S_IMODE(st.st_mode) | 0o700)
            elif stat.S_ISREG(st.st_mode):
                if st.st_mode & 0o600 != 0o600 or st.st_mode & 0o6000:
                    _allow(path, stat.S_IMODE(st.st_mode) & 0o777 | 0o600)
            else:
                os.unlink(path)


# ---------------------------------------------------------------- making a ZIP

def compress(job, sources, dest, name):
    """Make name (a .zip) in dest from sources. The originals are only read."""
    ops.check_name(name)
    sources = [s for s in dict.fromkeys(map(os.path.abspath, sources))]
    temp = os.path.join(dest, PART + uuid.uuid4().hex)
    try:
        for s in sources:
            if os.path.lexists(s):
                job.total += job._measure(s)
        with zipfile.ZipFile(temp, "x", zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:
            used, count = set(), 0
            for s in sources:
                base = os.path.basename(s)
                stem, end = ops.split_name(base, ops.is_real_dir(s))
                n = 2
                while base in used:                         # from a search, two items can share a name
                    base, n = f"{stem} ({n}){end}", n + 1
                used.add(base)
                count += _add(job, z, s, base)
        if not count:
            raise Problem(job.errors.pop() if job.errors else "There was nothing to compress.")
        made = _put(temp, dest, name)
    except BaseException:
        ops._force_remove(temp)
        raise
    job.made.append(made)
    job.undo.append(("trash", made))
    return made


def password_trouble(password):
    """Why a password can't be used for a ZIP, or ""."""
    if not all(" " <= c <= "~" for c in password):
        return "Use only plain letters, numbers and symbols. ZIP files can't use others, such as é or emoji."
    return "Use 99 characters or fewer." if len(password) > 99 else ""


def compress_locked(job, sources, dest, name, password, older=False):
    """Like compress, but nothing inside can be opened without the password. The names can still be seen.

    older: a much weaker lock, the only one that Windows can open without another program."""
    ops.check_name(name)
    if not password or password_trouble(password):
        raise Problem(password_trouble(password) or "Type a password.")
    sources = [s for s in dict.fromkeys(map(os.path.abspath, sources)) if os.path.lexists(s)]
    if not sources:
        raise Problem("There was nothing to compress.")
    if len({os.path.basename(s) for s in sources}) < len(sources):
        raise Problem("Two of those have the same name. Put them in separate ZIP files, or rename one.")
    temp = os.path.join(dest, PART + uuid.uuid4().hex)
    done = [0]
    try:
        os.mkdir(temp, 0o700)
        for s in sources:
            job.total += job._measure(s)

        def watch(tail):
            found = re.findall(rb"(\d+)%", tail)
            now = min(100, int(found[-1])) * job.total // 100 if found else 0
            if now > done[0]:
                job._tick(now - done[0], name)
                done[0] = now
        file = os.path.join(temp, "new.zip")
        worked, said = _run(job, ["7z", "a", "-tzip", "-p", "-mem=" + ("ZipCrypto" if older else "AES256"), "-spd", "-snl", "-bsp1",
                                  file, "--", *sources], f"{password}\n{password}", watch)
        if not worked:
            low = said.lower()
            if "no space left" in low or "disk full" in low:
                raise Problem("The drive is full, so the ZIP wasn't made.")
            missed = re.findall(r"^(/.+) : errno=\d+ : (.+)$", said, re.M)
            if not missed or not os.path.exists(file):
                raise Problem("The ZIP couldn't be made.")
            job.errors += [f"“{os.path.basename(path)}” was left out: {why}." for path, why in dict.fromkeys(missed)]
        job._tick(job.total - done[0], name)
        with zipfile.ZipFile(file) as z:                    # never say it's locked without looking
            inside = z.infolist()
            if not inside:
                raise Problem(job.errors.pop() if job.errors else "There was nothing to compress.")
            if any(not i.flag_bits & 1 and i.file_size for i in inside):
                raise Problem("The password couldn't be added, so the ZIP wasn't made.")
        made = _put(file, dest, name)
        os.rmdir(temp)
    except BaseException:
        ops._force_remove(temp)
        raise
    job.made.append(made)
    job.undo.append(("trash", made))
    return made


def _add(job, z, path, inside):
    """Returns how many items were added."""
    job._check()
    try:
        st = os.lstat(path)
        info = zipfile.ZipInfo(inside.encode("utf-8", "surrogateescape").decode("utf-8", "replace"),
                               max((1980, 1, 1, 0, 0, 0), time.localtime(st.st_mtime)[:6]))
        info.create_system = 3
        info.external_attr = (st.st_mode & 0xFFFF) << 16
        if stat.S_ISLNK(st.st_mode):
            z.writestr(info, os.fsencode(os.readlink(path)))
            return 1
        if stat.S_ISDIR(st.st_mode):
            names = sorted(os.listdir(path))
            info.filename += "/"
            info.external_attr |= 0x10
            z.writestr(info, b"")
            return 1 + sum(_add(job, z, os.path.join(path, n), f"{inside}/{n}") for n in names)
        if not stat.S_ISREG(st.st_mode):
            raise Problem(f"“{os.path.basename(path)}” is a special system file and was left out.")
        if os.path.splitext(path)[1].lower().lstrip(".") not in PACKED:
            info.compress_type = zipfile.ZIP_DEFLATED
        source = open(path, "rb")
    except OSError as e:
        job._fail(e, path)
        return 0
    with source:
        left = st.st_size
        info.file_size = left
        with z.open(info, "w", force_zip64=left > 2_000_000_000) as out:
            while left > 0:                                 # no further than its size now, in case it is still growing
                job._check()
                data = source.read(min(CHUNK, left))
                if not data:
                    break
                out.write(data)
                left -= len(data)
                job._tick(len(data), os.path.basename(path))
    return 1
