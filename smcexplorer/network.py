# SPDX-License-Identifier: GPL-3.0-or-later
"""Finding other computers, and connecting to their shared folders. No window code here.

Connecting is done by GVfs, the part of Linux that makes a shared folder look like an ordinary one. This file only talks to
its "gio" command. Passwords go in through a pipe, never on a command line, where other programs could read them.
"""
import os
import re
import select
import socket
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from urllib.parse import quote, unquote, urlsplit

from .ops import Problem, gvfs_root

ENV = {"LC_ALL": "C.UTF-8", "LANGUAGE": ""}


class NeedLogin(Exception):
    """A name and password are needed. .wrong is True if some were given and refused."""

    def __init__(self, wrong=False):
        self.wrong = wrong


class NeedTrust(Exception):
    """An SSH server that hasn't been met before. The text holds its fingerprint."""


@dataclass(frozen=True)
class Share:
    name: str
    path: str
    url: str


# ---------------------------------------------------------------- addresses

def tidy(text):
    """What a person types, as smb://computer/folder or sftp://computer/folder. (address, user name in it or "")"""
    text = text.strip().strip('"')
    if text.startswith("\\\\") or "\\" in text and "://" not in text:
        text = text.replace("\\", "/")
    if "://" not in text:
        text = "smb://" + text.lstrip("/")
    kind, _, rest = text.partition("://")
    kind = {"ssh": "sftp", "cifs": "smb"}.get(kind.lower(), kind.lower())
    if kind not in ("smb", "sftp"):
        raise Problem("Only Windows-style shares (smb) and SSH servers (sftp) can be opened.")
    host, _, folder = rest.partition("/")
    user, _, host = host.rpartition("@")
    user = unquote(user.partition(":")[0])
    if not re.fullmatch(r"[\w.-]+(:\d{1,5})?|\[[0-9A-Fa-f:.]+\](:\d{1,5})?", host) or host.startswith("-"):
        raise Problem("That address doesn't look right. Try something like \\\\computer\\folder.")
    parts = [quote(unquote(p), safe="") for p in folder.split("/") if p not in ("", ".", "..")]
    return f"{kind}://{host.lower()}/" + "/".join(parts), user


def with_user(url, user):
    kind, _, rest = url.partition("://")
    return f"{kind}://{quote(user, safe='')}@{rest}" if user else url


def host_of(url):
    return urlsplit(url).netloc.rpartition("@")[2]


def parts_of(url):
    return [unquote(p) for p in urlsplit(url).path.split("/") if p]


def title(url):
    """Movies on server"""
    parts = parts_of(url)
    return f"{parts[-1]} on {host_of(url)}" if parts else host_of(url)


# ---------------------------------------------------------------- what is connected

def _read_name(name):
    kind, _, rest = name.partition(":")
    return kind, {k: unquote(v) for k, _, v in (p.partition("=") for p in rest.split(","))}


def connected():
    """Every shared folder that is open now, whichever app opened it."""
    root, found = gvfs_root(), []
    try:
        names = os.listdir(root)
    except OSError:
        return found
    for name in sorted(names):
        kind, f = _read_name(name)
        path = os.path.join(root, name)
        if kind == "smb-share":
            url = f"smb://{f.get('server', '').lower()}/{quote(f.get('share', ''), safe='')}"
            label = f"{f.get('share', '')} on {f.get('server', '')}"
        elif kind == "sftp":
            port = f":{f['port']}" if f.get("port") else ""
            url = f"sftp://{f.get('host', '')}{port}/"
            label = f"{f.get('user') or 'Files'} on {f.get('host', '')}"
        else:
            url, label = "", f.get("host") or f.get("server") or kind
        found.append(Share(label, path, with_user(url, f.get("user", "")) if url else "", ))
    return found


def _where(url, user, top=False):
    """The local folder for an address that is connected, or "". With top, just its share, without asking the server."""
    host, parts = host_of(url).lower(), parts_of(url)
    for share in connected():
        kind, f = _read_name(os.path.basename(share.path))
        if user and f.get("user", "") != user:
            continue
        if url.startswith("smb:") and kind == "smb-share" and parts and f.get("server", "").lower() == host \
                and f.get("share", "").lower() == parts[0].lower():
            return share.path if top else os.path.join(share.path, *parts[1:])
        if url.startswith("sftp:") and kind == "sftp" and \
                f.get("host", "").lower() + (f":{f['port']}" if f.get("port") else "") == host:
            if top:
                return share.path
            home = os.path.join(share.path, "root" if f.get("user") == "root" else f"home/{f.get('user', '')}")
            return os.path.join(share.path, *parts) if parts else home if f.get("user") and os.path.isdir(home) else share.path
    return ""


# ---------------------------------------------------------------- connecting

def _gio(*args, timeout=20):
    try:
        return subprocess.run(["gio", *args], capture_output=True, text=True, timeout=timeout, env={**os.environ, **ENV},
                              stdin=subprocess.DEVNULL, errors="replace")
    except FileNotFoundError:
        raise Problem("Network folders need the “libglib2.0-bin” package, which isn't installed.") from None
    except subprocess.TimeoutExpired:
        raise Problem("The other computer took too long to answer.") from None


def _mount(url, user, password, trust, timeout=45):
    """Answer gio's questions as it asks them."""
    command = ["gio", "mount", *([] if user else ["-a"]), with_user(url, user)]
    try:
        p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             env={**os.environ, **ENV}, bufsize=0)
    except FileNotFoundError:
        raise Problem("Network folders need the “libglib2.0-bin” package, which isn't installed.") from None
    said, seen, asked, end = "", 0, 0, time.monotonic() + timeout

    def answer(text):
        nonlocal seen
        seen = len(said)
        try:
            p.stdin.write(text.encode() + b"\n")
        except OSError:
            pass
    try:
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise Problem(f"“{host_of(url)}” didn't answer. Check that it's turned on and on the same network.")
            if not select.select([p.stdout], [], [], left)[0]:
                continue
            data = os.read(p.stdout.fileno(), 4096)
            if not data:
                break
            said += data.decode("utf-8", "replace")
            new = said[seen:].rstrip(" ")
            if re.search(r"User( \[.*\])?:$", new):
                if not user:
                    raise NeedLogin(False)
                answer(user)
            elif re.search(r"Domain( \[.*\])?:$", new):
                answer("")
            elif new.endswith("Password:"):
                asked += 1
                if not user or asked > 1 or not password:
                    raise NeedLogin(bool(password))
                answer(password)
            elif re.search(r"Choice:$", new):
                if not trust:
                    raise NeedTrust(re.sub(r"\n\[\d+\].*|\nChoice:$", "", new, flags=re.S).strip())
                answer("1")
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        p.stdin.close()
        p.stdout.close()
    if p.returncode == 0 or "already mounted" in said.lower():
        return
    error = " ".join(line.partition("gio: ")[2] for line in said.splitlines() if "gio: " in line)
    low = error.lower()
    if "permission denied" in low or "access denied" in low or "logon failure" in low or "authentication" in low or "password dialog" in low:
        raise NeedLogin(bool(password))
    if "not supported" in low or "isn’t supported" in low or "isn't supported" in low:
        raise Problem("Network folders need the “gvfs-backends” and “gvfs-fuse” packages, which aren't installed.")
    if "refused" in low or "no route" in low or "timed out" in low or "unreachable" in low:
        raise Problem(f"“{host_of(url)}” didn't answer. Check that it's turned on and that sharing is allowed on it.")
    if "no such file" in low or "invalid argument" in low or "not found" in low or "resolve" in low or "not known" in low:
        raise Problem(f"Couldn't find that on “{host_of(url)}”. Check the spelling of the computer and the folder.")
    raise Problem("Couldn't connect." + (f"\n\n{error.partition(': ')[2] or error}"[:300] if error else ""))


def connect(url, user="", password="", trust=False):
    """Open a shared folder. Returns where it is on this computer."""
    here = _where(url, user)
    if here:
        return here
    _mount(url, user, password, trust)
    for _ in range(50):                         # the folder can appear a moment later
        here = _where(url, user)
        if here:
            return here
        time.sleep(.1)
    raise Problem("It connected, but the folder didn't appear. The “gvfs-fuse” package may be missing. If you have just "
                  "installed it, log out and back in once.")


def shares(url, user="", password=""):
    """The names of the folders a Windows-style computer shares."""
    root = f"smb://{host_of(url)}/"
    _mount(root, user, password, False)
    try:
        done = _gio("list", "-l", "-a", "standard::display-name", with_user(root, user))
    finally:
        try:
            _gio("mount", "-u", with_user(root, user), timeout=10)
        except Problem:
            pass
    names = [m[1] for line in done.stdout.splitlines() if (m := re.search(r"standard::display-name=(.+)$", line))]
    if done.returncode and not names:
        raise NeedLogin(bool(password))
    return sorted((n for n in names if not n.endswith("$")), key=str.lower)


def disconnect(share):
    done = _gio("mount", "-u", share.url or share.path, timeout=60)
    if done.returncode and os.path.isdir(share.path):
        if "busy" in done.stderr.lower():
            raise Problem("It's still in use. Close anything that has its files open, then try again.")
        raise Problem("It couldn't be disconnected.\n\n" + done.stderr.strip()[-300:])


# ---------------------------------------------------------------- remembered passwords, kept by the system's own wallet

def _wallet(action, url, user, typed=None):
    label = ["--label", f"SMC Explorer: {title(url)}"] if action == "store" else []
    try:
        return subprocess.run(["secret-tool", action, *label, "app", "smcexplorer", "address", url, "user", user],
                              input=typed, capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.SubprocessError):
        return None


def remember(url, user, password):
    done = _wallet("store", url, user, password)
    return bool(done and done.returncode == 0)


def recall(url, user):
    done = _wallet("lookup", url, user)
    return done.stdout if done and done.returncode == 0 else ""


def forget(url, user):
    _wallet("clear", url, user)


# ---------------------------------------------------------------- finding computers

PROBE = """<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope" \
xmlns:wsa="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:wsd="http://schemas.xmlsoap.org/ws/2005/04/discovery" \
xmlns:wsdp="http://schemas.xmlsoap.org/ws/2006/02/devprof"><soap:Header><wsa:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery\
</wsa:To><wsa:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</wsa:Action><wsa:MessageID>urn:uuid:{id}\
</wsa:MessageID></soap:Header><soap:Body><wsd:Probe><wsd:Types>wsdp:Device</wsd:Types></wsd:Probe></soap:Body></soap:Envelope>"""
ASK = """<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope" \
xmlns:wsa="http://schemas.xmlsoap.org/ws/2004/08/addressing"><soap:Header><wsa:To>{to}</wsa:To><wsa:Action>\
http://schemas.xmlsoap.org/ws/2004/09/transfer/Get</wsa:Action><wsa:MessageID>urn:uuid:{id}</wsa:MessageID><wsa:ReplyTo>\
<wsa:Address>http://schemas.xmlsoap.org/ws/2004/08/addressing/role/anonymous</wsa:Address></wsa:ReplyTo><wsa:From>\
<wsa:Address>urn:uuid:{me}</wsa:Address></wsa:From></soap:Header><soap:Body/></soap:Envelope>"""


def _my_addresses():
    try:
        done = subprocess.run(["ip", "-4", "-o", "addr"], capture_output=True, text=True, timeout=5).stdout
        return re.findall(r"inet (\d+\.\d+\.\d+\.\d+)", done)
    except (OSError, subprocess.SubprocessError):
        return []


def _computer_name(ip, port, path, to):
    """Ask a Windows computer that answered what it is called."""
    body = ASK.format(to=to, id=uuid.uuid4(), me=uuid.uuid4()).encode()
    with socket.create_connection((ip, port), timeout=2) as s:
        s.sendall(f"POST {path} HTTP/1.1\r\nHost: {ip}:{port}\r\nContent-Type: application/soap+xml\r\nConnection: close\r\n"
                  f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        data = b""
        while len(data) < 65536:
            more = s.recv(8192)
            if not more:
                break
            data += more
    found = re.search(rb"<[\w-]*:?Computer[^>]*>\s*([\w .-]{1,64}?)\s*[/\\<]", data)
    return found[1].decode() if found else ""


def find_windows(wait=3.0, own=None):
    """{computer name: address}, using the way Windows computers announce themselves (WS-Discovery)."""
    mine = _my_addresses() if own is None else own
    found, lock, threads = {}, threading.Lock(), []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        s.bind(("", 0))
        message = PROBE.format(id=uuid.uuid4()).encode()
        for ip in [a for a in _my_addresses() if not a.startswith("127.")] or ["0.0.0.0"]:
            try:                                # on every network this computer is on
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
                s.sendto(message, ("239.255.255.250", 3702))
            except OSError:
                pass
        end, met = time.monotonic() + wait, set()

        def ask(ip, port, path, to):
            try:
                name = _computer_name(ip, port, path, to)
            except (OSError, ValueError):
                return
            if name:
                with lock:
                    found.setdefault(name.upper(), ip)
        while (left := end - time.monotonic()) > 0 and len(met) < 200:
            s.settimeout(left)
            try:
                data, (ip, _) = s.recvfrom(65536)
            except OSError:
                break
            to = re.search(rb"<[\w-]*:?Address>\s*(urn:uuid:[\w-]{8,64})\s*<", data)
            # Only the port and page are taken from the answer. The address is where the answer really came from.
            at = re.search(rb"https?://[^/\s<]*?:(\d{2,5})(/[\w./-]*)", data)
            if ip in met or ip in mine or not to:
                continue
            port, page = (int(at[1]), at[2].decode()) if at else (5357, "/" + to[1].decode()[9:])   # often left out
            if not 0 < port < 65536:
                continue
            met.add(ip)
            t = threading.Thread(target=ask, args=(ip, port, page, to[1].decode()), daemon=True)
            t.start()
            threads.append(t)
    except OSError:
        pass
    finally:
        s.close()
    for t in threads:
        t.join(2.5)
    with lock:
        return dict(found)


def find_others():
    """[(name, address, kind)] of Linux PCs, Macs and storage boxes, which announce themselves with Avahi."""
    out = []
    mine = set(_my_addresses())
    for service, kind in (("_smb._tcp", "smb"), ("_sftp-ssh._tcp", "sftp")):
        try:
            done = subprocess.run(["avahi-browse", "-rptk", service], capture_output=True, text=True, timeout=6)
        except (OSError, subprocess.SubprocessError):
            continue
        for line in done.stdout.splitlines():
            f = line.split(";")
            if len(f) > 8 and f[0] == "=" and f[2] == "IPv4" and f[7] not in mine:
                name = re.sub(r"\\(\d{3})", lambda m: chr(int(m[1])), f[3])
                port = "" if f[8] in ("22", "445", "139") else f":{f[8]}"
                out.append((name, (f[6] or f[7]) + (port if kind == "sftp" else ""), kind))
    return out


def find_computers():
    """[(name, address)], each computer once, in order."""
    windows, others = {}, []
    a = threading.Thread(target=lambda: windows.update(find_windows()), daemon=True)
    b = threading.Thread(target=lambda: others.extend(find_others()), daemon=True)
    a.start()
    b.start()
    a.join(7)
    b.join(13)
    found = {}
    for name, ip in list(windows.items()):
        found[name.upper()] = (name, "smb://" + (_reachable(name) or ip) + "/")
    for name, address, kind in sorted(list(others), key=lambda x: x[2] != "smb"):
        found.setdefault(name.upper(), (name, f"{kind}://{address}/"))
    return sorted(found.values(), key=lambda x: x[0].lower())


def _reachable(name):
    """A name that this computer can look up. Better than a number, which can change from day to day."""
    for each in (name.lower() + ".local", name.lower()):
        try:
            if any(not i[4][0].startswith("127.") for i in socket.getaddrinfo(each, 445, socket.AF_INET, socket.SOCK_STREAM)):
                return each
        except OSError:
            pass
    return ""
