"""Renaming many at once, choosing a program for good, and adding up space."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from smcexplorer import core, ops


class Names(unittest.TestCase):
    def setUp(self):
        self.box = tempfile.TemporaryDirectory()
        self.dir = Path(self.box.name)
        self.addCleanup(self.box.cleanup)

    def make(self, *names):
        for n in names:
            (self.dir / n).write_text(n)
        return [str(self.dir / n) for n in names]

    def now(self):
        return {p.name: p.read_text() for p in self.dir.iterdir()}

    def test_ways(self):
        items = [("a.jpg", False), ("b.tar.gz", False), ("My.Folder", True)]
        self.assertEqual(ops.new_names(items, "number", "Vacation "), ["Vacation 1.jpg", "Vacation 2.tar.gz", "Vacation 3"])
        self.assertEqual(ops.new_names(items, "number", "V", start=9, zeros=True), ["V 09.jpg", "V 10.tar.gz", "V 11"])
        self.assertEqual(ops.new_names([("IMG_1.JPG", False)], "replace", "img_", r"\1 ", any_case=True), [r"\1 1.JPG"])
        self.assertEqual(ops.new_names([("jpg.jpg", False)], "replace", "jpg", "x"), ["x.jpg"])
        self.assertEqual(ops.new_names([("a.b", False)], "replace", "", "x"), ["a.b"])
        self.assertEqual(ops.new_names([("a.txt", False)], "add", "old ", "-1"), ["old a-1.txt"])

    def test_swap_and_undo(self):
        paths = self.make("1", "2", "3", "keep")
        job = ops.Job()
        ops.rename_many(job, paths[:3], ["2", "3", "1"])
        self.assertEqual(self.now(), {"2": "1", "3": "2", "1": "3", "keep": "keep"})
        self.assertEqual(job.made, [paths[1], paths[2], paths[0]])
        back = ops.Job().run_undo(job.undo)
        self.assertEqual(back.errors, [])
        self.assertEqual(self.now(), {n: n for n in ("1", "2", "3", "keep")})

    def test_shift_along(self):
        paths = self.make("a 1", "a 2", "a 3")
        ops.rename_many(ops.Job(), paths, ["a 2", "a 3", "a 4"])
        self.assertEqual(self.now(), {"a 2": "a 1", "a 3": "a 2", "a 4": "a 3"})

    def test_refuses_whole_set(self):
        paths = self.make("a", "b", "taken")
        for names in (["x", "taken"], ["x", "x"], ["x", ""], ["x", "a/b"]):
            with self.assertRaises(ops.Problem):
                ops.rename_many(ops.Job(), paths[:2], names)
            self.assertEqual(set(self.now()), {"a", "b", "taken"})
        self.assertEqual(set(ops.names_trouble(paths[:2], ["x", "x"])), {0, 1})

    def test_failure_puts_back(self):
        paths, real = self.make("a", "b", "c"), ops.rename_new

        def fail(src, dst):
            if dst.endswith("z"):
                raise PermissionError(13, "no", src)
            real(src, dst)
        with mock.patch.object(ops, "rename_new", fail), self.assertRaises(PermissionError):
            ops.rename_many(ops.Job(), paths, ["x", "y", "z"])
        self.assertEqual(self.now(), {n: n for n in "abc"})


class Room(unittest.TestCase):
    def test_adds_up(self):
        with tempfile.TemporaryDirectory() as d:
            top = Path(d)
            (top / "a/deep").mkdir(parents=True)
            (top / "b").mkdir()
            (top / "a/deep/big").write_bytes(b"x" * 900_000)
            (top / "a/small").write_bytes(b"x" * 9000)
            (top / "b/mid").write_bytes(b"x" * 300_000)
            os.link(top / "b/mid", top / "b/same")
            os.symlink("/usr", top / "b/link")
            s = core.Space(d).measure()
            du = int(subprocess.run(["du", "-s", "-B1", d], capture_output=True, text=True).stdout.split()[0])
            self.assertLessEqual(abs(s.sizes[d] - du), os.lstat(d).st_blocks * 512)
            self.assertEqual([Path(p).name for _, _, p in s.big][:1], ["big"])
            self.assertEqual(s.locked, 0)
            before, gone = s.sizes[d], s.sizes[str(top / "a/deep")]
            s.forget(str(top / "a/deep"))
            self.assertEqual(s.sizes[d], before - gone)
            self.assertNotIn(str(top / "a/deep"), s.inside[str(top / "a")])
            self.assertFalse([b for b in s.big if b[2].endswith("big")])
            own = s.own[str(top / "a")]
            s.forget(str(top / "a/small"))
            self.assertLess(s.own[str(top / "a")], own)

    def test_cannot_open(self):
        with self.assertRaises(OSError):
            core.Space("/nowhere/at all").measure()


class Always(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.dir = Path(box.name)
        env = mock.patch.dict(os.environ, HOME=box.name, XDG_DATA_HOME=f"{box.name}/data", XDG_CONFIG_HOME=f"{box.name}/config")
        env.start()
        self.addCleanup(env.stop)

    def test_typed_program_with_odd_name(self):
        said = self.dir / "said"
        tool = self.dir / 'my "odd" $tool 100%'
        tool.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{said}"\n')
        tool.chmod(0o755)
        file = self.dir / "a file.csv"
        file.write_text("1,2")
        import shlex
        app = core.command(shlex.quote(str(tool)) + " --flag")
        self.assertTrue(core.always(app, "text/csv"))
        subprocess.run(["gio", "open", str(file)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            if said.exists() and said.read_text():
                break
            import time
            time.sleep(.1)
        self.assertEqual(said.read_text().splitlines(), ["--flag", str(file)])

    def test_installed_program(self):
        apps = self.dir / "data/applications"
        apps.mkdir(parents=True)
        (apps / "good.desktop").write_text("[Desktop Entry]\nType=Application\nName=Good\nExec=true %f\nMimeType=image/png;\n")
        app = core.read_app(str(apps / "good.desktop"), "good.desktop")
        self.assertTrue(core.always(app, "image/jpeg"))
        self.assertIn("image/jpeg=good.desktop", (self.dir / "config/mimeapps.list").read_text())
        self.assertEqual(len(list(apps.glob("*.desktop"))), 1)


if __name__ == "__main__":
    unittest.main()
