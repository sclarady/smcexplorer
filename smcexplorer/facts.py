# SPDX-License-Identifier: GPL-3.0-or-later
"""What can be found out, or set, about a file: its permissions, checksums and details. No windows in here."""
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import xml.etree.ElementTree as ET
import zipfile

from . import core, ops

# ---------------------------------------------------------------- permissions
WHO = (("owner", 6), ("group", 3), ("others", 0))


def level(mode, shift, folder):
    """0 no access, 1 can open, 2 can open and change, None when it is some other mix."""
    bits = mode >> shift & 7
    return {0: 0, 5: 1, 7: 2}.get(bits) if folder else {0: 0, 4: 1, 5: 1, 6: 2, 7: 2}.get(bits)


def new_mode(mode, folder, want, runs=None):
    """The mode with the wanted levels. want: {"owner": level...}; what isn't in it stays. runs: a file may be run as a program."""
    ran = bool(mode & 0o111)
    for who, shift in WHO:
        if want.get(who) is not None:
            bits = (0, 4, 6)[want[who]]
            bits |= 1 if bits and (folder or ran) else 0
            mode = mode & ~(7 << shift) | bits << shift
    if runs is not None and not folder:
        mode &= ~0o111
        if runs:
            mode |= (mode & 0o444) >> 2         # whoever can read it can run it
    return mode


def set_modes(job, paths, want, runs=None, inside=False):
    """Changes permissions, and with inside also those of everything in the folders. Links in them are left alone."""
    def change(path, runs=None, follow=False):
        fd = os.open(path, os.O_PATH | os.O_CLOEXEC | (0 if follow else os.O_NOFOLLOW))     # nothing can be swapped in meanwhile
        try:
            st = os.fstat(fd)
            old = stat.S_IMODE(st.st_mode)
            if stat.S_ISLNK(st.st_mode):
                return
            new = new_mode(old, stat.S_ISDIR(st.st_mode), want, runs)
            if new == old:
                return
            here = f"/proc/self/fd/{fd}"
            stuck = ops.Problem(f"“{os.path.basename(path)}” is on a drive that doesn't keep Linux permissions, so they can't be changed there.")
            try:
                os.chmod(here, new)
            except PermissionError:
                raise (stuck if st.st_uid == os.geteuid() or os.geteuid() == 0 else
                       ops.Problem(f"“{os.path.basename(path)}” belongs to someone else, so you can't change its permissions." + ops.ROOT_HINT)) from None
            if (stat.S_IMODE(os.fstat(fd).st_mode) ^ new) & 0o777:
                raise stuck
            job.undo.append(("mode", path, old))
        finally:
            os.close(fd)

    def one(path, *more):
        job._check()
        try:
            change(path, *more)
        except OSError as e:
            job._fail(e, path)
        job._tick(0, os.path.basename(path))
    try:
        for path in paths:
            one(path, runs, True)
            if inside and os.path.isdir(path) and not os.path.islink(path):
                for where, dirs, names in os.walk(path, onerror=lambda e: job._fail(e, e.filename)):
                    dirs[:] = [d for d in dirs if not os.path.ismount(os.path.join(where, d))]
                    for n in dirs + names:
                        one(os.path.join(where, n))
    except ops.Cancelled:
        pass
    job.made += [p for p in paths if os.path.lexists(p)]


def program(path):
    """"program" or "script" for a file that could be run, otherwise "". Whether it is allowed to run is another matter."""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return ""
        with open(path, "rb") as f:
            start = f.read(18)
    except OSError:
        return ""
    if start[:4] == b"\x7fELF" and len(start) == 18 and not re.search(r"\.(so(\.[\d.]+)?|o|ko)$", path):
        return "program" if int.from_bytes(start[16:18], "little" if start[5] == 1 else "big") in (2, 3) else ""
    return "script" if start[:2] == b"#!" else ""


# ---------------------------------------------------------------- checksums
SUMS = (("MD5", 32), ("SHA-1", 40), ("SHA-256", 64), ("SHA-512", 128))


def checksum(path, kind, going=lambda share: True):
    """The checksum in hex, or None if going(share done) said to stop."""
    h = hashlib.new(kind.replace("-", "").lower(), usedforsecurity=False)
    with open(path, "rb") as f:
        size, done = os.fstat(f.fileno()).st_size, 0
        while data := f.read(1 << 22):
            h.update(data)
            done += len(data)
            if not going(min(1, done / size) if size else 1):
                return None
    return h.hexdigest()


def read_sum(text):
    """(kind, checksum) in what somebody pasted, such as a line of a SHA256SUMS file, or None."""
    for word in re.findall(r"(?<![0-9a-zA-Z])[0-9a-fA-F]{32,}(?![0-9a-zA-Z])", text):
        for kind, long in SUMS:
            if len(word) == long:
                return kind, word.lower()
    return None


# ---------------------------------------------------------------- details

def _said(*command, wait=20):
    """What a program printed, or "" if it isn't there or didn't manage."""
    if not shutil.which(command[0]):
        return ""
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=wait, env={**os.environ, "LC_ALL": "C.UTF-8"})
        return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def clock(seconds):
    s = round(seconds)
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


def _photo(path):
    """What the camera wrote into a JPEG or TIFF (Exif)."""
    with open(path, "rb") as f:
        data = f.read(1 << 18)
    if data[:2] == b"\xff\xd8":
        at, block = 2, b""
        while at + 4 <= len(data) and data[at] == 0xff and data[at + 1] != 0xda:
            long = int.from_bytes(data[at + 2:at + 4], "big")
            if data[at + 1] == 0xe1 and data[at + 4:at + 10] == b"Exif\0\0":
                block = data[at + 10:at + 2 + long]
                break
            at += 2 + long
    else:
        block = data if data[:4] in (b"II*\0", b"MM\0*") else b""
    if len(block) < 8:
        return []
    end = "<" if block[:2] == b"II" else ">"
    get = lambda how, at: struct.unpack_from(end + how, block, at)

    def tags(at):
        out = {}
        for n in range(min(get("H", at)[0], 300)):
            tag, kind, count = get("HHI", at + 2 + n * 12)
            size = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}.get(kind)
            if not size or count > 2000:
                continue
            here = at + 10 + n * 12
            if size * count > 4:
                here = get("I", here)[0]
            if here + size * count > len(block):
                continue
            if kind == 2:
                out[tag] = block[here:here + count].split(b"\0")[0].decode("utf-8", "replace").strip()
            elif kind in (3, 4):
                out[tag] = get({3: "H", 4: "I"}[kind] * count, here)
            elif kind == 5:
                v = get("II" * count, here)
                out[tag] = tuple(a / b if b else 0 for a, b in zip(v[::2], v[1::2]))
        return out
    main = tags(get("I", 4)[0])
    more = tags(main[34665][0]) if 34665 in main else {}
    place = tags(main[34853][0]) if 34853 in main else {}
    out = []
    taken = re.match(r"(\d{4}):(\d\d):(\d\d) (\d\d):(\d\d)", str(more.get(36867) or main.get(306) or ""))
    if taken:
        y, m, d, hour, minute = map(int, taken.groups())
        out.append(("Taken", f"{m}/{d}/{y} {hour % 12 or 12}:{minute:02} {'AM' if hour < 12 else 'PM'}"))
    make, model = str(main.get(271, "")), str(main.get(272, ""))
    if make or model:
        out.append(("Camera", model if model.lower().startswith(make.lower().split(" ")[0]) else f"{make} {model}".strip()))
    how = []
    if more.get(33434, (0,))[0]:
        t = more[33434][0]
        how.append(f"1/{round(1 / t)} s" if t < .4 else f"{t:g} s")
    if more.get(33437, (0,))[0]:
        how.append(f"f/{more[33437][0]:.1f}")
    if more.get(34855, (0,))[0]:
        how.append(f"ISO {more[34855][0]}")
    if more.get(37386, (0,))[0]:
        how.append(f"{more[37386][0]:g} mm")
    if how:
        out.append(("Settings", ", ".join(how)))
    if len(place.get(2, ())) == 3 and len(place.get(4, ())) == 3:
        lat, lon = (v[0] + v[1] / 60 + v[2] / 3600 for v in (place[2], place[4]))
        if lat or lon:
            out.append(("Where it was taken", f"{-lat if place.get(1) == 'S' else lat:.5f}, {-lon if place.get(3) == 'W' else lon:.5f}"))
    return out


def _picture(path):
    from PyQt6.QtGui import QImageReader
    size = QImageReader(path).size()
    out = [("Size in pixels", f"{size.width()} × {size.height()}" + (f" ({size.width() * size.height() / 1e6:.1f} megapixels)"
                                                                      if size.width() * size.height() >= 1e6 else ""))] if size.isValid() else []
    return out + _photo(path)


def _media(path):
    if not shutil.which("ffprobe"):
        return [("More details", "Install the ffmpeg package to see the length, artist and quality here.")]
    found = json.loads(_said("ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_format", "-show_streams", "-of", "json", "file:" + path) or "{}")
    form, out = found.get("format", {}), []
    tags = {k.lower(): str(v) for s in [*found.get("streams", []), form] for k, v in s.get("tags", {}).items()}
    if float(form.get("duration", 0) or 0):
        out.append(("Length", clock(float(form["duration"]))))
    for key, words in (("title", "Title"), ("artist", "Artist"), ("album", "Album"), ("track", "Track"), ("genre", "Genre"), ("date", "Year")):
        if tags.get(key):
            out.append((words, tags[key][:300]))
    for s in found.get("streams", []):
        name = s.get("codec_name", "").upper()
        if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic"):
            top, _, bottom = s.get("avg_frame_rate", "0/0").partition("/")
            rate = float(top) / float(bottom) if float(bottom or 0) else 0
            out.append(("Picture", f"{s.get('width')} × {s.get('height')}, {name}" + (f", {rate:.4g} frames a second" if rate else "")))
        elif s.get("codec_type") == "audio":
            places = {1: "mono", 2: "stereo", 6: "5.1 surround", 8: "7.1 surround"}.get(s.get("channels"), "")
            out.append(("Sound", ", ".join(x for x in (name, places, f"{int(s.get('sample_rate') or 0) / 1000:g} kHz") if x)))
    if form.get("bit_rate"):
        out.append(("Data rate", f"{int(form['bit_rate']) // 1000:,} kbit/s"))
    return out


def _pdf(path):
    said = dict(line.split(":", 1) for line in _said("pdfinfo", path).splitlines() if ":" in line)
    return [(words, said[key].strip()) for key, words in (("Pages", "Pages"), ("Title", "Title"), ("Author", "Author"), ("Creator", "Made with"),
                                                         ("Page size", "Page size"), ("Encrypted", "Locked")) if said.get(key, "").strip()]


def _office(path):
    out, names = [], {"title": "Title", "creator": "Author", "initial-creator": "Author", "lastModifiedBy": "Last changed by", "Pages": "Pages",
                      "Words": "Words", "Slides": "Slides", "Application": "Made with", "generator": "Made with"}
    with zipfile.ZipFile(path) as z:
        for part in ("docProps/core.xml", "docProps/app.xml", "meta.xml"):
            if part not in z.namelist() or z.getinfo(part).file_size > 1_000_000:
                continue
            for e in ET.fromstring(z.read(part)).iter():
                tag = e.tag.rpartition("}")[2]
                if tag in names and (e.text or "").strip() and names[tag] not in dict(out):
                    out.append((names[tag], e.text.strip()[:300]))
                if tag == "document-statistic":
                    out += [(w.capitalize() + "s", v) for w in ("page", "word") for k, v in e.attrib.items() if k.endswith(f"}}{w}-count")]
    return out


def _zip(path):
    with zipfile.ZipFile(path) as z:
        inside = z.infolist()
    files = [i for i in inside if not i.is_dir()]
    return [("Inside", f"{core.count_text(len(files), 'file')}, {core.size_text(sum(i.file_size for i in files))} when extracted")] + \
        ([("Locked", "Yes, it needs a password")] if any(i.flag_bits & 1 for i in files) else [])


def _text(path):
    if os.path.getsize(path) > 20_000_000:
        return []
    with open(path, "rb") as f:
        data = f.read()
    if b"\0" in data[:4000]:
        return []
    text = data.decode("utf-8", "replace")
    return [("Lines", f"{len(text.splitlines()):,}"), ("Words", f"{len(text.split()):,}"), ("Characters", f"{len(text):,}")]


def _package(path):
    said = dict(re.findall(r"^([A-Z][\w-]*): (.+)$", _said("dpkg-deb", "-f", path), re.M))
    return [(words, said[key][:300]) for key, words in (("Package", "Package"), ("Version", "Version"), ("Description", "What it is"),
                                                       ("Maintainer", "Made by"), ("Architecture", "For")) if key in said]


READERS = {"picture": _picture, "music": _media, "video": _media, "pdf": _pdf, "word": _office, "sheet": _office, "slides": _office,
           "text": _text, "code": _text}


def details(entry, plain=False):
    """[(words, value)] about one file. plain: only what needs no other program, for a window that runs as root."""
    from PyQt6.QtCore import QMimeDatabase
    path, out = entry.path, []
    mime = QMimeDatabase().mimeTypeForFile(path)
    out.append(("Kind", f"{mime.comment() or mime.name()} ({mime.name()})"))
    read = {"deb": _package, "zip": _zip}.get(entry.ending) or READERS.get(core.kind(entry))
    if not plain and read:
        try:
            out += read(path)
        except (OSError, ValueError, KeyError, IndexError, TypeError, struct.error, RecursionError, zipfile.BadZipFile, ET.ParseError, NotImplementedError):
            pass                                    # damaged, or not what its name says
    kind = program(path)
    if kind:
        out.append(("Program", ("A script" if kind == "script" else "A Linux program") +
                    (", allowed to run" if os.stat(path).st_mode & 0o111 else ", not allowed to run yet")))
    born = _said("stat", "-L", "-c", "%W", "--", path, wait=5).strip()
    if born.isdigit() and int(born):
        out.append(("Created", core.date_text(int(born))))
    st = os.stat(path)
    if st.st_nlink > 1:
        out.append(("Other names", f"The same file has {core.count_text(st.st_nlink - 1, 'other name')} on this drive (hard links)"))
    return out
