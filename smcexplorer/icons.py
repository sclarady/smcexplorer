# SPDX-License-Identifier: GPL-3.0-or-later
"""Every picture in the app, drawn from small SVGs.

The folder and Trash shapes, and the symbols on folders, are adapted from the Papirus icon theme by the Papirus
Development Team, GPL-3.0: https://github.com/PapirusDevelopmentTeam/papirus-icon-theme
"""
import hashlib
import os
import uuid
from functools import lru_cache

from PyQt6.QtCore import QBuffer, QByteArray, QRectF, Qt
from PyQt6.QtGui import QIcon, QImage, QImageReader, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

from . import core

COLORS = {"yellow": ("#f9bd30", "#e19d00"), "orange": ("#eb6637", "#e95420"), "red": ("#e25252", "#bf4b4b"),
          "pink": ("#f06292", "#d2447a"), "violet": ("#7e57c2", "#5d399b"), "blue": ("#5294e2", "#4877b1"),
          "cyan": ("#00bcd4", "#0096aa"), "teal": ("#16a085", "#12806a"), "green": ("#87b158", "#60924b"),
          "grey": ("#8e8e8e", "#727272")}

FOLDER = ('<rect opacity=".2" width="40" height="26" x="4" y="17" rx="2"/><path fill="{d}" d="M4 34c0 1.1.9 2 2 2h36'
          'c1.1 0 2-.9 2-2V12c0-1.1-.9-2-2-2H24c-3 0-4-4-7-4H6c-1.1 0-2 .9-2 2"/><rect opacity=".2" width="40" '
          'height="26" x="4" y="15" rx="2"/><rect fill="#e4e4e4" width="36" height="16" x="6" y="13" rx="2"/>'
          '<rect fill="{c}" width="40" height="26" x="4" y="16" rx="2"/>')
FILE = ('<path opacity=".2" d="M10 5h20l10 10v28a2 2 0 0 1-2 2H10a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z"/><path fill="{c}" '
        'd="M10 4h20l10 10v28a2 2 0 0 1-2 2H10a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z"/><path fill="#fff" opacity=".45" '
        'd="M30 4l10 10h-8a2 2 0 0 1-2-2z"/>')
SYMBOLS = {
    "": "",
    "doc": '<path fill="{g}" d="M19 22c-.6 0-1 .4-1 1v12c0 .6.4 1 1 1h10c.6 0 1-.4 1-1v-9l-4-4z"/>',
    "down": '<path fill="{g}" d="M26 21v6h2.500L24 34l-4.500-7H22v-6zM18 35h12v2H18z"/>',
    "pic": '<path fill="{g}" fill-rule="evenodd" d="M18 23c-1 0-1 1-1 1v10c0 1 1 1 1 1h12s1 0 1-1V24c0-1-1-1-1-1z'
           'M25 31l2-2.440L29 31v2H19v-3l2.500-2.500z"/>',
    "music": '<path fill="{g}" d="M21 30.200A3 3 0 1 0 23 33v-7h6v4.200A3 3 0 1 0 31 33V23c0-.6-.7-1-1.500-1h-7'
             'c-.8 0-1.500.4-1.500 1"/>',
    "video": '<path fill="{g}" d="M18 24c-.6 0-1 .4-1 1v8c0 .6.4 1 1 1h9c.6 0 1-.4 1-1v-8c0-.6-.4-1-1-1zM28 29l4 4'
             'v-7.500z"/>',
    "home": '<path fill="{g}" d="M17.500 29H19v6h4v-4h3v4h4v-6h1.500l-7-7z"/>',
    "desk": '<path fill="{g}" d="M16 22h16c.6 0 1 .4 1 1v9c0 .6-.4 1-1 1h-6v2h3v2H19v-2h3v-2h-6c-.6 0-1-.4-1-1v-9'
            'c0-.6.4-1 1-1z"/>',
    "code": '<path fill="none" stroke="{g}" stroke-width="2.600" d="M20 24l-6 5.500 6 5.500M28 24l6 5.500-6 5.500"/>',
    "lines": '<path stroke="{g}" stroke-width="2.500" d="M14 22h20M14 28h20M14 34h13"/>',
    "grid": '<path fill="none" stroke="{g}" stroke-width="2.200" d="M14 21h20v16H14zM14 26.500h20M14 32h20M22 21v16"/>',
    "zip": '<path stroke="{g}" stroke-width="4" stroke-dasharray="3 3" d="M22 8v20"/><rect x="18" y="29" width="8" '
           'height="9" rx="2" fill="{g}"/>',
    "star": '<path fill="{g}" d="M24 20.500l2.600 5.300 5.900.9-4.200 4.100 1 5.800-5.300-2.700-5.300 2.700 1-5.800-4.200-4.100 5.900-.9z"/>',
    "heart": '<path fill="{g}" d="M24 36.500l-7-7c-2-2.200-1.600-5.500.8-6.900 2.200-1.300 4.700-.5 6.200 1.500 1.500-2 4-2.800 6.200-1.500 '
             '2.400 1.400 2.800 4.700.8 6.900z"/>',
    "person": '<circle fill="{g}" cx="24" cy="25" r="3.700"/><path fill="{g}" d="M16.500 37c0-4.500 3-7 7.500-7s7.500 2.500 7.500 7z"/>',
    "work": '<path fill="{g}" fill-rule="evenodd" d="M20.500 24v-1.500c0-1 .5-1.500 1.500-1.500h4c1 0 1.500.5 1.500 1.500V24H32c.6 0 1 '
            '.4 1 1v10c0 .6-.4 1-1 1H16c-.6 0-1-.4-1-1V25c0-.6.4-1 1-1zM22 24h4v-1.500h-4z"/>',
    "book": '<path fill="{g}" d="M14 22c4-1 7-.5 9.200 1v12.500c-2.200-1.500-5.200-2-9.200-1zM34 22c-4-1-7-.5-9.200 1v12.500c2.200-1.500 '
            '5.200-2 9.200-1z"/>',
    "lock": '<path fill="{g}" fill-rule="evenodd" d="M18 28v-2a6 6 0 0 1 12 0v2h1c.6 0 1 .4 1 1v7c0 .6-.4 1-1 1H17c-.6 0-1-.4'
            '-1-1v-7c0-.6.4-1 1-1zM20.500 28h7v-2a3.500 3.500 0 0 0-7 0z"/>',
    "mail": '<path fill="none" stroke="{g}" stroke-width="2.200" stroke-linejoin="round" d="M15 23h18v13H15zM15 24l9 7 9-7"/>',
    "cloud": '<path fill="{g}" d="M19 35.500a4.700 4.700 0 0 1-.6-9.300A6 6 0 0 1 30 27a4.300 4.300 0 0 1 0 8.500z"/>',
    "car": '<path fill="{g}" fill-rule="evenodd" d="M16 29l2-5.500c.3-.9 1-1.500 2-1.500h8c1 0 1.700.6 2 1.500l2 5.500c1 .3 1.500 1 1.500 '
           '2v4H31v1.700h-3V35h-8v1.700h-3V35h-2.500v-4c0-1 .5-1.700 1.500-2zM19 28.500h10l-1.500-4h-7z"/>',
    "game": '<path fill="{g}" fill-rule="evenodd" d="M19 23h10c3.500 0 5 3 5.500 7 .4 3-.6 5-2.300 5-1.800 0-2.700-3-4.200-3h-8c-1.500 '
            '0-2.400 3-4.200 3-1.700 0-2.700-2-2.300-5 .5-4 2-7 5.500-7zM18.700 25.500v1.700H17v1.600h1.700v1.700h1.600v-1.700H22v-1.600h-1.700v-1.700z'
            'M28.500 26.500v3h3v-3z"/>',
    "cube": '<path fill="none" stroke="{g}" stroke-width="2.200" stroke-linejoin="round" d="M24 20.500l7.500 4v8.500L24 37l-7.500-4'
            'v-8.500zM16.500 24.500l7.500 4 7.500-4M24 28.500V37"/>',
    "gear": '<circle cx="24" cy="29" r="4.300" fill="none" stroke="{g}" stroke-width="3"/><path stroke="{g}" stroke-width="3" '
            'd="M24 20.500v4M24 33.500v4M15.500 29h4M28.500 29h4M18 23l2.800 2.800M27.200 32.200L30 35M30 23l-2.800 2.800M20.800 32.200L18 35"/>',
    "paw": '<ellipse fill="{g}" cx="24" cy="33" rx="5" ry="4"/><ellipse fill="{g}" cx="17" cy="28" rx="2" ry="2.800"/><ellipse '
           'fill="{g}" cx="21.500" cy="24" rx="2" ry="2.900"/><ellipse fill="{g}" cx="26.500" cy="24" rx="2" ry="2.900"/><ellipse '
           'fill="{g}" cx="31" cy="28" rx="2" ry="2.800"/>',
    "link": '<rect x="4" y="30" width="15" height="15" rx="3" fill="#fff"/><path fill="none" stroke="#1b1c1f" '
            'stroke-width="2.200" d="M8 41l7-7M10 34h5v5"/>',
}
WHOLE = {
    "drive": '<rect opacity=".2" x="4" y="13" width="40" height="25" rx="3"/><rect fill="{c}" x="4" y="12" width="40" '
             'height="25" rx="3"/><rect fill="#fff" opacity=".2" x="4" y="12" width="40" height="13" rx="3"/><circle '
             'cx="37" cy="31" r="2" fill="#7dff9b"/><path stroke="#fff" stroke-width="2" opacity=".7" d="M10 31h14"/>',
    "bay": '<rect opacity=".2" x="4" y="11" width="40" height="29" rx="3"/><rect fill="{c}" x="4" y="10" width="40" height="29" rx="3"/>'
           '<rect fill="#fff" opacity=".2" x="4" y="10" width="40" height="5" rx="2.500"/>',
    "usb": '<rect opacity=".2" x="15" y="18" width="18" height="28" rx="4"/><rect fill="#b9bec7" x="17.500" y="4" width="13" height="15" rx="1"/>'
           '<path fill="#5b6470" d="M20.500 8h2.500v4h-2.500zM25 8h2.500v4H25z"/><rect fill="{c}" x="15" y="17" width="18" height="28" rx="4"/>'
           '<rect fill="#fff" opacity=".25" x="15" y="17" width="18" height="7" rx="3.500"/><circle cx="24" cy="38" r="2" fill="#fff" opacity=".8"/>',
    "card": '<path opacity=".2" d="M12 5h17l8 8v31c0 1.100-.9 2-2 2H12c-1.100 0-2-.9-2-2V7c0-1.100.9-2 2-2z"/><path fill="{c}" d="M12 4h17l8 8v31'
            'c0 1.100-.9 2-2 2H12c-1.100 0-2-.9-2-2V6c0-1.100.9-2 2-2z"/><path fill="#ffd76a" d="M14 8h3v7h-3zM19 8h3v7h-3zM24 8h3v7h-3z"/>'
            '<rect fill="#fff" opacity=".85" x="14" y="22" width="19" height="17" rx="1.500"/>',
    "disc": '<circle opacity=".2" cx="24" cy="25" r="20"/><circle fill="{c}" cx="24" cy="24" r="20"/><path fill="#fff" opacity=".35" '
            'd="M24 24L12 8a20 20 0 0 1 12-4zM24 24l12 16a20 20 0 0 1-12 4z"/><circle fill="#fff" cx="24" cy="24" r="6.500"/>'
            '<circle fill="#5b6470" cx="24" cy="24" r="3"/>',
    "server": '<rect opacity=".2" x="8" y="5" width="32" height="40" rx="3"/><rect fill="{c}" x="8" y="4" width="32" height="40" rx="3"/>'
              '<path stroke="#fff" stroke-width="2" opacity=".55" d="M8 17.500h32M8 30.500h32"/><path stroke="#fff" stroke-width="2.500" '
              'd="M13 11h12M13 24h12M13 37h12"/><path fill="#7dff9b" d="M33 9h3v4h-3zM33 22h3v4h-3zM33 35h3v4h-3z"/>',
    "trash": '<rect opacity=".2" width="30" height="35" x="9" y="10" rx="2"/><rect fill="#8e8e8e" width="30" '
             'height="35" x="9" y="9" rx="2"/><rect fill="#9f9f9f" width="12" height="4" x="18" y="4"/><rect '
             'fill="#a9a9a9" width="36" height="8" x="6" y="6" rx="2"/><path opacity=".35" fill="none" stroke="#000" '
             'stroke-width="4" stroke-linecap="round" d="M32 21v16M24 21v16M16 21v16"/>',
    "pc": '<rect fill="#8e8e8e" width="24" height="32" x="12" y="10" rx="2"/><path fill="#595959" d="M4 34v2'
          'c0 1.1.9 2 2 2h36c1.1 0 2-.9 2-2v-2z"/><path fill="#2f79c9" d="M6 6c-1.1 0-2 .9-2 2v26h40V8c0-1.1-.9-2-2-2z"/>',
    "net": '<circle cx="24" cy="24" r="20" fill="#7e57c2"/><path fill="none" stroke="#fff" stroke-width="2.500" '
           'd="M4 24h40M24 4c-13 11-13 29 0 40M24 4c13 11 13 29 0 40M8 14h32M8 34h32"/>',
    "tux": '<path fill="#2a2d33" stroke="#8d97a5" stroke-width="1.500" d="M24 3c-7 0-10 5-10 11 0 8-7 12-7 20 0 7 7 11 '
           '17 11s17-4 17-11c0-8-7-12-7-20 0-6-3-11-10-11z"/><ellipse cx="24" cy="31" rx="10.500" ry="12" fill="#fff"/>'
           '<circle cx="20" cy="13" r="3" fill="#fff"/><circle cx="28" cy="13" r="3" fill="#fff"/><circle cx="20.600" '
           'cy="13.400" r="1.400"/><circle cx="27.400" cy="13.400" r="1.400"/><path fill="#f9a825" d="M19.500 18.500h9'
           'L24 23zM9 41c2-3 9-3 10 1s-10 4-10-1zM39 41c-2-3-9-3-10 1s10 4 10-1z"/>',
}
CHOICES = {  # the ready-made symbols offered for folders
    "": "Plain", "home": "Home", "desk": "Computer", "doc": "Document", "down": "Downloads", "pic": "Pictures",
    "music": "Music", "video": "Video", "star": "Star", "heart": "Heart", "person": "Person", "work": "Work", "book": "Book",
    "lock": "Lock", "mail": "Mail", "cloud": "Cloud", "car": "Car", "game": "Games", "cube": "3D models", "code": "Code",
    "gear": "Settings", "paw": "Pets", "grid": "Table", "zip": "Compressed"}
DRIVES = {"drive": "Drive", "usb": "USB stick", "card": "Memory card", "disc": "Disc", "server": "Server", "net": "Network", "tux": "Linux"}


def drive_choice(value):
    """(shape, color, symbol) for the icon somebody chose for a drive, or None if it isn't there or no longer can be used."""
    if value.startswith("drive:"):
        shape, _, rest = value[6:].partition(":")
        symbol, _, color = rest.partition(":")
        if (shape in DRIVES or shape == "bay" and symbol in CHOICES) and color in COLORS:
            return shape, COLORS[color][0], symbol if shape == "bay" else ""
    elif value and usable(value):
        return "picture", value, ""
    return None


TOOLS = {
    "back": "M16 10H4M9 5l-5 5 5 5", "fwd": "M4 10h12M11 5l5 5-5 5", "up": "M10 16V4M5 9l5-5 5 5",
    "refresh": "M16 10a6 6 0 1 1-2-4.500M16 3v4h-4",
    "new": "M10 2.500a7.500 7.500 0 1 0 0 15a7.500 7.500 0 1 0 0-15M10 6.500v7M6.500 10h7",
    "cut": "M5.500 12.800a2.200 2.200 0 1 0 0 4.400a2.200 2.200 0 1 0 0-4.400M14.500 12.800a2.200 2.200 0 1 0 0 4.400"
           "a2.200 2.200 0 1 0 0-4.400M6.800 13.200L14 3M13.200 13.200L6 3",
    "copy": "M8.500 6h7A1.500 1.500 0 0 1 17 7.500v8a1.500 1.500 0 0 1-1.500 1.500h-7A1.500 1.500 0 0 1 7 15.500v-8"
            "A1.500 1.500 0 0 1 8.500 6zM13 6V4.500A1.500 1.500 0 0 0 11.500 3h-7A1.500 1.500 0 0 0 3 4.500v8"
            "A1.500 1.500 0 0 0 4.500 14H7",
    "paste": "M4 4h12v13H4zM7.500 2.800h5v2.700h-5zM7 10h6M7 13h4",
    "rename": "M11 6H3v8h8M14 6h3v8h-3M12.500 3v14M6 10h3",
    "delete": "M3.500 5.500h13M8 5.500V3h4v2.500M5 5.500l.8 11.500h8.400L15 5.500M8.500 9v5M11.500 9v5",
    "restore": "M4 9a6.500 6.500 0 1 1 1 5M4 4v5h5", "sort": "M6 4v12M3 13l3 3 3-3M14 16V4M11 7l3-3 3 3",
    "view": "M3 3h5.500v5.500H3zM11.500 3H17v5.500h-5.500zM3 11.500h5.500V17H3zM11.500 11.500H17V17h-5.500z",
    "pane": "M2.500 4h15v12h-15zM12.500 4v12", "more": "M4 10h.01M10 10h.01M16 10h.01",
    "x": "M5.500 5.500l9 9M14.500 5.500l-9 9", "plus": "M10 4v12M4 10h12",
    "find": "M9 3.500a5.500 5.500 0 1 0 0 11a5.500 5.500 0 1 0 0-11M13 13l4 4",
    "extract": "M3 9v7.500h14V9M10 12.500V3M6.500 6L10 2.500 13.500 6", "zip": "M4 3h12v14H4zM10 3v2M10 7v2M8.500 11.500h3v3h-3z",
    "open": "M3 16V5h5l1.500 2H16v2.500M3 16l2.500-6.500H18L15.500 16z", "tab": "M2.500 16V4.500h6V8h9v8zM10 10v4M8 12h4",
    "window": "M3 4h14v12H3zM3 7.500h14", "apps": "M3.500 3.500h5v5h-5zM3.500 11.500h5v5h-5zM11.500 11.500h5v5h-5zM14 3v6M11 6h6",
    "app": "M3 4h14v12H3zM3 7.500h14M6.500 10.500l2 1.500-2 1.500M10.500 13.500h3",
    "path": "M8 12l4-4M7 9l-2.200 2.200a2.800 2.800 0 0 0 4 4L11 13M9 7l2.200-2.200a2.800 2.800 0 0 1 4 4L13 11",
    "undo": "M7 4L3.500 7.500 7 11M4 7.500h7.500a4.500 4.500 0 0 1 0 9H8", "all": "M3 3h14v14H3zM6.500 10l2.500 2.500 4.500-5",
    "none": "M3 3h14v14H3z", "invert": "M3 3h9v9H3zM12 8h5v9H8v-5",
    "info": "M10 2.500a7.500 7.500 0 1 0 0 15a7.500 7.500 0 1 0 0-15M10 9v5M10 6.200h.01",
    "options": "M3 6h7M14 6h3M12 4v4M3 14h3M10 14h7M8 12v4", "book": "M4 3h11v14H5.500A1.500 1.500 0 0 1 4 15.500zM4 14h11M7 6.500h5",
    "get": "M10 3v9M6.500 8.500L10 12l3.500-3.500M3.500 16.500h13", "pin": "M7 3h6M8 3v5l-2.500 3h9L12 8V3M10 11v6",
    "color": "M10 3c3 3.500 4.500 5.700 4.500 8a4.500 4.500 0 0 1-9 0c0-2.300 1.500-4.500 4.500-8z",
    "image": "M3 4h14v12H3zM3 13.500l4-4 3.500 3.500 2-2 4.500 4M13 7.500h.01",
    "net": "M10 2.500a7.500 7.500 0 1 0 0 15a7.500 7.500 0 1 0 0-15M2.500 10h15M10 2.500c-4 4-4 11 0 15M10 2.500c4 4 4 11 0 15",
    "file": "M5 2.500h7l3.500 3.500v11.500H5zM12 2.500V6h3.500", "text": "M5 2.500h7l3.500 3.500v11.500H5zM12 2.500V6h3.500M7.500 10h5M7.500 13h5",
    "split": "M3 4h14v12H3zM10 4v12", "terminal": "M3 4h14v12H3zM6 8l2.500 2-2.500 2M10.500 12.500h3.500",
    "pie": "M9 4a6.500 6.500 0 1 0 7 7H9zM12 2.500a5.500 5.500 0 0 1 5.500 5.500H12z",
    "root": "M10 2.500l6.500 2.500v4.500c0 4-2.700 6.700-6.500 8-3.800-1.300-6.500-4-6.500-8V5zM10 6.500v4M10 13.300h.01",
    "lock": "M4.500 9h11v8h-11zM7 9V6.500a3 3 0 0 1 6 0V9M10 12v2", "min": "M5 10h10", "max": "M5 5h10v10H5z", "eject": "M10 4l6 7H4zM4 15h12",
}

MENU = {  # the picture beside each line of a menu
    "Open": "open", "Open in new tab": "tab", "Open in this tab": "open", "Open in new window": "window", "New window": "window",
    "Open with": "apps", "Find another app…": "find", "Show in its folder": "open", "Extract here": "extract", "Extract to…": "extract",
    "Cut": "cut", "Copy": "copy", "Copy path": "path", "Paste": "paste", "Paste into this folder": "paste", "Compress to ZIP": "zip", "Compress to ZIP with a password…": "lock", "Open as root": "root", "Open this folder as root": "root",
    "Use as background": "image", "Open side by side": "split", "Copy to the other side": "copy", "Move to the other side": "cut",
    "Open terminal here": "terminal", "What's using space…": "pie", "Always open with": "all", "Rename them all…": "rename",
    "Duplicate tab": "tab", "Close tab": "x", "Close other tabs": "x", "Reopen closed tab": "undo",
    "Rename": "rename", "Move to Trash": "delete", "Delete for good…": "delete", "Empty Trash…": "delete", "Restore": "restore",
    "Folder color": "color", "Back to normal": "undo", "Change icon…": "image", "Change drive icon…": "image", "Pin to sidebar": "pin", "Unpin from sidebar": "pin",
    "Properties": "info", "New": "new", "Folder": "new", "Text file": "text", "Document": "file", "Undo": "undo", "View": "view",
    "Sort": "sort", "Refresh": "refresh", "Select all": "all", "Select none": "none", "Invert selection": "invert", "Options": "options",
    "Connect to a shared folder…": "net", "Connect": "net", "Disconnect": "eject", "Remove from this list": "x", "Safely remove": "eject",
    "User guide (PDF)": "book", "Check for updates": "get", "About SMC Explorer": "info"}


def _draw(body, box, size, ratio):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {box} {box}">{body}</svg>'
    pix = QPixmap(round(size * ratio), round(size * ratio))
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, pix.width(), pix.height()))
    p.end()
    pix.setDevicePixelRatio(ratio)
    return pix


def look_of(entry, dirs):
    """(shape, color, symbol, link) for a file or folder."""
    if entry.folder:
        name = next((n for n, p in dirs.items() if p == entry.path), "")
        color, symbol = core.LOOKS.get(name, ("yellow", "home" if entry.path == core.HOME else ""))
        if entry.icon.startswith("symbol:") and entry.icon[7:] in CHOICES:
            symbol = entry.icon[7:]
        elif entry.icon and usable(entry.icon):
            return "picture", entry.icon, "", entry.link
        return "folder", entry.color if entry.color in COLORS else color, symbol, entry.link
    kind = core.kind(entry)
    row = core.KINDS.get(kind)
    return "file", row[1] if row else "#8b929d", row[2] if row else "", entry.link


@lru_cache(maxsize=500)
def usable(name):
    """Whether this is one of our saved pictures and it is still there."""
    return os.path.basename(name) == name and (core.icons_dir() / name).is_file()


def keep_picture(path):
    """Make a folder icon from any picture. Returns its name for Entry.icon. Raises ValueError if it isn't a picture."""
    if path.lower().endswith((".svg", ".svgz")):
        drawing = QSvgRenderer(path)
        size = drawing.defaultSize()
        if not drawing.isValid() or size.isEmpty():
            raise ValueError("not a picture")
        size.scale(256, 256, Qt.AspectRatioMode.KeepAspectRatio)
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        drawing.render(p)
        p.end()
    else:
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        reader.setDecideFormatFromContent(True)
        image = reader.read()
        if bytes(reader.format()) in (b"ico", b"cur"):      # Windows icons hold several sizes: use the biggest
            for n in range(1, reader.imageCount()):
                if reader.jumpToImage(n):
                    other = reader.read()
                    if other.width() > image.width():
                        image = other
        if image.isNull():
            raise ValueError("not a picture")
        if max(image.width(), image.height()) > 256:
            image = image.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    data, box = QByteArray(), QBuffer()
    box.setBuffer(data)
    box.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(box, "PNG")
    name = hashlib.sha256(bytes(data)).hexdigest()[:24] + ".png"
    folder = core.icons_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / name).is_file():
        new = folder / (name + ".new")
        new.write_bytes(bytes(data))
        os.replace(new, folder / name)
    usable.cache_clear()
    return name


def _picture(name, link, size, ratio):
    side = round(size * ratio)
    pix = QPixmap(side, side)
    pix.fill(Qt.GlobalColor.transparent)
    image = QImage(str(core.icons_dir() / name))
    p = QPainter(pix)
    if not image.isNull():
        image = image.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        p.drawImage((side - image.width()) // 2, (side - image.height()) // 2, image)
    if link:
        p.drawPixmap(0, 0, _draw(SYMBOLS["link"], 48, side, 1))
    p.end()
    pix.setDevicePixelRatio(ratio)
    return pix


@lru_cache(maxsize=2000)
def pixmap(shape, color="", symbol="", link=False, size=24, ratio=1.0):
    if shape == "picture":
        return _picture(color, link, size, ratio)
    if shape == "folder":
        c, d = COLORS[color or "yellow"]
        body = FOLDER.format(c=c, d=d) + f'<g opacity=".62">{SYMBOLS[symbol].format(g="#000")}</g>'
    elif shape == "file":
        body = FILE.format(c=color) + SYMBOLS[symbol].format(g="#fff")
    else:
        body = WHOLE[shape].format(c=color or "#5b6470")
        if symbol:
            body += f'<g transform="translate(-4.8 -7.8) scale(1.2)">{SYMBOLS[symbol].format(g="#fff")}</g>'
    return _draw(body + (SYMBOLS["link"] if link else ""), 48, size, ratio)


@lru_cache(maxsize=500)
def tool(name, color, faded="#999999", size=20):
    """A toolbar icon, with a faded copy for when the button can't be used."""
    icon = QIcon()
    width = 3 if name == "more" else 1.7
    for mode, c in ((QIcon.Mode.Normal, color), (QIcon.Mode.Disabled, faded)):
        body = (f'<path fill="none" stroke="{c}" stroke-width="{width}" stroke-linecap="round" '
                f'stroke-linejoin="round" d="{TOOLS[name]}"/>')
        for ratio in (1, 2):
            icon.addPixmap(_draw(body, 20, size, ratio), mode)
    return icon


def plain(pix):
    """An icon that keeps its colors when its row is selected."""
    out = QIcon(pix)
    out.addPixmap(pix, QIcon.Mode.Selected)
    return out


@lru_cache(maxsize=300)
def icon(*look):
    out = QIcon()
    for size in (16, 22, 24, 32, 48, 64):
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):
            out.addPixmap(pixmap(*look, size=size), mode)
    return out


@lru_cache(maxsize=1000)
def app_icon(name, color):
    """A program's own icon, or a plain one if it has none."""
    found = QIcon()
    if os.path.isabs(name):
        found = QIcon(name) if os.path.isfile(name) else found
    elif name:
        found = QIcon.fromTheme(name)
        if found.isNull() and name.endswith((".png", ".svg", ".xpm")):
            found = QIcon.fromTheme(name[:-4])
        for end in ("", ".png", ".svg", ".xpm"):
            if found.isNull() and os.path.isfile(f"/usr/share/pixmaps/{name}{end}"):
                found = QIcon(f"/usr/share/pixmaps/{name}{end}")
    return found if found.availableSizes() or not found.pixmap(16, 16).isNull() else tool("app", color, size=24)


def app_themes():
    """Lets fromTheme find the icons of Flatpak and Snap programs too."""
    paths = QIcon.themeSearchPaths()
    more = [os.path.join(os.path.dirname(folder), "icons") for folder in core._app_dirs()]
    QIcon.setThemeSearchPaths(paths + [p for p in more if p not in paths and os.path.isdir(p)])
    QIcon.setFallbackThemeName("hicolor")


# ---------------------------------------------------------------- the background picture

def keep_background(path):
    """Keeps a copy of a picture, so it still works if the original is moved. Returns the copy's name."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > 3840:
        reader.setScaledSize(size.scaled(3840, 3840, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        raise ValueError("That file isn't a picture that can be used here.")
    name = f"background-{uuid.uuid4().hex[:12]}." + ("png" if image.hasAlphaChannel() else "jpg")
    folder = core.icons_dir().parent
    folder.mkdir(parents=True, exist_ok=True)
    if not image.save(str(folder / name), quality=-1 if image.hasAlphaChannel() else 92):
        raise ValueError("The picture couldn't be kept. Is the drive full?")
    return name


def tidy_backgrounds(keep):
    for old in core.icons_dir().parent.glob("background-*"):
        if old.name != keep:
            old.unlink(missing_ok=True)
