import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from smcexplorer import core, network, ops

FAKE = """#!/usr/bin/env python3
import os, sys
def ask(text):
    sys.stdout.write(text); sys.stdout.flush()
    return sys.stdin.readline().rstrip("\\n")
log = open(os.environ["FAKE_LOG"], "a")
log.write(repr(sys.argv[1:]) + "\\n")
kind = os.environ["FAKE"]
if kind == "trust":
    print("Identity Verification Failed\\nThe identity of “pi” is unknown.\\nFingerprint SHA256:abc\\n[1] Log In Anyway\\n[2] Cancel Login")
    if ask("Choice: ") != "1": sys.exit(2)
if kind in ("trust", "login"):
    log.write(ask("Password: ") + "\\n")
if kind == "user":
    ask("User [me]: ")
if kind == "stuck":
    import time; time.sleep(60)
if kind not in ("trust", "login"):
    print("gio: smb://x/: " + kind); sys.exit(2)
"""


class Network(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        (self.dir / "gio").write_text(FAKE)
        (self.dir / "gio").chmod(0o755)
        self.log = self.dir / "log"
        (self.dir / "gvfs").mkdir()
        env = mock.patch.dict(os.environ, PATH=f"{t.name}:{os.environ['PATH']}", FAKE_LOG=str(self.log), XDG_RUNTIME_DIR=t.name)
        env.start()
        self.addCleanup(env.stop)

    def mount(self, kind, user="", password="", trust=False, **kw):
        with mock.patch.dict(os.environ, FAKE=kind):
            network._mount("smb://x/y", user, password, trust, **kw)

    def test_addresses(self):
        for text, want in ((r"\\PC\My Docs", ("smb://pc/My%20Docs", "")), ("nas", ("smb://nas/", "")),
                           ("smb://a%40b.com@pc/x/", ("smb://pc/x", "a@b.com")), ("ssh://pi@octopi.local:2222",
                                                                                  ("sftp://octopi.local:2222/", "pi")),
                           ("smb://pc/a/../b", ("smb://pc/a/b", ""))):
            self.assertEqual(network.tidy(text), want)
        for text in ("", "a b/c", "http://x", "--help", "smb:///x", "pc;rm/x"):
            with self.assertRaises(ops.Problem):
                network.tidy(text)
        self.assertEqual(network.with_user("smb://pc/x", "a@b"), "smb://a%40b@pc/x")

    def test_questions(self):
        with self.assertRaisesRegex(network.NeedTrust, "SHA256:abc"):
            self.mount("trust", "pi", "secret")
        self.mount("trust", "pi", "secret", True)
        self.assertIn("\nsecret\n", self.log.read_text())
        self.assertFalse([line for line in self.log.read_text().splitlines() if "secret" in line and line.startswith("[")],
                         "the password must never be on a command line")
        for kind, user, password, wrong in (("login", "me", "", False), ("user", "", "", False),
                                            ("Failed to mount: Permission denied", "me", "x", True),
                                            ("Failed: Anonymous access denied", "", "", False)):
            with self.assertRaises(network.NeedLogin) as e:
                self.mount(kind, user, password)
            self.assertEqual(e.exception.wrong, wrong, kind)

    def test_problems(self):
        for kind, words in (("Failed: Connection refused", "didn't answer"), ("Failed: No such file or directory", "spelling"),
                            ("The specified location is not supported", "gvfs-backends"), ("odd thing", "Couldn't connect")):
            with self.assertRaisesRegex(ops.Problem, words):
                self.mount(kind)
        with self.assertRaisesRegex(ops.Problem, "didn't answer"):
            self.mount("stuck", timeout=.5)

    def test_connected(self):
        for name in ("smb-share:server=PC,share=my%20docs,user=me", "sftp:host=octopi.local,port=2222,user=pi",
                     "mtp:host=Phone"):
            (self.dir / "gvfs" / name).mkdir()
        found = network.connected()
        self.assertEqual([(s.name, s.url) for s in found],
                         [("Phone", ""), ("pi on octopi.local", "sftp://pi@octopi.local:2222/"),
                          ("my docs on PC", "smb://me@pc/my%20docs")])
        docs = found[2].path
        self.assertEqual(network._where("smb://pc/My%20Docs/a", "me"), docs + "/a")
        self.assertEqual(network._where("smb://pc/My%20Docs/a", "me", True), docs)
        self.assertEqual(network._where("smb://pc/My%20Docs", "other"), "")
        self.assertEqual(ops.share_of(docs + "/a/b"), docs)
        self.assertEqual(ops.share_of(str(self.dir / "gvfs")), "")
        self.assertNotEqual(ops.place_id(docs), ops.place_id(found[1].path))
        self.assertEqual(ops.mount_of(docs), docs)
        with self.assertRaises(ops.Problem):
            ops.protect(docs)
        with mock.patch.object(core, "_lsblk", return_value=[]):
            nets = [d for d in core.drives() if ops.share_of(d.mount)]
        self.assertEqual([(d.name, d.letter) for d in nets][2], ("my docs on PC", ""))


if __name__ == "__main__":
    unittest.main()
