# SPDX-License-Identifier: GPL-3.0-or-later
"""Reading folders, drives and settings. Changes nothing except the app's own settings and folder colors."""
import configparser
import errno
import hashlib
import heapq
import json
import os
import re
import shutil
import stat
import shlex
import subprocess
import typing
import time
from dataclasses import dataclass
from pathlib import Path

from .ops import gvfs_root, share_of

PC, NET, TRASH = "pc:", "net:", "trash:"
SPECIAL = {PC: "This PC", NET: "Network", TRASH: "Trash"}
# Kept on the folder itself, so they survive renames and moves. The second word is where the settings keep them otherwise.
COLOR, ICON = ("user.smcexplorer.color", "colors"), ("user.smcexplorer.icon", "icons")
HOME = os.path.expanduser("~")
STARTING = {}           # how to start other programs; filled in when this window runs as root, so they don't


def config_dir():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "smc-explorer"


def picture_path(settings):
    """The background picture, or "" if there isn't one."""
    name = settings["picture"]
    path = icons_dir().parent / os.path.basename(name) if name else None
    return str(path) if path and path.is_file() else ""


def icons_dir():
    """Copies of the pictures chosen as folder icons, so an icon still works if the original is moved or deleted."""
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "smc-explorer" / "icons"


# ---------------------------------------------------------------- settings

DEFAULTS = {"view": "details", "sort": "name", "descending": False, "hidden": False, "extensions": True,
            "letters": False, "preview": True, "theme": "light", "frame": False, "pins": [], "colors": {}, "icons": {}, "drive_icons": {},
            "geometry": "", "columns": [],
            "start": "home", "start_folder": "", "last": "", "new_tabs": False, "network": [], "opened_with": {}, "picture": "", "picture_strength": 25, "tabs": [], "tab": 0}


class Settings(dict):
    def __init__(self):
        super().__init__({k: (v.copy() if isinstance(v, (list, dict)) else v) for k, v in DEFAULTS.items()})
        try:
            stored = json.loads((config_dir() / "settings.json").read_text())
            self.update({k: stored[k] for k in DEFAULTS if type(stored.get(k)) is type(DEFAULTS[k])})
        except (OSError, ValueError, AttributeError):
            pass

    def save(self):
        try:
            config_dir().mkdir(parents=True, exist_ok=True)
            new = config_dir() / "settings.json.new"
            new.write_text(json.dumps(self, indent=1))
            os.replace(new, config_dir() / "settings.json")
        except OSError:
            pass

    def set(self, **values):
        self.update(values)
        self.save()


# ---------------------------------------------------------------- the person's own folders

def user_dirs():
    """{"Documents": "/home/me/Documents", …} using the system's list, whatever language it is in."""
    found = {}
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config")
    try:
        text = Path(base, "user-dirs.dirs").read_text()
    except OSError:
        text = ""
    for key, value in re.findall(r'^XDG_(\w+)_DIR="(.*)"', text, re.M):
        found[key] = value.replace("$HOME", HOME).rstrip("/")
    out = {}
    for key, name in (("DESKTOP", "Desktop"), ("DOCUMENTS", "Documents"), ("DOWNLOAD", "Downloads"),
                      ("PICTURES", "Pictures"), ("MUSIC", "Music"), ("VIDEOS", "Videos")):
        path = found.get(key) or os.path.join(HOME, name)
        if path != HOME and os.path.isdir(path):
            out[name] = path
    return out


LOOKS = {"Desktop": ("teal", "desk"), "Documents": ("blue", "doc"), "Downloads": ("green", "down"),
         "Pictures": ("cyan", "pic"), "Music": ("orange", "music"), "Videos": ("violet", "video")}


# ---------------------------------------------------------------- one item in a folder

@dataclass(slots=True)
class Entry:
    name: str
    path: str
    folder: bool
    size: int
    mtime: float
    hidden: bool
    link: bool = False
    broken: bool = False
    color: str = ""
    icon: str = ""              # "symbol:star", or the name of a picture in icons_dir()
    trashed: object = None

    @property
    def ending(self):
        return "" if self.folder else os.path.splitext(self.name)[1].lower().lstrip(".")


def read_tag(path, tag, settings):
    try:
        if share_of(path):                  # these can't hold tags, and asking takes time
            raise OSError
        return os.getxattr(path, tag[0]).decode()
    except (OSError, UnicodeDecodeError):
        found = settings[tag[1]].get(path, "")
        return found if isinstance(found, str) else ""


def write_tag(path, tag, value, settings):
    kept = settings[tag[1]]
    try:
        if value:
            os.setxattr(path, tag[0], value.encode())
        else:
            try:
                os.removexattr(path, tag[0])
            except OSError as e:
                if e.errno != errno.ENODATA:
                    raise
        kept.pop(path, None)
    except OSError:                         # USB sticks and system folders: remember it in the settings
        if value:
            kept[path] = value
        else:
            kept.pop(path, None)
    settings.save()


def make_entry(path, name, settings):
    st = os.lstat(path)
    link, broken = stat.S_ISLNK(st.st_mode), False
    if link:
        try:
            st = os.stat(path)
        except OSError:
            broken = True
    folder = stat.S_ISDIR(st.st_mode)
    return Entry(name, path, folder, 0 if folder else st.st_size, st.st_mtime,
                 name.startswith(".") or name.endswith("~"), link, broken,
                 read_tag(path, COLOR, settings) if folder else "", read_tag(path, ICON, settings) if folder else "")


def list_folder(path, settings):
    found = []
    for name in os.listdir(path):
        try:
            found.append(make_entry(os.path.join(path, name), name, settings))
        except OSError:
            pass                            # vanished while we looked
    return found


def list_trash_entries(settings):
    from . import ops
    found = []
    for item in ops.list_trash([d.mount for d in drives() if d.mount and d.mount != "/"]):
        try:
            e = make_entry(item.file, item.name, settings)
        except OSError:
            continue
        e.trashed, e.mtime, e.hidden = item, item.deleted, False
        found.append(e)
    return found


def search(root, words, settings, hidden, stop, limit=5000):
    """Yields entries below root whose names hold every word."""
    words = words.lower().split()
    count = 0
    for folder, folders, files in os.walk(root):
        if stop():
            return
        folders[:] = sorted(f for f in folders if (hidden or not f.startswith("."))
                            and os.path.join(folder, f) not in ("/proc", "/sys", "/dev", "/run"))
        for name in folders + files:
            low = name.lower()
            if (hidden or not name.startswith(".")) and all(w in low for w in words):
                try:
                    yield make_entry(os.path.join(folder, name), name, settings)
                except OSError:
                    continue
                count += 1
                if count >= limit:
                    return


def natural(text):
    """So "photo 2" sorts before "photo 10"."""
    return [(0, int(p), "") if p.isdecimal() else (1, 0, p) for p in re.split(r"(\d+)", text.casefold()) if p]


def size_text(size):
    if size < 1000:
        return f"{size} byte" + ("" if size == 1 else "s")
    for unit in ("KB", "MB", "GB", "TB"):
        size /= 1000
        if size < 999.5 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "KB" or size >= 100 else f"{size:.1f} {unit}"


def date_text(when):
    if not when:
        return ""
    t = time.localtime(when)
    return f"{t.tm_mon}/{t.tm_mday}/{t.tm_year} {(t.tm_hour % 12) or 12}:{t.tm_min:02} {'AM' if t.tm_hour < 12 else 'PM'}"


def count_text(n, word="item"):
    return f"{n:,} {word}" + ("" if n == 1 else "s")


# ---------------------------------------------------------------- kinds of file

KINDS = {  # kind: (words, color, symbol, endings)
    "text": ("Text document", "#6d7f92", "lines", "txt log md rst nfo ini conf cfg srt"),
    "pdf": ("PDF document", "#d64545", "doc", "pdf"),
    "picture": ("Picture", "#0f9d8a", "pic", "jpg jpeg png gif bmp webp svg tif tiff heic avif ico xcf psd raw cr2 nef"),
    "music": ("Music file", "#e0662f", "music", "mp3 flac ogg opus wav m4a aac wma mid midi"),
    "video": ("Video", "#7e57c2", "video", "mp4 mkv avi mov webm wmv m4v mpg mpeg flv ts"),
    "sheet": ("Spreadsheet", "#3b9147", "grid", "xlsx xls ods csv tsv xlsm"),
    "word": ("Document", "#3f7fd0", "lines", "docx doc odt rtf pages"),
    "slides": ("Presentation", "#d2722c", "pic", "pptx ppt odp"),
    "book": ("E-book", "#8a5a3c", "doc", "epub mobi azw3"),
    "archive": ("Compressed file", "#b98a1d", "zip", "zip tar gz xz bz2 zst 7z rar tgz iso"),
    "installer": ("Linux installer", "#c2457a", "down", "deb rpm appimage flatpakref run snap"),
    "windows": ("Windows program", "#2f79c9", "grid", "exe msi bat cmd dll"),
    "model": ("3D model", "#c0562b", "zip", "stl 3mf obj step stp gcode scad"),
    "disk": ("Virtual disk", "#5b6470", "grid", "qcow2 vdi vmdk vhd vhdx img ova"),
    "code": ("Code", "#3a6ea5", "code", "py js ts html htm css json xml yaml yml c cpp h hpp rs go java sh php rb "
                                        "sql toml desktop kt cs lua pl"),
    "font": ("Font", "#555b66", "lines", "ttf otf woff woff2"),
}
KIND_OF = {ending: kind for kind, row in KINDS.items() for ending in row[3].split()}


def kind(entry):
    return KIND_OF.get(entry.ending, "file")


def type_text(entry):
    if entry.broken:
        return "Broken link"
    if entry.folder:
        text = "File folder"
    elif entry.ending in KIND_OF:
        text = KINDS[KIND_OF[entry.ending]][0]
    else:
        text = f"{entry.ending.upper()} file" if entry.ending and len(entry.ending) <= 8 else "File"
    return text + (" (link)" if entry.link else "")


# ---------------------------------------------------------------- drives

@dataclass
class Drive:
    name: str
    mount: str = ""             # empty when it isn't open yet
    device: str = ""
    letter: str = ""
    removable: bool = False
    size: int = 0
    network: bool = False
    windows: bool = False
    uuid: str = ""
    system: str = ""            # the file system, such as ext4

    def key(self):
        """What its chosen icon is kept under: the drive's own number, so it is known again in any USB port."""
        return "system" if self.mount == "/" else self.uuid or (self.mount if self.network else self.device)

    def kind(self):
        return "Linux system drive" if self.mount == "/" else "Network folder" if self.network else "Windows drive" if self.windows else \
            "Removable drive" if self.removable else "Drive in this computer"

    def title(self, letters=False):
        return f"{self.name} ({self.letter}:)" if letters and self.letter else self.name

    def space(self):
        """(used, free, total), or None."""
        try:
            total, used, free = shutil.disk_usage(self.mount)
            return used, free, total
        except OSError:
            return None


REAL = {"ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "ntfs", "ntfs3", "fuseblk", "vfat", "exfat", "iso9660", "udf",
        "jfs", "zfs_member", "hfsplus", "bcachefs"}
NETWORK = {"cifs", "smb3", "nfs", "nfs4", "fuse.sshfs", "fuse.rclone", "fuse.gvfsd-fuse", "davfs", "fuse.davfs2"}
HIDDEN_PARTS = {"c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "de94bba4-06d1-4d40-a16a-bfd50179d6ac",
                "e3c9e316-0b5c-4db8-817d-f92df00215ae", "21686148-6449-6e6f-744e-656564454649"}


def mounts():
    """[(mount point, type, source)] from the kernel."""
    out = []
    try:
        lines = Path("/proc/self/mountinfo").read_text().splitlines()
    except OSError:
        return out
    decode = lambda s: re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), s)
    for line in lines:
        left, _, right = line.partition(" - ")
        fields, more = left.split(" "), right.split(" ")
        if len(fields) > 4 and len(more) > 1:
            out.append((decode(fields[4]), more[0], decode(more[1])))
    return out


def fingerprint():
    """Changes whenever a drive is plugged in, opened or removed."""
    try:
        now = Path("/proc/partitions").read_text(), tuple(mounts())
    except OSError:
        now = ()
    try:
        return now, tuple(sorted(os.listdir(gvfs_root())))
    except OSError:
        return now, ()


def _lsblk():
    try:
        done = subprocess.run(["lsblk", "-J", "-b", "-o", "PATH,LABEL,PARTLABEL,FSTYPE,SIZE,MOUNTPOINTS,RM,HOTPLUG,"
                               "TYPE,PARTTYPE,UUID"], capture_output=True, text=True, timeout=10)
        return json.loads(done.stdout).get("blockdevices", [])
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def drives(blocks=None):
    """Linux first, then the other drives, then network folders that are already connected."""
    found = [Drive("Linux System", "/")]
    seen = set()

    def walk(rows, removable=False):
        for row in rows:
            out = removable or bool(row.get("rm")) or bool(row.get("hotplug"))
            points = [m for m in row.get("mountpoints") or [] if m]
            if "/" in points:
                found[0].device, found[0].uuid = row.get("path") or "", row.get("uuid") or ""
                found[0].system, found[0].size = row.get("fstype") or "", int(row.get("size") or 0)
            if (row.get("fstype") in REAL and row.get("type") not in ("loop",) and row.get("path") not in seen
                    and (row.get("parttype") or "").lower() not in HIDDEN_PARTS and "/" not in points
                    and not any(m.startswith(("/boot", "/snap", "/var", "/usr", "/efi", "[")) for m in points)):
                seen.add(row["path"])
                size = int(row.get("size") or 0)
                label = (row.get("label") or "").strip()
                ntfs = row["fstype"] in ("ntfs", "ntfs3", "fuseblk")
                point = points[0] if points else ""
                windows = ntfs and (os.path.isdir(point + "/Windows/System32") if point else size > 40e9 and not out)
                if point == "/home":
                    label = label or "Home Drive"
                if label.lower() in ("", "new volume", "local disk", "os"):
                    label = "Windows" if windows else f"{'USB Drive' if out else 'Drive'} ({size_text(size)})"
                found.append(Drive(label, point, row["path"], "", out, size, windows=windows, uuid=row.get("uuid") or "", system=row["fstype"]))
            walk(row.get("children") or [], out)

    walk(_lsblk() if blocks is None else blocks)
    for point, kind_, source in mounts() if blocks is None else []:
        if kind_ in NETWORK and kind_ != "fuse.gvfsd-fuse" and not point.startswith(("/snap", "/var")):
            found.append(Drive(os.path.basename(point) or source, point, "", network=True, system=kind_))
    if blocks is None:
        from . import network
        found += [Drive(s.name, s.path, "", network=True) for s in network.connected()]
    names = {}
    letters = iter("CDEFGHIJKLMNOPQRSTUVWXYZ")
    for d in found:
        names[d.name] = names.get(d.name, 0) + 1
        if names[d.name] > 1:
            d.name = f"{d.name} {names[d.name]}"
        d.letter = "" if d.network else next(letters, "")
    return found


def open_drive(device):
    """Mount a drive the way the desktop does. Returns where it is."""
    done = subprocess.run(["udisksctl", "mount", "-b", device], capture_output=True, text=True, timeout=120)
    text = done.stdout + done.stderr
    where = re.search(r" at (/.+?)\.?\s*$", done.stdout.strip())
    if done.returncode == 0 and where:
        return where[1]
    where = re.search(r"already mounted at [`'“]?(/[^'`\n]+?)['`”.]", text)
    if where:
        return where[1]
    if "NotAuthorized" in text or "Not authorized" in text:
        raise OSError("The drive wasn't opened, because the password wasn't given.")
    raise OSError("The drive couldn't be opened.\n\n" + text.strip()[:400])


def eject(device):
    done = subprocess.run(["udisksctl", "unmount", "-b", device], capture_output=True, text=True, timeout=300)
    if done.returncode:
        text = done.stdout + done.stderr
        if "busy" in text.lower():
            raise OSError("The drive is still in use. Close anything that has its files open, then try again.")
        raise OSError("The drive couldn't be removed safely.\n\n" + text.strip()[:400])
    disk = subprocess.run(["lsblk", "-no", "PKNAME", device], capture_output=True, text=True).stdout.split()
    if disk:                                # turn the stick off too; harmless if it can't be
        subprocess.run(["udisksctl", "power-off", "-b", "/dev/" + disk[0]], capture_output=True, timeout=60)


# ---------------------------------------------------------------- places

def place_name(path, known, letters=False):
    if path in SPECIAL:
        return SPECIAL[path]
    if path == HOME:
        return "Home"
    for d in known:
        if d.mount == path:
            return d.title(letters)
    return os.path.basename(path) or path


def crumbs(path, known, letters=False):
    """[(name, path)] from This PC down to path."""
    if path in (NET, TRASH):
        return [(SPECIAL[path], path)]
    out = [(SPECIAL[PC], PC)]
    if path == PC:
        return out
    roots = [HOME] + [d.mount for d in known if d.mount]
    root = max((r for r in roots if path == r or path.startswith(r.rstrip("/") + "/")), key=len, default="/")
    out.append((place_name(root, known, letters), root))
    at = root
    for part in path[len(root):].strip("/").split("/"):
        if part:
            at = os.path.join(at, part)
            out.append((part, at))
    return out


def parent(path, known):
    trail = crumbs(path, known)
    return trail[-2][1] if len(trail) > 1 else None


# ---------------------------------------------------------------- opening with other apps

def _app_dirs():
    data = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    home = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local/share")
    extra = ["/var/lib/flatpak/exports/share", os.path.join(home, "flatpak/exports/share"),
             "/var/lib/snapd/desktop"]
    return [os.path.join(d, "applications") for d in dict.fromkeys([home, *data.split(":"), *extra]) if d]


class App(typing.NamedTuple):
    """A program. key: how it is remembered. types: the kinds of file it says it opens. takes: its shortcut has room for files."""
    key: str
    name: str
    file: str = ""
    types: frozenset = frozenset()
    icon: str = ""
    words: str = ""
    run: str = ""
    terminal: bool = False
    takes: bool = False


def read_app(path, key):
    """The program a .desktop file describes, or None if it isn't one to offer."""
    ini = configparser.RawConfigParser(strict=False, interpolation=None)
    ini.optionxform = str
    try:
        ini.read(path, encoding="utf-8")
        e = ini["Desktop Entry"]
    except (configparser.Error, KeyError, OSError, UnicodeDecodeError):
        return None
    run, kinds = e.get("Exec", ""), frozenset(filter(None, e.get("MimeType", "").split(";")))
    takes = bool(re.search(r"%[fFuU]", run))
    if e.get("Type") != "Application" or e.get("Hidden") == "true" or not run.strip() or key == "smcexplorer.desktop" or \
            (e.get("NoDisplay") == "true" and not (kinds and takes)) or \
            (e.get("TryExec") and not shutil.which(e["TryExec"])):
        return None
    program = os.path.basename(next((w for w in run.replace('"', "").split() if "=" not in w and w != "env"), ""))
    words = " ".join((e.get("GenericName", ""), e.get("Keywords", "").replace(";", " "), program, key[:-8]))
    return App(key, e.get("Name", key), path, kinds, e.get("Icon", ""), words, run, e.get("Terminal") == "true", takes)


def apps():
    """{key: App} of every program on this computer that has a shortcut."""
    found, seen = {}, set()
    for folder in _app_dirs():
        for root, _, files in os.walk(folder):
            for f in files:
                key = os.path.relpath(os.path.join(root, f), folder).replace("/", "-")
                if f.endswith(".desktop") and key not in seen:
                    seen.add(key)                       # the person's own copy hides the system's
                    app = read_app(os.path.join(root, f), key)
                    if app:
                        found[key] = app
    return found


def find_apps(apps, text):
    """Programs that fit what was typed, best first. Every word typed has to be found somewhere."""
    typed = text.lower().split()
    fits = []
    for app in apps:
        name, words = app.name.lower(), app.words.lower()
        starts = re.split(r"[^\w+]+", name)
        if all(t in name or t in words for t in typed):
            rank = 0 if name.startswith(" ".join(typed)) else 1 if all(any(s.startswith(t) for s in starts) for t in typed) else \
                2 if all(t in name for t in typed) else 3
            fits.append((rank, natural(app.name), app))
    return [app for _, _, app in sorted(fits, key=lambda x: x[:2])]


def command(text, terminal=False):
    """A program typed by its command or its path, or None if there isn't one."""
    try:
        argv = shlex.split(text)
    except ValueError:
        return None
    if not argv:
        return None
    path = os.path.expanduser(argv[0])
    places = os.pathsep.join([os.environ.get("PATH", ""), os.path.join(HOME, ".local/bin"), "/usr/local/bin", "/usr/games", "/usr/sbin"])
    found = path if "/" in path and os.path.isfile(path) and os.access(path, os.X_OK) else \
        shutil.which(path, path=places) if "/" not in path else None
    if not found:
        return None
    run = shlex.join([os.path.abspath(found), *argv[1:]]).replace("%", "%%")
    return App(("term:" if terminal else "run:") + text.strip(), os.path.basename(found), run=run, terminal=terminal)


def always(app, kind):
    """Makes double-click open this kind of file in app, everywhere on the desktop. Returns whether it took."""
    key = app.key
    if not app.takes or key.startswith(("run:", "term:", "file:")):     # it needs a shortcut that has room for files
        words = [w for w in shlex.split(app.run) if not re.fullmatch(r"%[a-zA-Z]", w)]
        words = [re.sub(r"%([a-zA-Z%])", lambda m: "%" if m[1] == "%" else "", w) for w in words]
        if "%" in words[0]:                                 # gio looks for the program before reading %% as %
            words.insert(0, "env")
        quoted = " ".join('"' + re.sub(r'(["`$\\])', r"\\\1", w).replace("\\", "\\\\").replace("%", "%%") + '"' for w in words)
        key = f"smcexplorer-{hashlib.sha1(quoted.encode()).hexdigest()[:10]}.desktop"
        folder = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local/share"), "applications")
        os.makedirs(folder, exist_ok=True)
        kinds = {kind}
        old = read_app(os.path.join(folder, key), key)
        if old:
            kinds |= old.types
        name = re.sub(r"[\x00-\x1f\\]", " ", app.name)
        with open(os.path.join(folder, key), "w", encoding="utf-8") as f:
            f.write(f"[Desktop Entry]\nType=Application\nName={name}\nExec={quoted} %F\nIcon={app.icon}\nNoDisplay=true\n"
                    f"Terminal={'true' if app.terminal else 'false'}\nMimeType={';'.join(sorted(kinds))};\n")
        subprocess.run(["update-desktop-database", "-q", folder], stdin=subprocess.DEVNULL, capture_output=True) \
            if shutil.which("update-desktop-database") else None
    subprocess.run(["gio", "mime", kind, key], stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
    for tool in ("kbuildsycoca6", "kbuildsycoca5"):                     # so KDE notices straight away
        if shutil.which(tool):
            subprocess.run([tool], stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
            break
    said = subprocess.run(["gio", "mime", kind], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20,
                          env={**os.environ, "LC_ALL": "C.UTF-8"}).stdout
    return key in said.split("\n")[0]


def terminal():
    """The terminal program to use: the one chosen in KDE's settings, or the first one that is installed."""
    chosen = ""
    try:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config")
        found = re.search(r"^TerminalApplication=(.+)$", Path(base, "kdeglobals").read_text(), re.M)
        chosen = found[1].split()[0] if found else ""
    except (OSError, UnicodeDecodeError, IndexError):
        pass
    for name in (chosen, "konsole", "x-terminal-emulator", "gnome-terminal", "xfce4-terminal", "mate-terminal", "tilix", "kitty", "alacritty", "xterm"):
        if name and shutil.which(name):
            return name
    return ""


def open_terminal(folder):
    name = terminal()
    if not name:
        raise OSError("no terminal")
    subprocess.Popen([name, *(["--workdir", folder] if os.path.basename(name) == "konsole" else [])], cwd=folder, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def run_file(path, in_terminal=False):
    """Runs a file as a program, in its own folder. In a terminal, the window stays until Enter is pressed."""
    words = [path]
    if in_terminal:
        name = terminal()
        script = '"$0"; code=$?; echo; if [ $code -ne 0 ]; then echo "It ended with error $code."; fi; printf "Press Enter to close this window. "; read _'
        words = [name, *(["--"] if os.path.basename(name) == "gnome-terminal" else ["-x"] if os.path.basename(name) in ("xfce4-terminal", "mate-terminal")
                         else ["-e"]), "sh", "-c", script, path]
    subprocess.Popen(words, cwd=os.path.dirname(path), start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, **STARTING)


class Space:
    """How much room everything below a folder takes, without leaving its drive. Reads only names and sizes."""

    def __init__(self, top):
        self.top, self.seen, self.locked, self.stop = top, 0, 0, False
        self.sizes, self.inside, self.big = {}, {}, []      # {folder: bytes}, {folder: [folders in it]}, [(bytes, date, file)]

    def measure(self):
        os.scandir(self.top).close()                        # says so if it can't be opened at all
        mounts, share = set(), bool(share_of(self.top))     # network folders don't say how many blocks
        try:
            for line in Path("/proc/self/mounts").read_text(errors="surrogateescape").splitlines():
                mounts.add(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[1]))
        except (OSError, IndexError):
            pass
        order, linked = [self.top], set()
        self.sizes[self.top] = 0
        self.own = {}
        for folder in order:                                # grows while it is being read
            own = 0
            try:
                with os.scandir(folder) as items:
                    for item in items:
                        if self.stop:
                            return None
                        self.seen += 1
                        try:
                            st = item.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if stat.S_ISDIR(st.st_mode):
                            if item.path not in mounts:     # stay on this drive
                                order.append(item.path)
                                self.inside.setdefault(folder, []).append(item.path)
                                self.sizes[item.path] = 0
                                own += st.st_blocks * 512
                            continue
                        if st.st_nlink > 1:                 # the same file under several names is counted once
                            if (st.st_dev, st.st_ino) in linked:
                                continue
                            linked.add((st.st_dev, st.st_ino))
                        size = st.st_size if share else st.st_blocks * 512
                        own += size
                        if stat.S_ISREG(st.st_mode) and size:
                            entry = (size, st.st_mtime, item.path)
                            if len(self.big) < 200:
                                heapq.heappush(self.big, entry)
                            elif entry > self.big[0]:
                                heapq.heapreplace(self.big, entry)
            except OSError:
                self.locked += 1
            self.own[folder] = own
        for folder in reversed(order):
            self.sizes[folder] += self.own[folder]
            if folder != self.top:
                self.sizes[os.path.dirname(folder)] += self.sizes[folder]
        self.big.sort(reverse=True)
        return self

    def forget(self, path):
        """Takes something that was removed out of the figures."""
        size = self.sizes.get(path)
        if size is None:
            size = next((s for s, _, p in self.big if p == path), 0)
            if os.path.dirname(path) in self.own:
                self.own[os.path.dirname(path)] -= size
        else:
            self.inside[os.path.dirname(path)].remove(path)
        self.big = [b for b in self.big if b[2] != path and not b[2].startswith(path + "/")]
        while path != self.top:
            path = os.path.dirname(path)
            self.sizes[path] -= size


def app_of(key, apps):
    """The program a remembered key stands for, if it's still there."""
    if key in apps:
        return apps[key]
    kind, _, text = key.partition(":")
    return command(text, kind == "term") if kind in ("run", "term") else None


def command_line(app, paths):
    """What to run to open files in a program whose shortcut has no room for them."""
    argv = []
    for word in shlex.split(app.run):
        if not re.fullmatch(r"%[a-zA-Z]", word):
            argv.append(re.sub(r"%([a-zA-Z%])", lambda m: "%" if m[1] == "%" else "", word))
    argv += paths
    if app.terminal:
        for name, flag in (("x-terminal-emulator", "-e"), ("konsole", "-e"), ("gnome-terminal", "--"), ("xfce4-terminal", "-x"), ("xterm", "-e")):
            if shutil.which(name):
                return [name, flag, *argv]
        raise OSError("no terminal")
    return argv


def open_in(app, paths):
    """Opens files in a program. Raises OSError or ValueError if it can't be started."""
    if app.takes:
        run_with(app.file, paths)
    else:
        subprocess.Popen(command_line(app, paths), start_new_session=True, cwd=os.path.dirname(paths[0]) if paths else HOME,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **STARTING)


def run_with(desktop_file, paths):
    subprocess.Popen(["gio", "launch", desktop_file, *paths], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **STARTING)


