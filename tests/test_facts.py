"""Permissions, checksums and details."""
import hashlib
import os
import shutil
import stat
import struct
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from smcexplorer import core, facts, ops


def mode(p):
    return stat.S_IMODE(os.lstat(p).st_mode)


class Box(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.dir = Path(box.name)

    def file(self, name, data=b"x", how=0o644):
        p = self.dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        p.chmod(how)
        return str(p)

    def of(self, path):
        return dict(facts.details(core.make_entry(path, os.path.basename(path), core.Settings())))


class Permissions(Box):
    def test_modes(self):
        m = facts.new_mode
        self.assertEqual(m(0o644, False, {}, True), 0o755)
        self.assertEqual(m(0o600, False, {}, True), 0o700)
        self.assertEqual(m(0o755, False, {}, False), 0o644)
        self.assertEqual(m(0o644, False, {"others": 0}), 0o640)
        self.assertEqual(m(0o755, False, {"group": 2, "others": 0}), 0o770)
        self.assertEqual(m(0o755, True, {"group": 2, "others": 0}), 0o770)
        self.assertEqual(m(0o1777, True, {"others": 1}), 0o1775)
        self.assertEqual(m(0o755, True, {}, False), 0o755)
        for folder, all_ in ((True, (0o700, 0o755, 0o777)), (False, (0o600, 0o644, 0o755, 0o666))):
            for old in all_:
                now = {w: facts.level(old, s, folder) for w, s in facts.WHO}
                self.assertEqual(m(old, folder, now), old)
        self.assertIsNone(facts.level(0o744, 3, True))

    def test_inside_and_undo(self):
        a, tool, deep = self.file("d/a"), self.file("d/tool", how=0o755), self.file("d/sub/deep", how=0o600)
        out = self.file("outside")
        os.symlink(out, self.dir / "d/link")
        os.symlink(self.dir, self.dir / "d/up")
        top, sub = str(self.dir / "d"), str(self.dir / "d/sub")
        before = {p: mode(p) for p in (a, tool, deep, top, sub, out, str(self.dir))}
        job = ops.Job()
        facts.set_modes(job, [top], {"group": 2, "others": 0}, None, True)
        self.assertEqual(job.errors, [])
        self.assertEqual([oct(mode(p)) for p in (top, sub, a, tool, deep, out)], ["0o770", "0o770", "0o660", "0o770", "0o660", "0o644"])
        self.assertEqual(ops.Job().run_undo(job.undo).errors, [])
        self.assertEqual({p: mode(p) for p in before}, before)

    def test_only_top(self):
        a = self.file("d/a")
        facts.set_modes(ops.Job(), [str(self.dir / "d")], {"others": 0})
        self.assertEqual(mode(a), 0o644)

    def test_link_changes_its_file(self):
        a = self.file("a")
        os.symlink(a, self.dir / "l")
        facts.set_modes(ops.Job(), [str(self.dir / "l")], {}, True)
        self.assertEqual(mode(a), 0o755)

    def test_not_mine(self):
        if os.geteuid():
            self.skipTest("needs root")
        a = self.file("a")
        self.dir.chmod(0o755)
        code = f"import sys; sys.path.insert(0,{str(Path(__file__).parents[1])!r}); from smcexplorer import facts, ops; import os; " \
               f"os.setuid(65534); j=ops.Job(); facts.set_modes(j,[{a!r}],{{}},True); print(j.errors)"
        said = subprocess.run(["python3", "-c", code], capture_output=True, text=True)
        self.assertIn("belongs to someone else", said.stdout, said.stderr)
        self.assertEqual(mode(a), 0o644)

    def test_program(self):
        self.assertEqual(facts.program(shutil.which("true")), "program")
        self.assertEqual(facts.program(self.file("s", b"#!/bin/sh\n")), "script")
        self.assertEqual(facts.program(self.file("t", b"hello", 0o755)), "")
        self.assertEqual(facts.program(self.file("short", b"\x7fELF")), "")
        self.assertEqual(facts.program(str(self.dir)), "")
        os.mkfifo(self.dir / "pipe")
        self.assertEqual(facts.program(str(self.dir / "pipe")), "")


class Sums(Box):
    def test_sums(self):
        data = os.urandom(9_000_000)
        p = self.file("big", data)
        for kind, name in (("MD5", "md5"), ("SHA-1", "sha1"), ("SHA-256", "sha256"), ("SHA-512", "sha512")):
            self.assertEqual(facts.checksum(p, kind), hashlib.new(name, data).hexdigest())
        self.assertIsNone(facts.checksum(p, "MD5", lambda share: False))
        self.assertEqual(facts.checksum(self.file("empty", b""), "MD5"), "d41d8cd98f00b204e9800998ecf8427e")

    def test_pasted(self):
        h = "AB" * 32
        for text in (h, f" {h}\n", f"{h} *file.iso", f"sha256:{h}", f"SHA256 (file.iso) = {h}"):
            self.assertEqual(facts.read_sum(text), ("SHA-256", h.lower()), text)
        self.assertEqual(facts.read_sum("0" * 32)[0], "MD5")
        for text in ("", "hello", "ab" * 30, "zz" * 32):
            self.assertIsNone(facts.read_sum(text))


class Details(Box):
    def exif(self, end):
        """A TIFF block with a camera, a time, settings and a place."""
        E = "<" if end == b"II" else ">"
        head, blocks = end + struct.pack(E + "HI", 42, 8), []

        def table(at, rows):
            body, extra, after = b"", b"", at + 2 + 12 * len(rows) + 4
            for tag, kind, count, data in rows:
                if len(data) > 4:
                    body += struct.pack(E + "HHII", tag, kind, count, after + len(extra))
                    extra += data
                else:
                    body += struct.pack(E + "HHI", tag, kind, count) + data.ljust(4, b"\0")
            return struct.pack(E + "H", len(rows)) + body + b"\0" * 4 + extra
        r = lambda *v: struct.pack(E + "II" * (len(v) // 2), *v)
        text = lambda s: (2, len(s) + 1, s.encode() + b"\0")
        rows = lambda more, place: [(271, *text("Canon")), (272, *text("Canon EOS R6")), (34665, 4, 1, struct.pack(E + "I", more)),
                                    (34853, 4, 1, struct.pack(E + "I", place))]
        first = len(table(8, rows(0, 0)))
        more = table(8 + first, [(33434, 5, 1, r(1, 250)), (33437, 5, 1, r(28, 10)), (34855, 3, 1, struct.pack(E + "H", 400)),
                                 (36867, *text("2026:07:04 21:05:09")), (37386, 5, 1, r(50, 1))])
        place = table(8 + first + len(more), [(1, *text("N")), (2, 5, 3, r(42, 1, 19, 1, 48, 1)), (3, *text("W")), (4, 5, 3, r(83, 1, 2, 1, 24, 1))])
        return head + table(8, rows(8 + first, 8 + first + len(more))) + more + place

    def test_photo(self):
        for end in (b"II", b"MM"):
            block = b"Exif\0\0" + self.exif(end)
            p = self.file("p.jpg", b"\xff\xd8\xff\xe0\0\x04ab\xff\xe1" + struct.pack(">H", len(block) + 2) + block + b"\xff\xda")
            d = self.of(p)
            self.assertEqual(d["Taken"], "7/4/2026 9:05 PM")
            self.assertEqual(d["Camera"], "Canon EOS R6")
            self.assertEqual(d["Settings"], "1/250 s, f/2.8, ISO 400, 50 mm")
            self.assertEqual(d["Where it was taken"], "42.33000, -83.04000")

    def test_damaged_photo(self):
        good = b"\xff\xd8\xff\xe1\x01\xf0Exif\0\0" + self.exif(b"II")
        for cut in range(0, len(good), 3):
            self.of(self.file("c.jpg", good[:cut]))
            broken = bytearray(good)
            broken[cut] ^= 0xff
            self.of(self.file("b.jpg", bytes(broken)))

    def test_others(self):
        self.assertEqual(self.of(self.file("a.txt", b"one two\nthree\n"))["Lines"], "2")
        with zipfile.ZipFile(self.dir / "z.zip", "w") as z:
            z.writestr("a", "x" * 5000)
            z.writestr("d/", "")
        self.assertEqual(self.of(str(self.dir / "z.zip"))["Inside"], "1 file, 5 KB when extracted")
        with zipfile.ZipFile(self.dir / "l.docx", "w") as z:
            z.writestr("docProps/core.xml", '<c xmlns:d="x"><d:title>Hello</d:title><d:creator>Shawn</d:creator></c>')
            z.writestr("docProps/app.xml", "<P><Pages>3</Pages></P>")
        d = self.of(str(self.dir / "l.docx"))
        self.assertEqual((d["Title"], d["Author"], d["Pages"]), ("Hello", "Shawn", "3"))
        for name in ("x.docx", "x.zip", "x.pdf", "x.mp3", "x.png", "x.deb", "x"):
            self.assertIn("Kind", self.of(self.file(name, b"not that at all")))
        self.assertEqual(self.of(self.file("run.sh", b"#!/bin/sh\n", 0o755))["Program"], "A script, allowed to run")

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_media(self):
        p = str(self.dir / "s.mp3")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=65", "-metadata", "title=Song", "-metadata", "artist=Me", p], check=True)
        d = self.of(p)
        self.assertEqual((d["Length"], d["Title"], d["Artist"]), ("1:05", "Song", "Me"))
        self.assertIn("MP3", d["Sound"])


if __name__ == "__main__":
    unittest.main()
