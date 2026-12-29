"""Editing files as root. Needs to run as root, on a throwaway machine, because it checks owners."""
import os
import pwd
import stat
import tempfile
import unittest
from pathlib import Path

from smcexplorer import ops, root


@unittest.skipUnless(os.geteuid() == 0, "needs root")
class Copies(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.real = Path(self.home.name, "real.conf")
        self.real.write_bytes(b"one\n")
        os.chown(self.real, 0, 4)
        self.real.chmod(0o640)
        who = pwd.getpwnam("nobody")
        self.uid, self.gid = who.pw_uid, who.pw_gid
        self.copy = root.Copy(str(self.real), self.uid, self.gid)
        self.mine = Path(self.copy.copy)

    def tearDown(self):
        self.copy.remove()
        self.home.cleanup()

    def save(self, data, replace=False):
        """The way editors do it: in place, or by swapping in a new file."""
        target = self.mine.with_name("tmp") if replace else self.mine
        target.write_bytes(data)
        os.chown(target, self.uid, self.gid)
        if replace:
            os.replace(target, self.mine)
        else:
            os.utime(target, ns=(1, self.mine.stat().st_mtime_ns + 1000))

    def test_the_copy_is_private(self):
        st = self.mine.stat()
        self.assertEqual((st.st_uid, stat.S_IMODE(st.st_mode)), (self.uid, 0o600))
        self.assertEqual(stat.S_IMODE(self.mine.parent.stat().st_mode), 0o700)
        self.assertEqual(self.copy.sync(), "")

    def test_saving_keeps_owner_and_permissions(self):
        for data, replace in ((b"two\n", False), (b"three\n", True), (b"", False)):
            self.save(data, replace)
            self.assertEqual(self.copy.sync(), "saved")
            self.assertEqual(self.copy.sync(), "")
            st = self.real.stat()
            self.assertEqual((self.real.read_bytes(), st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)), (data, 0, 4, 0o640))
        self.assertEqual(os.listdir(self.home.name), ["real.conf"])

    def test_a_link_is_never_followed(self):
        secret = Path(self.home.name, "secret")
        secret.write_text("secret")
        self.mine.unlink()
        self.mine.symlink_to(secret)
        with self.assertRaises(OSError):
            self.copy.sync()
        self.mine.unlink()
        os.link(secret, self.mine)                  # a hard link to a file that isn't theirs
        with self.assertRaises(ops.Problem):
            self.copy.sync()
        self.assertEqual(self.real.read_bytes(), b"one\n")

    def test_the_real_folder_cannot_be_swapped(self):
        old, other = Path(self.home.name), Path(self.home.name + "-other")
        moved = Path(self.home.name + "-moved")
        other.mkdir()
        (other / "real.conf").write_text("not mine")
        old.rename(moved)
        old.symlink_to(other)
        try:
            self.save(b"two\n")
            self.assertEqual(self.copy.sync(), "saved")
            self.assertEqual(((other / "real.conf").read_text(), (moved / "real.conf").read_text()), ("not mine", "two\n"))
        finally:
            old.unlink()
            moved.rename(old)
            (other / "real.conf").unlink()
            other.rmdir()

    def test_changed_by_something_else(self):
        self.real.write_bytes(b"theirs\n")
        self.save(b"mine\n")
        self.assertEqual(self.copy.sync(), "changed")
        self.assertEqual(self.real.read_bytes(), b"theirs\n")
        self.assertEqual(self.copy.sync(True), "saved")
        self.assertEqual(self.real.read_bytes(), b"mine\n")

    def test_what_cannot_be_edited(self):
        os.mkfifo(self.home.name + "/pipe")
        for bad in (self.home.name, self.home.name + "/pipe", "/dev/null", self.home.name + "/gone"):
            with self.assertRaises(OSError):
                root.Copy(bad, self.uid, self.gid)


class Surroundings(unittest.TestCase):
    def test_only_harmless_settings_reach_root(self):
        env = root.our_env({"DISPLAY": ":1", "LD_PRELOAD": "/x.so", "QT_PLUGIN_PATH": "/x", "PYTHONPATH": "/x", "LANG": "en_US.UTF-8", "PATH": "/x",
                            "XDG_RUNTIME_DIR": "/nowhere", "WAYLAND_DISPLAY": "wayland-0", "QT_SCALE_FACTOR": "1; rm"}, 1000)
        os.rmdir(env["XDG_RUNTIME_DIR"])
        self.assertEqual((env["DISPLAY"], env["LANG"], env["HOME"]), (":1", "en_US.UTF-8", "/root"))
        self.assertFalse({"LD_PRELOAD", "QT_PLUGIN_PATH", "PYTHONPATH", "WAYLAND_DISPLAY", "QT_SCALE_FACTOR"} & env.keys())
        self.assertNotIn("/x", env["PATH"])


if __name__ == "__main__":
    unittest.main()
