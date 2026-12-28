import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from smcexplorer import core, updates


class Core(unittest.TestCase):
    def test_natural_order(self):
        names = ["photo 10", "Photo 2", "10", "9", "apple", ""]
        self.assertEqual(sorted(names, key=core.natural), ["", "9", "10", "apple", "Photo 2", "photo 10"])

    def test_words(self):
        self.assertEqual([core.size_text(n) for n in (0, 1, 1000, 1_500_000, 999_999, 64e9)],
                         ["0 bytes", "1 byte", "1 KB", "1.5 MB", "1.0 MB", "64.0 GB"])

    def test_drives(self):
        rows = [{"path": "/dev/sda", "type": "disk", "children": [
            {"path": "/dev/sda1", "fstype": "vfat", "size": 1e8, "type": "part", "mountpoints": ["/boot/efi"]},
            {"path": "/dev/sda2", "fstype": "ext4", "size": 2e11, "type": "part", "mountpoints": ["/"]},
            {"path": "/dev/sda3", "fstype": "ntfs", "size": 4e11, "type": "part", "mountpoints": [None]},
            {"path": "/dev/sda4", "fstype": "ntfs", "size": 6e8, "type": "part", "mountpoints": [None],
             "parttype": "de94bba4-06d1-4d40-a16a-bfd50179d6ac"},
            {"path": "/dev/sda5", "fstype": "swap", "size": 8e9, "type": "part", "mountpoints": ["[SWAP]"]}]},
            {"path": "/dev/sdb", "rm": True, "type": "disk", "children": [
                {"path": "/dev/sdb1", "fstype": "exfat", "label": "STICK", "size": 6e10, "type": "part",
                 "mountpoints": ["/media/me/STICK"]}]},
            {"path": "/dev/loop1", "type": "loop", "fstype": "squashfs", "mountpoints": ["/snap/x"]}]
        d = core.drives(rows)
        self.assertEqual([(x.name, x.letter, x.removable) for x in d],
                         [("Linux System", "C", False), ("Windows", "D", False), ("STICK", "E", True)])
        self.assertEqual(core.crumbs("/media/me/STICK/a", d)[1:], [("STICK", "/media/me/STICK"), ("a", "/media/me/STICK/a")])
        self.assertEqual(core.parent("/media/me/STICK", d), core.PC)
        self.assertEqual(core.parent("/usr", d), "/")
        self.assertIsNone(core.parent(core.PC, d))

    def test_settings_survive_a_damaged_file(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, XDG_CONFIG_HOME=t):
            Path(t, "smc-explorer").mkdir()
            for text in ("{", "[]", json.dumps({"view": 5, "hidden": True, "junk": 1})):
                Path(t, "smc-explorer/settings.json").write_text(text)
                self.assertEqual(core.Settings()["view"], "details")
            self.assertTrue(core.Settings()["hidden"])

    def test_color_falls_back_to_settings(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, XDG_CONFIG_HOME=t):
            s = core.Settings()
            core.write_tag(t, core.COLOR, "red", s)
            self.assertEqual(core.read_tag(t, core.COLOR, s), "red")
            core.write_tag(t, core.COLOR, "", s)
            self.assertEqual(core.read_tag(t, core.COLOR, s), "")
            with mock.patch.object(os, "setxattr", side_effect=OSError(95, "")), \
                    mock.patch.object(os, "getxattr", side_effect=OSError(95, "")):
                core.write_tag(t, core.COLOR, "blue", s)
                self.assertEqual(core.read_tag(t, core.COLOR, core.Settings()), "blue")

    def test_mount_answers(self):
        for out, where in (("Mounted /dev/sda3 at /media/me/My Disk\n", "/media/me/My Disk"),
                           ("Mounted /dev/sda3 at /run/media/me/X.\n", "/run/media/me/X")):
            with mock.patch.object(core.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=out, stderr="")):
                self.assertEqual(core.open_drive("/dev/sda3"), where)
        said = "Error mounting /dev/sda3: GDBus.Error:org.freedesktop.UDisks2.Error.AlreadyMounted: Device /dev/sda3 is " \
               "already mounted at `/media/me/X'.\n"
        with mock.patch.object(core.subprocess, "run", return_value=mock.Mock(returncode=1, stdout="", stderr=said)):
            self.assertEqual(core.open_drive("/dev/sda3"), "/media/me/X")


class Updates(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(updates.read_feed(b'{"tag_name": "v1.2.3"}'), "1.2.3")
        for bad in (b"[]", b"{}", b'{"tag_name": "latest"}', b'{"tag_name": "v1.2.3; rm"}', b"x"):
            with self.assertRaises(ValueError):
                updates.read_feed(bad)
        self.assertGreater(updates.number("0.10.0"), updates.number("0.9.9"))

    def test_numbers_match_everywhere(self):
        import re
        from smcexplorer import __version__
        root = Path(__file__).resolve().parents[1]
        for name in ("README.md", "docs/index.html"):
            found = set(re.findall(r"smcexplorer_([\d.]+)_all", (root / name).read_text()))
            self.assertEqual(found, {__version__}, name)
        self.assertEqual([p.name for p in (root / "docs/downloads").iterdir()], [f"smcexplorer_{__version__}_all.deb"])

    def test_nothing_released_yet(self):
        error = updates.urllib.error.HTTPError("", 404, "", {}, None)
        with mock.patch.object(updates.urllib.request, "urlopen", side_effect=error):
            self.assertEqual(updates.look(), "")


if __name__ == "__main__":
    unittest.main()
