import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from smcexplorer import ops


def tree(root):
    """Every item under root, with contents."""
    out = {}
    for p in sorted(Path(root).rglob("*")):
        rel = str(p.relative_to(root))
        out[rel] = ("link", os.readlink(p)) if p.is_symlink() else ("dir",) if p.is_dir() else ("file", p.read_bytes())
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("SMC_TEST_DIR"))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.home = self.root / "home"
        self.a, self.b = self.home / "a", self.home / "b"
        self.a.mkdir(parents=True)
        self.b.mkdir()
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_DATA_HOME": str(self.home / ".local/share")})
        env.start()
        self.addCleanup(env.stop)
        (self.a / "one.txt").write_text("one")
        d = self.a / "dir"
        (d / "deep").mkdir(parents=True)
        (d / "x.bin").write_bytes(os.urandom(3_000_000))
        (d / "deep" / "é ünï.txt").write_text("deep")
        (d / "link").symlink_to("x.bin")
        (d / "broken").symlink_to("/nowhere")

    def transfer(self, src, dst, move=False, answer=None, **kw):
        ask = (lambda *a: answer) if answer else None
        return ops.Job(ask=ask, **kw).transfer([str(s) for s in src], str(dst), move)

    def no_parts(self):
        self.assertFalse([p for p in self.root.rglob(ops.PART + "*")])


class Copy(Base):
    def test_copy_tree(self):
        before = tree(self.a)
        os.utime(self.a / "dir/x.bin", (1e9, 1e9))
        job = self.transfer([self.a / "dir", self.a / "one.txt"], self.b)
        self.assertEqual(job.errors, [])
        self.assertEqual(tree(self.a), before)
        self.assertEqual(tree(self.b), before)
        self.assertEqual((self.b / "dir/x.bin").stat().st_mtime, 1e9)
        self.assertEqual(job.done, job.total)
        self.no_parts()

    def test_same_folder_makes_numbered_copy(self):
        self.transfer([self.a / "one.txt"], self.a)
        self.transfer([self.a / "one.txt", self.a / "dir"], self.a)
        self.assertTrue((self.a / "one (2).txt").exists() and (self.a / "one (3).txt").exists())
        self.assertEqual(tree(self.a / "dir"), tree(self.a / "dir (2)"))

    def test_conflicts(self):
        (self.b / "one.txt").write_text("other")
        self.transfer([self.a / "one.txt"], self.b, answer="skip")
        self.assertEqual((self.b / "one.txt").read_text(), "other")
        self.transfer([self.a / "one.txt"], self.b, answer="both")
        self.assertEqual((self.b / "one (2).txt").read_text(), "one")
        job = self.transfer([self.a / "one.txt"], self.b, answer="replace")
        self.assertEqual((self.b / "one.txt").read_text(), "one")
        self.assertEqual([Path(i.file).read_text() for i in ops.list_trash()], ["other"])
        ops.Job().run_undo(job.undo)
        self.assertEqual((self.b / "one.txt").read_text(), "other")

    def test_never_overwrites_without_an_answer(self):
        (self.b / "one.txt").write_text("other")
        self.transfer([self.a / "one.txt"], self.b)
        self.assertEqual((self.b / "one.txt").read_text(), "other")

    def test_merge_and_undo(self):
        (self.b / "dir").mkdir()
        (self.b / "dir/x.bin").write_text("mine")
        (self.b / "dir/own").write_text("own")
        a0, b0 = tree(self.a), tree(self.b)
        for move in (False, True):
            job = self.transfer([self.a / "dir"], self.b, move, answer="replace")
            self.assertEqual(job.errors, [])
            self.assertEqual((self.b / "dir/own").read_text(), "own")
            self.assertEqual((self.b / "dir/x.bin").read_bytes(), a0["dir/x.bin"][1])
            self.assertEqual((self.a / "dir").exists(), not move)
            back = ops.Job().run_undo(job.undo)
            self.assertEqual(back.errors, [])
            self.assertEqual((tree(self.a), tree(self.b)), (a0, b0))

    def test_into_itself(self):
        for move in (False, True):
            before = tree(self.a)
            job = self.transfer([self.a / "dir"], self.a / "dir/deep", move)
            self.assertIn("inside itself", job.errors[0])
            self.assertEqual(tree(self.a), before)
        (self.b / "sneaky").symlink_to(self.a / "dir")
        self.assertTrue(self.transfer([self.a / "dir"], self.b / "sneaky", True).errors)
        self.assertTrue((self.a / "dir/x.bin").exists())

    def test_cancel_leaves_nothing_half_done(self):
        for move in (False, True):
            job = ops.Job()
            job.progress = lambda *a: setattr(job, "cancelled", True)
            with mock.patch.object(ops, "rename_new", side_effect=self.exdev_on_move) if move else mock.MagicMock():
                job.transfer([str(self.a / "dir")], str(self.b), move)
            self.assertEqual(tree(self.b), {})
            self.assertTrue((self.a / "dir/x.bin").exists())
            self.no_parts()

    real_rename = staticmethod(ops.rename_new)

    def exdev_on_move(self, src, dst):
        if os.path.dirname(src) != os.path.dirname(dst):
            raise OSError(18, "cross-device")
        self.real_rename(src, dst)

    def test_full_drive(self):
        with mock.patch.object(ops.shutil, "disk_usage", return_value=mock.Mock(free=10)):
            with self.assertRaisesRegex(ops.Problem, "free space"):
                self.transfer([self.a / "dir"], self.b)
        with mock.patch.object(ops.Job, "_tick", side_effect=OSError(28, "full")):
            job = self.transfer([self.a / "dir"], self.b)
        self.assertEqual(job.errors, ["The drive is full."])
        self.assertEqual(tree(self.b), {})

    def test_special_and_unreadable_files(self):
        os.mkfifo(self.a / "dir/pipe")
        job = self.transfer([self.a / "dir"], self.b)
        self.assertEqual(len(job.errors), 1)
        self.assertTrue((self.b / "dir/x.bin").exists())
        self.assertFalse((self.b / "dir/pipe").exists())

    def test_sparse_stays_sparse(self):
        big = self.a / "disk.img"
        with open(big, "wb") as f:
            f.write(b"start")
            f.truncate(50_000_000)
        self.transfer([big], self.b)
        self.assertEqual((self.b / "disk.img").read_bytes(), big.read_bytes())
        self.assertLess((self.b / "disk.img").stat().st_blocks * 512, 10_000_000)

    def test_read_only_folder(self):
        os.chmod(self.a / "dir/deep", 0o555)
        self.transfer([self.a / "dir"], self.b)
        self.assertEqual(stat.S_IMODE((self.b / "dir/deep").stat().st_mode), 0o555)
        for d in (self.a, self.b):
            os.chmod(d / "dir/deep", 0o755)


class Move(Base):
    def test_move_and_undo(self):
        a0 = tree(self.a)
        job = self.transfer([self.a / "dir", self.a / "one.txt"], self.b, True)
        self.assertEqual((tree(self.a), tree(self.b), job.errors), ({}, a0, []))
        ops.Job().run_undo(job.undo)
        self.assertEqual((tree(self.a), tree(self.b)), (a0, {}))

    def cross(self):
        return mock.patch.object(ops, "rename_new", side_effect=lambda s, d: Copy.exdev_on_move(self, s, d))

    real_rename = staticmethod(ops.rename_new)

    def test_to_other_drive_and_undo(self):
        a0 = tree(self.a)
        with self.cross():
            job = self.transfer([self.a / "dir"], self.b, True)
            self.assertEqual(job.errors, [])
            self.assertFalse((self.a / "dir").exists())
            self.assertEqual(tree(self.b), {k: v for k, v in a0.items() if k != "one.txt"})
            ops.Job().run_undo(job.undo)
        self.assertEqual((tree(self.a), tree(self.b)), (a0, {}))

    def test_original_kept_if_anything_fails(self):
        a0 = tree(self.a)
        os.mkfifo(self.a / "dir/pipe")
        with self.cross():
            job = self.transfer([self.a / "dir"], self.b, True)
        self.assertTrue(any("original was left" in e for e in job.errors))
        os.unlink(self.a / "dir/pipe")
        self.assertEqual(tree(self.a), a0)

    def test_original_kept_if_copy_differs(self):
        real = ops.Job._copy_file

        def short(job, src, dst):
            real(job, src, dst)
            if src.endswith("x.bin"):
                os.truncate(dst, 100)
        a0 = tree(self.a)
        with self.cross(), mock.patch.object(ops.Job, "_copy_file", short):
            job = self.transfer([self.a / "dir"], self.b, True)
        self.assertIn("didn't match", job.errors[0])
        self.assertEqual((tree(self.a), tree(self.b)), (a0, {}))
        self.no_parts()

    def test_file_changed_during_copy(self):
        def grow(*_):
            with open(self.a / "dir/x.bin", "ab") as f:
                f.write(b"more")
        with self.cross():
            job = ops.Job(progress=grow).transfer([str(self.a / "dir/x.bin")], str(self.b), True)
        self.assertIn("changed while", job.errors[0])
        self.assertTrue((self.a / "dir/x.bin").exists())
        self.assertEqual(tree(self.b), {})

    def test_same_folder_is_a_no_op(self):
        before = tree(self.a)
        self.transfer([self.a / "one.txt"], self.a, True)
        self.assertEqual(tree(self.a), before)

    def test_failed_replace_puts_old_file_back(self):
        (self.b / "one.txt").write_text("other")
        real = ops.rename_new

        def fail(s, d):
            if s == str(self.a / "one.txt"):
                raise OSError(5, "bad disk")
            real(s, d)
        with mock.patch.object(ops, "rename_new", side_effect=fail):
            job = self.transfer([self.a / "one.txt"], self.b, True, answer="replace")
        self.assertEqual(len(job.errors), 1)
        self.assertEqual((self.b / "one.txt").read_text(), "other")
        self.assertEqual((self.a / "one.txt").read_text(), "one")

    def test_missing_source(self):
        self.assertIn("no longer there", self.transfer([self.a / "gone"], self.b, True).errors[0])

    def test_protected(self):
        for path in (self.home, self.root, "/usr", "/", "/proc"):
            with self.assertRaises(ops.Problem):
                ops.protect(str(path))
        self.assertTrue(ops.Job().trash_all([str(self.home)]).errors)
        self.assertTrue(self.a.exists())


class Rename(Base):
    def test_rename(self):
        new, undo = ops.rename(str(self.a / "one.txt"), "two.txt")
        self.assertEqual(Path(new).read_text(), "one")
        ops.Job().run_undo(undo)
        self.assertTrue((self.a / "one.txt").exists())

    def test_refuses(self):
        (self.a / "two").write_text("2")
        (self.a / "empty").mkdir()
        for name in ("two", "empty", "", "  ", "..", "a/b", "x" * 300):
            with self.assertRaises(ops.Problem):
                ops.rename(str(self.a / ("dir" if name == "empty" else "one.txt")), name)
        self.assertEqual((self.a / "two").read_text(), "2")

    def test_no_replace_without_kernel_help(self):
        with mock.patch.object(ops, "_renameat2", None):
            (self.a / "two").write_text("2")
            with self.assertRaises(FileExistsError):
                ops.rename_new(self.a / "one.txt", self.a / "two")

    def test_new_items(self):
        p1, _ = ops.new_folder(str(self.a))
        p2, _ = ops.new_folder(str(self.a))
        self.assertEqual([os.path.basename(p) for p in (p1, p2)], ["New folder", "New folder (2)"])
        p3, undo = ops.new_file(str(self.a), "Note.txt", b"hi")
        ops.Job().run_undo(undo)
        self.assertFalse(os.path.exists(p3))
        self.assertEqual(ops.free_name(str(self.a), "a.tar.gz"), str(self.a / "a.tar.gz"))
        self.assertEqual(ops.split_name("a.tar.gz"), ("a", ".tar.gz"))


class Trash(Base):
    def test_round_trip(self):
        a0 = tree(self.a)
        job = ops.Job().trash_all([str(self.a / "dir"), str(self.a / "one.txt")])
        self.assertEqual(tree(self.a), {})
        self.assertEqual({i.original for i in ops.list_trash()}, {str(self.a / "dir"), str(self.a / "one.txt")})
        self.assertLess(abs(ops.list_trash()[0].deleted - time.time()), 5)
        ops.Job().run_undo(job.undo)
        self.assertEqual(tree(self.a), a0)
        self.assertEqual(ops.list_trash(), [])

    def test_same_names_and_odd_names(self):
        for n in ("x", "x"):
            (self.a / n).write_text(n)
            ops.trash(str(self.a / n))
        odd = "100% ü\n[x]=y.txt"
        (self.a / odd).write_text("odd")
        ops.trash(str(self.a / odd))
        self.assertEqual(sorted(i.name for i in ops.list_trash()), sorted(["x", "x", odd]))
        ops.Job().restore_all(ops.list_trash())
        self.assertEqual((self.a / odd).read_text(), "odd")
        self.assertTrue((self.a / "x (2)").exists())

    def test_very_long_names(self):
        for name in ("n" * 250 + ".txt", "a." + "e" * 250):
            (self.a / name).write_text("x")
            item = ops.trash(str(self.a / name))
            self.assertEqual(os.path.basename(ops.restore(item)), name)

    def test_link_is_trashed_not_its_target(self):
        (self.b / "l").symlink_to(self.a)
        item = ops.trash(str(self.b / "l"))
        self.assertTrue((self.a / "one.txt").exists())
        ops.delete_for_good(item)
        self.assertTrue((self.a / "one.txt").exists())
        self.assertFalse(os.path.lexists(item.file))

    def test_delete_for_good_only_in_trash(self):
        bad = ops.TrashItem(str(self.a / "one.txt"), str(self.a / "i"), "x", 0)
        with self.assertRaises(ops.Problem):
            ops.delete_for_good(bad)
        (self.a / "files").mkdir()
        (self.a / "files/f").write_text("")
        with self.assertRaises(ops.Problem):
            ops.delete_for_good(ops.TrashItem(str(self.a / "files/f"), str(self.a / "info/f"), "x", 0))
        os.chmod(self.a / "dir/deep", 0o555)
        item = ops.trash(str(self.a / "dir"))
        ops.delete_for_good(item)
        self.assertFalse(os.path.exists(item.file) or os.path.exists(item.info))

    def test_restore_when_folder_is_gone(self):
        ops.trash(str(self.a / "dir/deep/é ünï.txt"))
        ops.trash(str(self.a / "dir"))
        item = next(i for i in ops.list_trash() if i.name.startswith("é"))
        self.assertEqual(Path(ops.restore(item)).read_text(), "deep")

    def test_trash_inside_trash(self):
        item = ops.trash(str(self.a / "one.txt"))
        with self.assertRaises(ops.Problem):
            ops.trash(item.file)


@unittest.skipUnless(os.environ.get("SMC_OTHER_DRIVE"), "needs a second drive")
class RealSecondDrive(Base):
    """Run with SMC_OTHER_DRIVE set to an empty, throwaway mounted drive."""

    def setUp(self):
        super().setUp()
        self.other = Path(tempfile.mkdtemp(dir=os.environ["SMC_OTHER_DRIVE"])).resolve()
        self.addCleanup(ops._force_remove, str(self.other))
        for n in ("link", "broken"):                    # USB sticks can't hold links
            (self.a / "dir" / n).unlink()

    def test_move_there_and_back(self):
        a0 = tree(self.a)
        job = self.transfer([self.a / "dir", self.a / "one.txt"], self.other, True)
        self.assertEqual(job.errors, [])
        self.assertEqual((tree(self.a), tree(self.other)), ({}, a0))
        back = ops.Job().run_undo(job.undo)
        self.assertEqual(back.errors, [])
        self.assertEqual((tree(self.a), tree(self.other)), (a0, {}))

    def test_trash_on_the_drive(self):
        self.transfer([self.a / "dir"], self.other)
        o0 = tree(self.other)
        top = os.environ["SMC_OTHER_DRIVE"]
        item = ops.trash(str(self.other / "dir"))
        self.assertTrue(item.file.startswith(top))
        found = [i for i in ops.list_trash([top]) if i.original == str(self.other / "dir")]
        self.assertEqual(len(found), 1)
        ops.restore(found[0])
        self.assertEqual(tree(self.other), o0)

    def test_change_capitals(self):
        (self.other / "photo.jpg").write_text("p")
        ops.rename(str(self.other / "photo.jpg"), "Photo.JPG")
        self.assertEqual(os.listdir(self.other), ["Photo.JPG"])


if __name__ == "__main__":
    unittest.main()
