"""Drives: what they are, and the icon somebody chose for one."""
import unittest

from smcexplorer import core, icons, parts

BLOCKS = [{"path": "/dev/sda", "type": "disk", "size": 5, "children": [
    {"path": "/dev/sda2", "fstype": "ext4", "type": "part", "size": 500, "mountpoints": ["/"], "uuid": "root-id"},
    {"path": "/dev/sda3", "fstype": "ntfs", "type": "part", "size": 300_000_000_000, "mountpoints": [None], "uuid": "WIN"}]},
    {"path": "/dev/sdb", "type": "disk", "size": 8, "rm": True, "children": [
        {"path": "/dev/sdb1", "fstype": "vfat", "label": "STICK", "type": "part", "size": 8, "mountpoints": ["/media/me/STICK"], "uuid": "AB-CD"}]}]


class Drives(unittest.TestCase):
    def test_found(self):
        root, win, stick = core.drives(BLOCKS)
        self.assertEqual((root.device, root.uuid, root.system, root.size, root.key()), ("/dev/sda2", "root-id", "ext4", 500, "system"))
        self.assertEqual((win.kind(), win.key(), win.system), ("Windows drive", "WIN", "ntfs"))
        self.assertEqual((stick.kind(), stick.key(), stick.name), ("Removable drive", "AB-CD", "STICK"))

    def test_same_stick_in_another_port(self):
        import copy
        moved = copy.deepcopy(BLOCKS)
        moved[1]["children"][0].update(path="/dev/sdq1", mountpoints=["/media/me/STICK1"])
        self.assertEqual(core.drives(moved)[2].key(), core.drives(BLOCKS)[2].key())

    def test_look(self):
        stick, s = core.drives(BLOCKS)[2], core.Settings()
        s["drive_icons"] = {"AB-CD": "drive:usb::green"}
        self.assertEqual(parts.drive_look(stick, s), ("usb", icons.COLORS["green"][0], ""))
        s["drive_icons"] = {"AB-CD": "drive:bay:music:red"}
        self.assertEqual(parts.drive_look(stick, s), ("bay", icons.COLORS["red"][0], "music"))
        for bad in ("", "drive:", "drive:nope::red", "drive:usb::nope", "drive:bay:nope:red", "drive:trash::red", "gone.png", "../x.png", 7, None):
            s["drive_icons"] = {"AB-CD": bad}
            self.assertEqual(parts.drive_look(stick, s), ("drive", "#eb6637"), bad)


if __name__ == "__main__":
    unittest.main()
