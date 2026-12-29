# SPDX-License-Identifier: GPL-3.0-or-later
"""Looks for a newer SMC Explorer once a day, and installs it when asked. Sends nothing about the user or their files."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from . import __version__, core

PAGE = "https://github.com/sclarady/smcexplorer/releases/latest"
FEED = "https://api.github.com/repos/sclarady/smcexplorer/releases/latest"
FILES = "https://github.com/sclarady/smcexplorer/releases/download/"
DAY = 24 * 60 * 60
BIGGEST = 100 * 1024 * 1024


class Found(str):
    """The number of a newer version, with its installer if the release has one that can be checked."""
    url, size, sha = "", 0, ""


class Trouble(Exception):
    """Why an update stopped, in words for the person."""


class Declined(Trouble):
    """The password window was closed."""


def load():
    """Saved choices: whether to check, when we last did, and a version to ignore."""
    saved = {"check": True, "last": 0, "skip": ""}
    try:
        stored = json.loads((core.config_dir() / "updates.json").read_text())
        saved.update({k: stored[k] for k in saved if type(stored.get(k)) is type(saved[k])})
    except (OSError, ValueError, AttributeError):
        pass
    return saved


def save(choices):
    try:
        core.config_dir().mkdir(parents=True, exist_ok=True)
        new = core.config_dir() / "updates.json.new"
        new.write_text(json.dumps(choices))
        os.replace(new, core.config_dir() / "updates.json")
    except OSError:
        pass


def due(choices):
    # A clock set back must not stop the checks for good.
    return choices["check"] and not 0 <= time.time() - choices["last"] < DAY


def number(version):
    return tuple(int(part) for part in version.split("."))


def read_feed(data):
    """The version in GitHub's answer. Raises ValueError if there isn't one."""
    feed = json.loads(data)
    version = feed.get("tag_name") if isinstance(feed, dict) else None
    if isinstance(version, str) and version.startswith("v"):
        version = version[1:]
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,4}){2}", version):
        raise ValueError("no version number")
    return version


def read_file(data, version):
    """The newer version, with its installer filled in only if everything about it is as expected."""
    found = Found(version)
    files = json.loads(data).get("assets")
    for file in files if isinstance(files, list) else ():
        if not isinstance(file, dict) or file.get("name") != f"smcexplorer_{version}_all.deb":
            continue
        url, size, sha = file.get("browser_download_url"), file.get("size"), file.get("digest")
        if isinstance(url, str) and url.startswith(FILES) and type(size) is int and 0 < size <= BIGGEST and \
                isinstance(sha, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", sha):
            found.url, found.size, found.sha = url, size, sha[7:]
    return found


def can_install():
    return bool(shutil.which("pkexec") and shutil.which("apt-get"))


def fetch(found, state):
    """Downloads the installer and returns its path. state["done"] counts bytes; state["stop"] ends it."""
    folder = tempfile.mkdtemp(prefix="smcexplorer-update-")
    path = os.path.join(folder, f"smcexplorer_{found}_all.deb")
    try:
        request = urllib.request.Request(found.url, headers={"User-Agent": "SMCExplorer"})
        total = hashlib.sha256()
        with urllib.request.urlopen(request, timeout=30) as reply, open(path, "xb") as out:
            while part := reply.read(64 * 1024):
                if state.get("stop"):
                    raise Trouble("Stopped.")
                state["done"] = state.get("done", 0) + len(part)
                if state["done"] > found.size:
                    break
                total.update(part)
                out.write(part)
        if state["done"] != found.size or total.hexdigest() != found.sha:
            raise Trouble("The download was damaged, so it was not installed. Please try again.")
        return path
    except OSError as e:
        shutil.rmtree(folder, ignore_errors=True)
        raise Trouble("Couldn't download the update. Are you online?") from e
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def install(path, version):
    """Installs a file from fetch(). The system asks for the password in its own window."""
    try:
        done = subprocess.run(["pkexec", shutil.which("apt-get"), "install", "-y", "--no-remove", "-o", "DPkg::Lock::Timeout=120", path],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        if done.returncode == 126:
            raise Declined("Nothing was installed, because the password window was closed.")
        if done.returncode == 127:
            raise Trouble("Your system didn't allow the update.")
        now = subprocess.run(["dpkg-query", "-W", "-f", "${Status} ${Version}", "smcexplorer"], capture_output=True, text=True)
        if done.returncode or now.stdout != f"install ok installed {version}":
            last = [line for line in done.stdout.splitlines() if line.startswith("E:")][:2]
            raise Trouble("The update couldn't be installed. " + (" ".join(last) or "Nothing more was said about why."))
    except OSError as e:
        raise Trouble("The update couldn't be installed on this system.") from e
    finally:
        shutil.rmtree(os.path.dirname(path), ignore_errors=True)


def look():
    """The number of a newer version, None if this is the newest, or "" if none has been released yet."""
    request = urllib.request.Request(FEED, headers={"User-Agent": "SMCExplorer",
                                                    "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=15) as reply:
            data = reply.read(1024 * 1024)
            version = read_feed(data)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return ""
        raise
    return read_file(data, version) if number(version) > number(__version__) else None
