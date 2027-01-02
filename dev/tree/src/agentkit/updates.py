"""9.6, the owner: "How can we set it up so that it doesn't need to be downloaded on my computer each time and
versions are automatically updated online so I can have it check for updates ?" The owner's place for the releases:
https://github.com/joshua-woloszyn/ue-agentkit (public; each release has the Windows installer as a file).

10.4: the repository's name lost the dash at its end (the owner made the repository anew, without the old
setup files and with the name "ue-agentkit"; the one named "ue-agentkit-" is gone). An app of 10.3 or
older asks the old address and finds nothing: 10.4 is installed by hand once.

9.7, the owner: "Do this all yourself, and do B": the releases are files in that repository itself (its main branch,
folder releases/: latest.json names the newest version, its installer and the installer's SHA-256), put there with an
ordinary push; 9.6 read GitHub's release pages, which the maintainer's session may not make.

The app reads releases/latest.json (`check`), and, when its version is newer than the app, can fetch the installer
(`download`: only from that folder of that repository, and only kept when its SHA-256 is the one latest.json names)
and run it (`run_installer`: silent; the installer closes the app, installs, and starts the app again). All of
it runs in a thread of its own (`Worker`): the window never waits for the network, and nothing of Tk is touched there.

Standard library only (urllib). Nothing is sent but the request itself (no name, no project, no version).
"""

import hashlib
import json
import os
import re
import subprocess
import threading

REPO = "joshua-woloszyn/ue-agentkit"
BRANCH, FOLDER = "main", "releases"
PAGE = "https://github.com/%s/tree/%s/%s" % (REPO, BRANCH, FOLDER)
DOWNLOADS = "https://raw.githubusercontent.com/%s/%s/%s/" % (REPO, BRANCH, FOLDER)
API_LATEST = DOWNLOADS + "latest.json"
AGENT = "UE-AgentKit-app"
CHECK_EVERY = 24 * 3600.0       # seconds between the app's own checks
MAX_BYTES = 200 * 1024 * 1024   # an installer larger than this is not fetched
NO_WINDOW = 0x08000000


def version_key(text):
    """The kit's versions are read as decimal numbers (7.9 < 7.91 < 7.99 < 7.991 < 8.0; CHANGELOG): a key that
    sorts them so, or None for a text that is no such version ("v9.6" and "9.6" are the same)."""
    m = re.match(r"^\s*v?(\d+)\.(\d+)\s*$", str(text or ""))
    if not m:
        return None
    return (int(m.group(1)), m.group(2).ljust(12, "0"))


def newer(candidate, current):
    a, b = version_key(candidate), version_key(current)
    return a is not None and b is not None and a > b


def parse_release(doc):
    """What the app needs of releases/latest.json ({"version", "file", "sha256", "size"}): {"version", "url" (the
    installer's, or ""), "name", "sha256", "size", "page"}; None when it names no version. The installer is the file
    UE_AgentKit_Setup_<version>.exe in the same folder, whatever else the file says."""
    if not isinstance(doc, dict):
        return None
    version = str(doc.get("version") or "").strip()
    if version_key(version) is None:
        return None
    version = version.lstrip("vV")
    out = {"version": version, "url": "", "name": "", "sha256": "", "size": 0, "page": PAGE}
    want = "UE_AgentKit_Setup_%s.exe" % version
    sha = str(doc.get("sha256") or "").strip().lower()
    if doc.get("file") == want and re.match(r"^[0-9a-f]{64}$", sha):
        try:
            size = int(doc.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        out.update(url=DOWNLOADS + want, name=want, sha256=sha, size=size)
    return out


def fetch_json(url, timeout=15, opener=None):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with (opener or urllib.request.urlopen)(req, timeout=timeout) as r:
        return json.loads(r.read(4 * 1024 * 1024).decode("utf-8", "replace"))


def check(current, url=None, opener=None):
    """Read releases/latest.json. Returns {"ok": True, "newer": bool, "release": {...}} or {"ok": False, "why"}.
    UAK_UPDATE_API stands in for GitHub's address (the tests)."""
    url = url or os.environ.get("UAK_UPDATE_API") or API_LATEST
    try:
        doc = fetch_json(url, opener=opener)
    except Exception as exc:  # noqa: BLE001 - no network, GitHub's limit, no release yet
        code = getattr(exc, "code", None)
        if code == 404:
            return {"ok": False, "why": "no release is online yet"}
        return {"ok": False, "why": "could not reach the release page (%s)" % (("HTTP %s" % code) if code else
                                                                      type(exc).__name__)}
    rel = parse_release(doc)
    if rel is None:
        return {"ok": False, "why": "the newest release online is not one this app can read"}
    return {"ok": True, "newer": newer(rel["version"], current), "release": rel}


def download(release, folder, opener=None, progress=None):
    """Fetch the release's installer into `folder`. Returns its path; raises with the reason. The file is kept only
    when it is as long and has the SHA-256 that GitHub names for it; a release without one is not installed by the
    app (the page is offered instead)."""
    import urllib.request
    url, sha = release.get("url") or "", release.get("sha256") or ""
    if not url.startswith(DOWNLOADS):
        raise ValueError("this release has no installer for Windows")
    if not sha:
        raise ValueError("the release names no checksum for this installer")
    size = int(release.get("size") or 0)
    if size > MAX_BYTES:
        raise ValueError("the installer is larger than expected")
    os.makedirs(folder, exist_ok=True)
    for old in os.listdir(folder):                  # earlier downloads go
        if old.startswith("UE_AgentKit_Setup_"):
            try:
                os.remove(os.path.join(folder, old))
            except OSError:
                pass
    path = os.path.join(folder, release["name"])
    tmp = path + ".part"
    h, got = hashlib.sha256(), 0
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=30) as r, open(tmp, "wb") as f:
            while True:
                block = r.read(256 * 1024)
                if not block:
                    break
                got += len(block)
                if got > MAX_BYTES:
                    raise ValueError("the installer is larger than expected")
                h.update(block)
                f.write(block)
                if progress is not None:
                    progress(got, size)
        if h.hexdigest() != sha or (size and got != size):
            raise ValueError("the downloaded file is not the one the release names (its checksum differs)")
        from . import projects
        projects.replace_file(tmp, path, tries=8, wait=0.15)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
    return path


def run_installer(path):
    """Start the installer, silent (/S): it asks the app to close, installs over it and starts the app again
    (tools/installer/installer.nsi). A program of its own, not a child that ends with the app."""
    flags = NO_WINDOW | 0x00000008 | 0x00000200 if os.name == "nt" else 0     # DETACHED_PROCESS, NEW_PROCESS_GROUP
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = flags
    subprocess.Popen([path, "/S"], **kw)


class Worker(object):
    """One job at a time in a thread of its own; its result waits in `done` until the window's round takes it
    (`take`). The window is never touched from the thread."""

    def __init__(self):
        self.busy, self.done, self.lock = None, [], threading.Lock()
        self.progress = None        # (bytes got, bytes in all) of a download

    def start(self, kind, fn):
        with self.lock:
            if self.busy:
                return False
            self.busy = kind
        self.progress = None

        def work():
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001
                result = {"ok": False, "why": str(exc) or type(exc).__name__}
            with self.lock:
                self.done.append((kind, result))
                self.busy = None

        threading.Thread(target=work, daemon=True).start()
        return True

    def take(self):
        with self.lock:
            out, self.done = self.done, []
        return out
