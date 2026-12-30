#!/usr/bin/env python3
"""Installs the Qedem versions the network votes for, on this node, by itself.

Runs every minute, and at once when the node stops for an upgrade, as the node's own user (never root):
  1. Before the height: read the plan from the node. The plan names the file and its SHA-256, so what runs is exactly what
     was voted for. Download, check, try it on this machine, put it in versions/<plan name>.
  2. At the height the node stops by itself and writes data/upgrade-info.json. Point versions/current at the new version and
     end the old process. systemd starts the new one.

Why not Cosmovisor, the usual tool (1.7.3, tried 24 Dec 2026): it leaves a wrong download in place and starts it at the
height without checking again, and it hangs for good when the node was restarted while it was stopped for the upgrade.
The plan's format is the usual one, so an operator who prefers Cosmovisor can use it.

  QHOME       the node's folder            PROG    the program's name          SERVICE   its systemd service
  NODE        the node's RPC (default tcp://127.0.0.1:26657)
  ALERT_URL   optional: messages are POSTed there as plain text, for example https://ntfy.sh/a-name-only-you-know
"""
import gzip
import hashlib
import http.client
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zlib

HOME, PROG, SERVICE = os.environ["QHOME"], os.environ["PROG"], os.environ.get("SERVICE", "")
NODE = os.environ.get("NODE", "tcp://127.0.0.1:26657")
VERSIONS = os.path.join(HOME, "versions")
STOPPED = os.path.join(HOME, "data", "upgrade-info.json")      # written by the node when it stops for an upgrade
ARCH = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())
MAX_BYTES = 1 << 30
NAME_OK = re.compile(r"[a-z0-9][a-z0-9.-]{0,63}")               # a plan name becomes a folder name
TIMEOUT = int(os.environ.get("QEDEM_TIMEOUT", "60"))             # seconds without an answer


class Problem(Exception):
    pass


def tell(key, text):
    """Send each message once, print it always and last: `auto_upgrade.sh status` shows the last line."""
    said = os.path.join(VERSIONS, ".last-message")
    if not os.path.exists(said) or open(said).read() != key:
        try:
            if os.environ.get("ALERT_URL"):
                urllib.request.urlopen(urllib.request.Request(os.environ["ALERT_URL"], f"Qedem node: {text}".encode()), timeout=15).close()
            with open(said, "w") as f:
                f.write(key)
        except (OSError, ValueError) as e:
            print(f"could not send the message: {e}", flush=True)
    print(text, flush=True)


def stopped():
    """The upgrade the node last stopped for, or None."""
    try:
        with open(STOPPED) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def running():
    return os.path.basename(os.path.realpath(os.path.join(VERSIONS, "current")))


def plan():
    """The plan the chain has set, or, when the node does not answer, the one it stopped for."""
    with tempfile.TemporaryDirectory() as cwd:       # the program makes a folder "data" wherever it is started, or crashes
        try:
            r = subprocess.run([os.path.join(VERSIONS, "current", "bin", PROG), "q", "upgrade", "plan", "--node", NODE, "-o", "json"],
                               cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT)
            if r.returncode == 0:
                p = json.loads(r.stdout or "{}")
                return p.get("plan", p) or None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    return stopped()


def source(info):
    """The file for this machine and its SHA-256, from the plan's info: {"binaries":{"linux/amd64":"URL?checksum=sha256:..."}}"""
    try:
        files = json.loads(info)["binaries"]
        url = files.get(f"linux/{ARCH}") or files.get("any")
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Problem("the plan names no file to download")
    if not url:
        raise Problem(f"the plan has no file for linux/{ARCH}")
    u = urllib.parse.urlsplit(url)
    sums = urllib.parse.parse_qs(u.query).get("checksum", [""])
    m = re.fullmatch(r"sha256:([0-9a-f]{64})", sums[0])
    if u.scheme != "https" and u.hostname != "127.0.0.1":
        raise Problem("the plan's link is not https")
    if not m or len(sums) != 1:
        raise Problem("the plan's link has no SHA-256")
    return url, m.group(1)


def fetch(url, want, folder):
    """Download, check, unpack, try it. Returns the path of a file that is safe to use."""
    got, sha, size = os.path.join(folder, "download"), hashlib.sha256(), 0
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "qedem-node"}), timeout=TIMEOUT) as r, open(got, "wb") as f:
        while chunk := r.read(1 << 20):
            size += len(chunk)
            if size > MAX_BYTES:
                raise Problem("the file is larger than 1 GB")
            sha.update(chunk)
            f.write(chunk)
    if sha.hexdigest() != want:
        raise Problem(f"the downloaded file has the wrong SHA-256 ({sha.hexdigest()[:12]}, the plan says {want[:12]})")
    with open(got, "rb") as f:
        packed = f.read(2) == b"\x1f\x8b"
    ready = os.path.join(folder, PROG)
    if packed:
        with gzip.open(got) as a, open(ready, "wb") as b:
            shutil.copyfileobj(a, b, 1 << 20)
        os.remove(got)
    else:
        os.rename(got, ready)
    os.chmod(ready, 0o755)
    try:
        ok = subprocess.run([os.path.abspath(ready), "version"], cwd=folder, capture_output=True, timeout=TIMEOUT).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    if not ok:
        raise Problem("the new version does not run on this machine")
    return ready


def prepare():
    p = plan()
    if not p or not p.get("name"):
        print("no upgrade is planned")
        return 0
    name, height = p["name"], p["height"]
    if not NAME_OK.fullmatch(name) or name in ("current", "first"):
        tell(f"{name}:name", f"upgrade {name!r} at block {height}: unusual name, install this one by hand")
        return 1
    if running() == name:
        print(f"{name} is already running")
        return 0
    target = os.path.join(VERSIONS, name)
    key = f"{name}:{height}"
    mark = os.path.join(target, "sha256")                        # written by this script: the checksum the file came from
    have = os.path.exists(os.path.join(target, "bin", PROG))
    if have and not os.path.exists(mark):
        print(f"{name}: using the file you put there yourself")
        return 0
    try:
        url, want = source(p.get("info") or "")
        if have and open(mark).read() == want:
            print(f"{name} is ready for block {height}")
            return 0
        with tempfile.TemporaryDirectory(prefix=".new-", dir=VERSIONS) as tmp:     # same disk, so the last step is one rename
            ready = fetch(url, want, tmp)
            os.makedirs(os.path.join(tmp, name, "bin"))
            os.rename(ready, os.path.join(tmp, name, "bin", PROG))
            with open(os.path.join(tmp, name, "sha256"), "w") as f:
                f.write(want)
            if os.path.exists(target):
                os.rename(target, os.path.join(tmp, "old"))
            os.rename(os.path.join(tmp, name), target)
    except (Problem, OSError, EOFError, ValueError, zlib.error, http.client.HTTPException) as e:
        tell(f"{key}:{e}", f"upgrade {name} at block {height} is NOT ready: {e}. Trying again every minute. "
                           f"By hand: put the file at {target}/bin/{PROG}")
        return 1
    tell(f"{key}:ready", f"upgrade {name} is downloaded and checked. The node switches by itself at block {height}.")
    return 0


def switch():
    """At the height: from the old version to the one in versions/<name>, if it is the one the plan names."""
    p = stopped()
    if not p or p["name"] == running() or not NAME_OK.fullmatch(p["name"]):
        return 0
    name = p["name"]
    folder = os.path.join(VERSIONS, name)
    if not os.path.exists(os.path.join(folder, "bin", PROG)):
        return 1                                                 # prepare() has said why
    mark = os.path.join(folder, "sha256")
    try:
        if os.path.exists(mark) and open(mark).read() != source(p.get("info") or "")[1]:
            return 1                                             # an earlier file of the same name, not the voted one
    except Problem:
        return 1
    link = os.path.join(VERSIONS, ".current")
    if os.path.lexists(link):
        os.remove(link)
    os.symlink(name, link)
    os.replace(link, os.path.join(VERSIONS, "current"))
    end_old()
    tell(f"{name}:{p['height']}:switched", f"switched to {name} at block {p['height']}.")
    return 0


def end_old():
    """End the node's process if it still is an old version. systemd (Restart=always) starts versions/current."""
    pid = int(subprocess.run(["systemctl", "show", "-p", "MainPID", "--value", SERVICE], capture_output=True, text=True).stdout or 0)
    now = os.path.realpath(os.path.join(VERSIONS, "current", "bin", PROG))
    for sig, wait in ((signal.SIGTERM, 30), (signal.SIGKILL, 5)):
        for i in range(wait * 5):
            try:
                exe = os.readlink(f"/proc/{pid}/exe")
            except OSError:
                return
            if not exe.startswith(os.path.realpath(VERSIONS)) or exe == now:
                return
            if i == 0:
                os.kill(pid, sig)
            time.sleep(0.2)


if __name__ == "__main__":
    ready = prepare()
    sys.exit(switch() or ready)
