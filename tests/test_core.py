import io
import hashlib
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


class Programs(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.folder = Path(self.home.name)

    def tearDown(self):
        self.home.cleanup()

    def app(self, name, **lines):
        path = self.folder / (name.lower().replace(" ", "-") + ".desktop")
        lines = {"Type": "Application", "Name": name, "Exec": "true %F", **lines}
        path.write_text("[Desktop Entry]\n" + "".join(f"{k}={v}\n" for k, v in lines.items()))
        return core.read_app(str(path), path.name)

    def test_which_programs_are_offered(self):
        self.assertTrue(self.app("One").takes)
        self.assertFalse(self.app("Two", Exec="true").takes)          # has no room for files, but is still offered
        self.assertIsNone(self.app("Three", Hidden="true"))
        self.assertIsNone(self.app("Four", NoDisplay="true"))
        self.assertIsNotNone(self.app("Five", NoDisplay="true", MimeType="text/plain;"))
        self.assertIsNone(self.app("Six", Type="Link"))
        self.assertIsNone(self.app("Seven", TryExec="surely-not-here"))

    def test_finding_by_typing(self):
        apps = [self.app("Krita", GenericName="Digital Painting"), self.app("GNU Image Manipulation Program", Exec="gimp-2.10 %U"),
                self.app("Tux Paint"), self.app("Paint Box"), self.app("Kate", Keywords="text;editor;")]
        find = lambda text: [a.name for a in core.find_apps(apps, text)]
        self.assertEqual(find("paint"), ["Paint Box", "Tux Paint", "Krita"])
        self.assertEqual(find("GIMP"), ["GNU Image Manipulation Program"])
        self.assertEqual(find("image gnu"), ["GNU Image Manipulation Program"])
        self.assertEqual(find("editor"), ["Kate"])
        self.assertEqual(find("nothing"), [])

    def test_commands(self):
        tool = self.folder / "my tool"
        tool.write_text("#!/bin/sh\n")
        self.assertIsNone(core.command(f"'{tool}'"))                    # not set up to run
        tool.chmod(0o755)
        found = core.command(f"'{tool}' -n 100%")
        self.assertEqual(core.command_line(found, ["/a b", "/-c"]), [str(tool), "-n", "100%", "/a b", "/-c"])
        self.assertEqual(core.app_of(found.key, {}), found)
        for bad in ("", "surely-not-here", "'", "/etc", str(self.folder)):
            self.assertIsNone(core.command(bad), bad)
        self.assertIsNone(core.app_of("gone.desktop", {}))
        self.assertTrue(core.app_of("term:sh", {}).terminal)

    def test_shortcut_without_room_for_files(self):
        app = self.app("Odd", Exec='env A=1 "/opt/My App/run" --name %c --rate 5%% %k')
        self.assertEqual(core.command_line(app, ["/x y; rm z"]), ["env", "A=1", "/opt/My App/run", "--name", "--rate", "5%", "/x y; rm z"])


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

    def release(self, **changes):
        import json
        file = {"name": "smcexplorer_9.0.0_all.deb", "size": 5, "digest": "sha256:" + hashlib.sha256(b"hello").hexdigest(),
                "browser_download_url": updates.FILES + "9.0.0/smcexplorer_9.0.0_all.deb", **changes}
        return updates.read_file(json.dumps({"tag_name": "9.0.0", "assets": [None, {"name": "other"}, file]}), "9.0.0")

    def test_installer_is_offered_only_if_it_can_be_checked(self):
        self.assertTrue(self.release().url)
        for bad in ({"digest": None}, {"digest": "sha256:12"}, {"size": 0}, {"size": 10**12}, {"name": "smcexplorer_8.0.0_all.deb"},
                    {"browser_download_url": "https://example.com/smcexplorer_9.0.0_all.deb"}):
            found = self.release(**bad)
            self.assertEqual((found, found.url), ("9.0.0", ""), bad)
        self.assertEqual(updates.read_file(b'{"tag_name": "9.0.0"}', "9.0.0").url, "")

    def test_download_is_checked(self):
        import tempfile
        with tempfile.TemporaryDirectory() as home, mock.patch.object(tempfile, "tempdir", home):
            for data, stop, good in ((b"hello", 0, True), (b"hellO", 0, False), (b"hell", 0, False), (b"hello!", 0, False),
                                     (b"hello", 1, False)):
                with mock.patch.object(updates.urllib.request, "urlopen", return_value=io.BytesIO(data)):
                    if good:
                        path = Path(updates.fetch(self.release(), {}))
                        self.assertEqual((path.name, path.read_bytes()), ("smcexplorer_9.0.0_all.deb", b"hello"))
                        path.unlink()
                        path.parent.rmdir()
                    else:
                        with self.assertRaises(updates.Trouble):
                            updates.fetch(self.release(), {"stop": stop})
                self.assertEqual(os.listdir(home), [])

    def test_nothing_released_yet(self):
        error = updates.urllib.error.HTTPError("", 404, "", {}, None)
        with mock.patch.object(updates.urllib.request, "urlopen", side_effect=error):
            self.assertEqual(updates.look(), "")


if __name__ == "__main__":
    unittest.main()
