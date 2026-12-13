"""Access to the content/ tree, either embedded in the single-file bundle or read from the dev repo."""

import os

# Set by the single-file bundle: {"roles/director.md": "...", ...}
EMBEDDED = None

# Extra roots searched first (user overrides: AgentKit/custom/overrides). Paths use "/".
OVERRIDE_ROOTS = []


def _repo_content_dir():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.normpath(os.path.join(here, "..", "..", "content"))


def _override_path(path):
    for root in OVERRIDE_ROOTS:
        candidate = os.path.join(root, *path.split("/"))
        if os.path.isfile(candidate):
            return candidate
    return None


def exists(path):
    if _override_path(path):
        return True
    if EMBEDDED is not None:
        return path in EMBEDDED
    return os.path.isfile(os.path.join(_repo_content_dir(), *path.split("/")))


def where(path):
    """7.1: the file a content path is read from, for a message: the owner's override when there is one (its full
    path), else the kit's own file."""
    override = _override_path(path)
    return override if override else "the kit's own %s" % path


def overridden(prefix=""):
    """7.1: {content path: override file} for every file under the override roots (AgentKit/custom/overrides) that
    stands in for a content path starting with `prefix` (for example "runtime/")."""
    found = {}
    for root in OVERRIDE_ROOTS:
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                rel = os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/")
                if rel.startswith(prefix) and "__pycache__" not in rel and not rel.endswith(".pyc"):
                    found.setdefault(rel, os.path.join(dirpath, name))
    return found


def read(path, overrides=True):
    """The text of a content file; overrides=False: the kit's own copy, never one from AgentKit/custom/overrides."""
    override = _override_path(path) if overrides else None
    if override:
        with open(override, "rb") as f:
            raw = f.read()
        if raw.startswith(b"\xef\xbb\xbf"):
            raw = raw[3:]
        try:
            return raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeDecodeError:
            # 7.1: an override saved in Windows' old text format used to end setup with a Python error listing
            return raw.decode("cp1252", "replace").replace("\r\n", "\n").replace("\r", "\n")
    if EMBEDDED is not None:
        try:
            return EMBEDDED[path]
        except KeyError:
            raise IOError("content not found: " + path)
    full = os.path.join(_repo_content_dir(), *path.split("/"))
    with open(full, "r", encoding="utf-8") as f:
        return f.read()


def listdir(prefix):
    """All content paths under prefix (recursive), sorted. prefix like "roles/"."""
    if not prefix.endswith("/"):
        prefix += "/"
    found = set()
    if EMBEDDED is not None:
        found.update(p for p in EMBEDDED if p.startswith(prefix))
    else:
        base = os.path.join(_repo_content_dir(), *prefix.strip("/").split("/"))
        for dirpath, _dirs, files in os.walk(base):
            for name in files:
                rel = os.path.relpath(os.path.join(dirpath, name), _repo_content_dir())
                found.add(rel.replace(os.sep, "/"))
    for root in OVERRIDE_ROOTS:
        base = os.path.join(root, *prefix.strip("/").split("/"))
        for dirpath, _dirs, files in os.walk(base):
            for name in files:
                rel = os.path.relpath(os.path.join(dirpath, name), root)
                found.add(rel.replace(os.sep, "/"))
    return sorted(p for p in found if "__pycache__" not in p and not p.endswith(".pyc"))
