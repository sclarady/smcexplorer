# SPDX-License-Identifier: GPL-3.0-or-later
"""Looks for a newer SMC Explorer once a day. Sends nothing about the user or their files."""
import json
import os
import re
import time
import urllib.error
import urllib.request

from . import __version__, core

PAGE = "https://github.com/sclarady/smcexplorer/releases/latest"
FEED = "https://api.github.com/repos/sclarady/smcexplorer/releases/latest"
DAY = 24 * 60 * 60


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


def look():
    """The number of a newer version, None if this is the newest, or "" if none has been released yet."""
    request = urllib.request.Request(FEED, headers={"User-Agent": "SMCExplorer",
                                                    "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=15) as reply:
            version = read_feed(reply.read(1024 * 1024))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return ""
        raise
    return version if number(version) > number(__version__) else None
