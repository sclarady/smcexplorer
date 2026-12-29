import gzip
import io
import os
import random
import shutil
import subprocess
import tarfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from smcexplorer import archives, ops
from tests.test_ops import Base, tree

have = lambda tool: unittest.skipUnless(shutil.which(tool), f"needs {tool}")


class Archives(Base):
    def pack(self, names=("dir", "one.txt"), name="Stuff.zip"):
        job = ops.Job()
        return archives.compress(job, [str(self.a / n) for n in names], str(self.a), name), job

    def extract(self, path, password="", job=None):
        job = job or ops.Job()
        return Path(archives.extract(job, str(path), str(self.b), password)), job

    def refused(self, path, words, error=ops.Problem, **kw):
        before = tree(self.b)
        with self.assertRaisesRegex(error, words):
            self.extract(path, **kw)
        self.assertEqual(tree(self.b), before)
        self.no_parts()

    def test_round_trip(self):
        (self.a / "dir/empty").mkdir()
        os.chmod(self.a / "one.txt", 0o755)
        os.utime(self.a / "one.txt", (1e9, 1e9))
        (self.a / "dir/broken").unlink()            # it points outside, so extracting would rightly drop it
        before = tree(self.a)
        path, job = self.pack()
        self.assertEqual((job.errors, job.done), ([], job.total))
        self.assertEqual({k: v for k, v in tree(self.a).items() if k != "Stuff.zip"}, before)
        self.assertEqual(subprocess.run(["python3", "-m", "zipfile", "-t", path], capture_output=True).returncode, 0)
        made, job = self.extract(path)
        self.assertEqual((made.name, job.errors), ("Stuff", []))
        self.assertEqual(tree(made), before)
        self.assertEqual((made / "one.txt").stat().st_mtime, 1e9)
        self.assertTrue(os.access(made / "one.txt", os.X_OK) and not os.access(made / "dir/x.bin", os.X_OK))
        self.no_parts()

    def test_single_folder_isn_t_doubled_and_nothing_overwritten(self):
        path, _ = self.pack(["dir"], "Other.zip")
        (self.b / "dir").mkdir()
        (self.b / "dir/mine").write_text("mine")
        made, job = self.extract(path)
        self.assertEqual(made.name, "dir (2)")
        self.assertEqual((self.b / "dir/mine").read_text(), "mine")
        ops.Job().run_undo(job.undo)
        self.assertFalse(made.exists())
        again, _ = self.pack(["dir"], "Other.zip")
        self.assertEqual(os.path.basename(again), "Other (2).zip")

    def test_tars_and_single_files(self):
        (self.a / "dir/broken").unlink()
        want = {k: v for k, v in tree(self.a).items()}
        for end, mode in ((".tar", "w"), (".tar.gz", "w:gz"), (".tgz", "w:gz"), (".tar.xz", "w:xz"), (".tar.bz2", "w:bz2")):
            path = self.home / ("T" + end)
            with tarfile.open(path, mode) as t:
                for n in ("dir", "one.txt"):
                    t.add(self.a / n, n)
            made, job = self.extract(path)
            self.assertEqual((job.errors, tree(made)), ([], want), end)
        (self.home / "note.txt.gz").write_bytes(gzip.compress(b"hello"))
        self.assertEqual(self.extract(self.home / "note.txt.gz")[0].read_text(), "hello")

    def test_nothing_escapes(self):
        evil = self.home / "evil.zip"
        with zipfile.ZipFile(evil, "w") as z:
            z.writestr("../../up.txt", "x")
            z.writestr("/abs.txt", "x")
            z.writestr("ok/fine.txt", "x")
            link = zipfile.ZipInfo("ok/out")
            link.create_system, link.external_attr = 3, 0o120777 << 16
            z.writestr(link, "../../../..")
            z.writestr("ok/out/through.txt", "x")
        made, job = self.extract(evil)
        everything = {p.name for p in self.root.rglob("*")}
        self.assertEqual({str(p.relative_to(made)) for p in made.rglob("*") if p.is_file()},
                         {"up.txt", "abs.txt", "ok/fine.txt", "ok/out/through.txt"})
        self.assertFalse(any(p.is_symlink() for p in made.rglob("*")))
        self.assertIn("up.txt", everything)
        self.assertFalse((self.root / "up.txt").exists() or (self.home / "up.txt").exists() or Path("/abs.txt").exists())
        evil = self.home / "evil.tar"
        with tarfile.open(evil, "w") as t:
            for name in ("../../up.txt", "good.txt"):
                i = tarfile.TarInfo(name)
                i.size = 1
                t.addfile(i, io.BytesIO(b"x"))
            for name, to in (("abs", "/etc"), ("rel", "../../..")):
                i = tarfile.TarInfo(name)
                i.type, i.linkname = tarfile.SYMTYPE, to
                t.addfile(i)
        made, job = self.extract(evil)
        self.assertEqual((made.name, len(job.errors)), ("good.txt", 3))

    def test_damaged(self):
        path, _ = self.pack()
        data = Path(path).read_bytes()
        bad = self.home / "bad.zip"
        bad.write_bytes(data[:len(data) // 2])
        self.refused(bad, "damaged")
        flipped = bytearray(data)
        for i in random.Random(1).sample(range(200, 2_000_000), 500):
            flipped[i] ^= 0xFF
        bad.write_bytes(flipped)
        self.refused(bad, "damaged")
        for end, mode in ((".tar.gz", "w:gz"), (".tar.xz", "w:xz"), (".tar.bz2", "w:bz2")):
            whole = io.BytesIO()
            with tarfile.open(fileobj=whole, mode=mode) as t:
                t.add(self.a / "dir", "dir")
            bad = self.home / ("bad" + end)
            bad.write_bytes(whole.getvalue()[:-200_000])
            self.refused(bad, "damaged")
        for name in ("e.zip", "e.tar.gz", "e.gz", "e.xz", "e.bz2", "e.7z", "e.rar", "e.iso"):
            (self.home / name).write_bytes(b"this is not an archive at all" * 50)
            self.refused(self.home / name, "damaged")

    def test_stop_and_full_drive(self):
        path, _ = self.pack()
        for act in (lambda j: self.extract(path, job=j),
                    lambda j: archives.compress(j, [str(self.a / "dir")], str(self.b), "x.zip")):
            job = ops.Job()
            job.progress = lambda *a, j=job: setattr(j, "cancelled", True)
            with self.assertRaises(ops.Cancelled):
                act(job)
            self.assertEqual(tree(self.b), {})
            self.no_parts()
        with mock.patch.object(archives.shutil, "disk_usage", return_value=mock.Mock(free=10)):
            self.refused(path, "free space")

    def test_odd_names(self):
        path = self.home / "n.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("a/ü.txt", "1")
            z.writestr("a/same.txt", "1")
            i = zipfile.ZipInfo("a\\win\\b.txt")
            i.filename, i.create_system = "a\\win\\b.txt", 0
            z.writestr(i, "2")
            z.writestr("__MACOSX/a/._x", "junk")
        made, _ = self.extract(path)
        self.assertEqual(sorted(k for k, v in tree(made).items() if v[0] == "file"), ["same.txt", "win/b.txt", "ü.txt"])
        bad = os.fsencode(self.a / "dir") + b"/caf\xe9.txt"
        with open(bad, "wb") as f:
            f.write(b"x")
        _, job = self.pack(["dir"], "odd.zip")
        self.assertEqual(job.errors, [])

    def test_unreadable_things_are_reported(self):
        os.mkfifo(self.a / "dir/pipe")
        path, job = self.pack()
        self.assertEqual(len(job.errors), 1)
        with zipfile.ZipFile(path) as z:
            self.assertIn("dir/x.bin", z.namelist())

    @have("7z")
    def test_passwords(self):
        for name, extra in (("p.7z", []), ("h.7z", ["-mhe=on"]), ("aes.zip", ["-tzip", "-mem=AES256"]), ("old.zip", ["-tzip"])):
            path = self.home / name
            secret = "sésame x" if name.endswith("7z") else "sesame x"
            subprocess.run(["7z", "a", "-p" + secret, *extra, str(path), "one.txt"], cwd=self.a, check=True,
                           stdout=subprocess.DEVNULL)
            for password, wrong in (("", False), ("nope", True)):
                with self.assertRaises(archives.NeedPassword) as e:
                    self.extract(path, password)
                self.assertEqual(e.exception.wrong, wrong)
                self.assertEqual(tree(self.b), {})
            made, _ = self.extract(path, secret)
            self.assertEqual(made.read_text(), "one")
            made.unlink()

    @have("7z")
    def test_7z(self):
        subprocess.run(["7z", "a", str(self.home / "s.7z"), "dir/x.bin", "one.txt"], cwd=self.a, check=True,
                       stdout=subprocess.DEVNULL)
        made, _ = self.extract(self.home / "s.7z")
        self.assertEqual((made / "dir/x.bin").read_bytes(), (self.a / "dir/x.bin").read_bytes())

    @have("bsdtar")
    def test_iso_and_zst(self):
        for name in ("s.iso", "s.tar.zst"):
            made = ["bsdtar", "-c", "-a", "-f", str(self.home / name), "dir/x.bin", "one.txt"]
            subprocess.run(made if "zst" in name else made[:2] + ["--format=iso9660"] + made[3:], cwd=self.a, check=True)
            out, job = self.extract(self.home / name)
            self.assertEqual((out / "dir/x.bin").read_bytes(), (self.a / "dir/x.bin").read_bytes())
            self.assertTrue(os.access(out / "dir", os.W_OK))
            ops.rename(str(out / "dir"), "moved")

    @have("7z")
    def test_locked(self):
        (self.a / "dir/broken").unlink()
        (self.a / "[a] @x*?.txt").write_text("odd")
        before = tree(self.a)
        names = [str(self.a / n) for n in sorted(os.listdir(self.a))]
        for older in (False, True):
            job = ops.Job()
            path = archives.compress_locked(job, names, str(self.a), "Locked.zip", 'pa ss"\\1', older)
            self.assertEqual((job.errors, job.done), ([], job.total))
            self.no_parts()
            with zipfile.ZipFile(path) as z:
                self.assertTrue(all(i.flag_bits & 1 for i in z.infolist() if i.file_size))
                self.assertEqual(99 in {i.compress_type for i in z.infolist()}, not older)        # 99 is AES
            self.refused(path, "", archives.NeedPassword)
            self.refused(path, "", archives.NeedPassword, password="wrong")
            made, job = self.extract(path, 'pa ss"\\1')
            self.assertEqual((tree(made), job.errors), (before, []))
            os.unlink(path)

    @have("7z")
    def test_locked_refusals(self):
        before = tree(self.a)
        (self.home / "b2").mkdir()
        (self.home / "b2/one.txt").write_text("x")
        one = str(self.a / "one.txt")
        for sources, password in (([one], ""), ([one], "\u00e9"), ([one], "a\nb"), ([one], "x" * 100), ([str(self.a / "gone")], "a"),
                                  ([one, str(self.home / "b2/one.txt")], "a")):
            with self.assertRaises(ops.Problem):
                archives.compress_locked(ops.Job(), sources, str(self.a), "L.zip", password)
        job = ops.Job()
        job.cancelled = True
        with self.assertRaises(ops.Cancelled):
            archives.compress_locked(job, [one], str(self.a), "L.zip", "a")
        self.assertEqual(tree(self.a), before)
        self.no_parts()

    def test_missing_helper(self):
        (self.home / "x.7z").write_bytes(b"7z")
        with mock.patch.dict(os.environ, PATH="/nowhere"):
            self.refused(self.home / "x.7z", "7zip")

    def test_endings(self):
        self.assertEqual([archives.ending(n) for n in ("A.ZIP", "a.tar.gz", "a.gz", "a.txt", ".zip", "a.tar.zst")],
                         [".zip", ".tar.gz", ".gz", "", "", ".tar.zst"])


if __name__ == "__main__":
    unittest.main()
