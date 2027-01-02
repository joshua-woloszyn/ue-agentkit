"""Small stdlib helpers shared by the generator (Python 3.7 compatible)."""

import glob
import hashlib
import json
import os
import re
import shutil
import stat
import sys
from collections import OrderedDict

IS_WINDOWS = os.name == "nt"


def norm_text(text):
    """Line-ending-normalized text, used for hashing so autocrlf/P4 LineEnd do not look like user edits."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def sha(text):
    if not isinstance(text, str):
        text = json.dumps(text, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(norm_text(text).encode("utf-8")).hexdigest()[:16]


def read_text(path, default=None):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except (IOError, OSError):
        return default
    return decode(raw)[0]


def decode(raw):
    """Return (text, encoding_tag). Handles UTF-8 (with/without BOM) and UTF-16 (UE ini files sometimes are)."""
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16"), "utf-16"
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", "replace"), "utf-8-sig"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("cp1252"), "cp1252"       # Windows' own old format (6.9: read as such, not as Latin-1)
    except UnicodeDecodeError:
        return raw.decode("latin-1"), "latin-1"


# files that were in an old text format and are saved as UTF-8 now, because AgentKit's lines hold characters that
# format cannot (6.9; setup used to stop with a Python error listing). Setup names them at the end of its run.
ENCODING_CHANGED = []


def encode(text, encoding_tag, name=None):
    if encoding_tag == "utf-16":
        return b"\xff\xfe" + text.encode("utf-16-le")
    if encoding_tag == "utf-8-sig":
        return b"\xef\xbb\xbf" + text.encode("utf-8")
    try:
        return text.encode(encoding_tag or "utf-8")
    except UnicodeEncodeError:
        if name and name not in ENCODING_CHANGED:
            ENCODING_CHANGED.append(name)
        return text.encode("utf-8")


def detect_newline(text):
    return "\r\n" if "\r\n" in text else "\n"


def ensure_dir(path):
    if path and not os.path.isdir(path):
        os.makedirs(path)


def write_bytes(path, data):
    """Write a whole file in one step (6.9): the bytes go to a temporary file beside it, which then takes the file's
    place, so a run that is stopped half-way (Ctrl+C, a crash, the power) leaves the old file or the new one, never an
    empty or cut one. A link is followed (its target is written); the file's permission bits are kept. Where the
    file cannot be replaced (Windows, while another program has it open) it is written in place, as before 6.9.
    7.1: so is a file that has hard links (has_hard_links), which must stay one file with its other names."""
    target = os.path.realpath(path) if os.path.islink(path) else path
    folder = os.path.dirname(target)
    ensure_dir(folder)
    if has_hard_links(target):
        # 7.1: a file with more than one name (CLAUDE.md made the same file as AGENTS.md with `ln` or `mklink /H`)
        # is written in place, as before 6.9: putting a new file in its place would leave the other name with the
        # old text only, and the two would no longer be one file
        with open(target, "wb") as f:
            f.write(data)
        return
    base = os.path.basename(target)
    for old in glob.glob(os.path.join(glob.escape(folder or "."), glob.escape(base) + ".agentkit-tmp-*")):
        try:                        # what a stopped run left behind
            os.remove(old)
        except OSError:
            pass
    tmp = os.path.join(folder, "%s.agentkit-tmp-%d" % (base, os.getpid()))
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        try:
            os.chmod(tmp, stat.S_IMODE(os.stat(target).st_mode))
        except OSError:
            pass                    # a new file: the usual permissions
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    try:
        os.replace(tmp, target)
        return
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        if not IS_WINDOWS and os.path.exists(target):
            raise
    with open(target, "wb") as f:
        f.write(data)


def has_hard_links(path):
    """True when the file at `path` has more than one name (hard links; Windows reports the count too)."""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return False
    return stat.S_ISREG(st.st_mode) and st.st_nlink > 1


def write_text(path, text, newline="\n", encoding_tag="utf-8"):
    text = norm_text(text)
    if newline != "\n":
        text = text.replace("\n", newline)
    write_bytes(path, encode(text, encoding_tag, path))


def make_writable(path, vcs=None):
    """Make an existing read-only file writable: `p4 edit` through vcs first, else clear the read-only bit."""
    if os.access(path, os.W_OK):
        return
    if vcs is not None and vcs.make_writable(path):
        return
    os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE)


def vcs_write_bytes(path, data, vcs=None, add=True):
    """write_bytes that checks out read-only files (Perforce) and opens new files for add. A file that already holds
    exactly these bytes is left alone: no write, and no Perforce checkout for nothing."""
    existed = os.path.exists(path)
    if existed:
        try:
            with open(path, "rb") as f:
                if f.read() == data:
                    return
        except (OSError, IOError):
            pass
        make_writable(path, vcs)
    write_bytes(path, data)
    if not existed and add and vcs is not None:
        vcs.added(path)


def vcs_remove(path, vcs=None):
    """Delete a file, opening it for delete in Perforce first (p4 delete also removes the local copy)."""
    if vcs is not None:
        vcs.deleting(path)
    if os.path.lexists(path):
        if not os.path.islink(path):
            make_writable(path, vcs)
        os.remove(path)


def rmtree_force(path):
    """shutil.rmtree that also removes read-only files (synced Perforce workspaces, Windows)."""
    def onerror(func, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
            func(p)
        except OSError:
            pass
    if os.path.isdir(path):
        shutil.rmtree(path, onerror=onerror)


def resolve_path(path):
    """Absolute, normalized, symlink- and junction-resolved path (also for paths that do not exist yet)."""
    path = os.path.abspath(path)
    if not IS_WINDOWS or sys.version_info >= (3, 8):
        return os.path.realpath(path)
    return _resolve_windows37(path)


def file_identity(path):
    """A key that is equal for two paths exactly when they name the same physical file: what os.path.samefile
    compares (device and file index, so hard links and symlinks match) for existing files, else the resolved path
    (a path through a linked folder, or a dangling symlink, lands where a write through it would). Size and mtime are
    part of the key too: before Python 3.12 st_ino on Windows is a 64-bit file index that ReFS (Dev Drive) does not
    guarantee to be unique, and two different files must never be taken for one."""
    try:
        st = os.stat(path)
        if st.st_ino:
            return ("file", st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
    except (OSError, ValueError):
        pass
    return ("path", os.path.normcase(resolve_path(path)))


def _strip_long_prefix(path):
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    if path.startswith("\\\\?\\"):
        return path[4:]
    return path


def _resolve_windows37(path, hops=0):
    """os.path.realpath on Windows before 3.8 ignores symlinks and junctions: resolve the longest existing prefix
    with GetFinalPathNameByHandle, follow a dangling symlink by hand, and append the parts that do not exist yet."""
    try:
        import nt
        final = nt._getfinalpathname
    except (ImportError, AttributeError):
        return os.path.normpath(path)
    head, tail = os.path.normpath(path), []
    while True:
        if os.path.exists(head):
            try:
                head = _strip_long_prefix(final(head))
            except OSError:
                pass
            break
        if os.path.islink(head) and hops < 40:     # dangling symlink: where would a write through it land?
            target = os.path.join(os.path.dirname(head), _strip_long_prefix(os.readlink(head)))
            return _resolve_windows37(os.path.join(target, *tail), hops + 1)
        parent = os.path.dirname(head)
        if parent == head:
            break
        tail.insert(0, os.path.basename(head))
        head = parent
    return os.path.normpath(os.path.join(head, *tail))


_DRIVE = re.compile(r"^[A-Za-z]:")


def unsafe_rel_path(rel):
    """Why a manifest/output path is not a plain relative path (absolute, drive letter, ...), or None."""
    if not isinstance(rel, str) or not rel.strip():
        return "empty path"
    if "\0" in rel:
        return "path contains a NUL character"
    if rel.startswith(("/", "\\")) or _DRIVE.match(rel) or os.path.isabs(rel):
        return "absolute path"
    if ":" in rel:
        return "path contains ':' (drive or alternate data stream)"
    return None


def load_json(path, default=None):
    text = read_text(path)
    if text is None:
        return default
    return json.loads(text, object_pairs_hook=OrderedDict)


def dump_json(data, indent=2):
    return json.dumps(data, indent=indent, ensure_ascii=False) + "\n"


_JSONC_COMMENT = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', re.S)
_JSONC_TRAILING_COMMA = re.compile(r'("(?:\\.|[^"\\])*")|,(\s*[}\]])')


def has_json_comments(text):
    stripped = _JSONC_COMMENT.sub(lambda m: m.group(1) or "", text)
    return stripped != text


def loads_jsonc(text):
    stripped = _JSONC_COMMENT.sub(lambda m: m.group(1) or "", text)
    stripped = _JSONC_TRAILING_COMMA.sub(lambda m: m.group(1) or m.group(2), stripped)
    return json.loads(stripped, object_pairs_hook=OrderedDict)


def detect_json_indent(text):
    for line in text.splitlines()[1:]:
        if line.strip():
            lead = line[: len(line) - len(line.lstrip())]
            if lead.startswith("\t"):
                return "\t"
            return len(lead) or 2
    return 2


def relposix(path, start):
    return os.path.relpath(path, start).replace(os.sep, "/")


def shell_word(path):
    """A path as one word of a command the owner can paste: in double quotes when it holds a space or another
    character a shell would split or read (what is inside is escaped for sh; on Windows only the quotes are added,
    as cmd.exe and PowerShell take them)."""
    path = str(path)
    if re.match(r"^[A-Za-z0-9_.:/\\~+-]+$", path):
        return path
    if IS_WINDOWS:
        return '"%s"' % path
    return '"%s"' % re.sub(r'([\\$`"])', r"\\\1", path)


def which(name):
    found = shutil.which(name)
    if not found:
        return None
    # The Windows Store "python.exe" app-execution alias is a stub that fails; ignore it.
    if IS_WINDOWS and "WindowsApps" in found and name.lower().startswith("python"):
        return None
    return found


def git_bash_found():
    """Whether Claude Code can find Git Bash on this Windows computer (it runs shell-form hook lines with it):
    CLAUDE_CODE_GIT_BASH_PATH, Git for Windows in its usual folders, or the bin\\bash.exe beside the git.exe on PATH.
    WSL's bash.exe (System32) does not count. The same test as `uak doctor` (uak.py _git_bash_found)."""
    path = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH")
    if path and os.path.isfile(path):
        return True
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LocalAppData")):
        if base and (os.path.isfile(os.path.join(base, "Git", "bin", "bash.exe")) or
                     os.path.isfile(os.path.join(base, "Programs", "Git", "bin", "bash.exe"))):
            return True
    git = shutil.which("git")
    if git and os.path.isfile(os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(git))), "bin",
                                           "bash.exe")):
        return True
    bash = shutil.which("bash")
    return bool(bash) and "system32" not in os.path.normcase(bash)


def home():
    return os.path.expanduser("~")


def _glob_body(pattern):
    i, out = 0, []
    while i < len(pattern):
        c = pattern[i]
        if c == "*":
            if pattern[i:i + 3] == "**/":
                out.append("(?:.*/)?")
                i += 3
                continue
            if pattern[i:i + 2] == "**":
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "{":
            depth, end = 1, i + 1
            while end < len(pattern) and depth:
                if pattern[end] == "{":
                    depth += 1
                elif pattern[end] == "}":
                    depth -= 1
                end += 1
            if depth:
                out.append(re.escape(c))
            else:
                inner = pattern[i + 1:end - 1]
                alts, buf, bd = [], [], 0
                for ch in inner:
                    if ch == "{":
                        bd += 1
                        buf.append(ch)
                    elif ch == "}":
                        bd -= 1
                        buf.append(ch)
                    elif ch == "," and bd == 0:
                        alts.append("".join(buf))
                        buf = []
                    else:
                        buf.append(ch)
                alts.append("".join(buf))
                out.append("(?:" + "|".join(_glob_body(a) for a in alts) + ")")
                i = end
                continue
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


def glob_to_regex(pattern):
    """Gitignore-ish glob -> regex for posix relative paths. Supports **, *, ?, {a,b} (including wildcards in braces)."""
    return re.compile("^" + _glob_body(pattern) + "$")


class Console(object):
    """All user-facing output goes through here so tests can silence it."""

    def __init__(self, stream=None, quiet=False):
        self.stream = stream or sys.stdout
        self.quiet = quiet

    def say(self, text=""):
        if not self.quiet:
            self.stream.write(text + "\n")
            self.stream.flush()

    def warn(self, text):
        self.say("  ! " + text)

    def head(self, text):
        self.say("")
        self.say(text)
        self.say("-" * min(len(text), 72))
