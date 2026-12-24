"""Version-control hooks used by the writer and the state files (Perforce needs explicit checkout/add/delete).

The same object is given to Writer (generated files) and State (AgentKit/project.json, manifest.json), so every
file AgentKit writes or deletes in a synced, read-only Perforce workspace is checked out, opened for add or opened
for delete first."""

import locale
import os
import re
import subprocess
import sys

from agentkit import util


def git_exclude_file(vcs_root):
    """The info/exclude file git reads for the repo at `vcs_root`, or None.

    .git may be a file ("gitdir: <path>", used by worktrees and submodules) pointing elsewhere; a linked worktree
    reads info/exclude from its common dir (the main repo's .git), named by the gitdir's "commondir" file."""
    if not vcs_root:
        return None
    dotgit = os.path.join(vcs_root, ".git")
    if not os.path.isfile(dotgit):
        return os.path.normpath(os.path.join(dotgit, "info", "exclude"))
    m = re.search(r"^\s*gitdir:\s*(.+?)\s*$", util.read_text(dotgit) or "", re.M)
    if not m:
        return None
    gitdir = os.path.normpath(os.path.join(vcs_root, m.group(1)))
    common = (util.read_text(os.path.join(gitdir, "commondir")) or "").strip()
    if common:
        gitdir = os.path.normpath(os.path.join(gitdir, common))
    return os.path.join(gitdir, "info", "exclude")


def ansi_encoding():
    """The codec of Windows' ANSI code page, which p4 uses for paths and output unless P4CHARSET names another
    charset. "mbcs" is always that code page, also under -X utf8 (where locale.getpreferredencoding says UTF-8)."""
    return "mbcs"


def decode_output(raw, encoding=None):
    """Text of a tool's output bytes: `encoding` first (p4's charset, when known), then UTF-8, then (Windows) the ANSI
    code page, then the locale's encoding; latin-1 as the last resort never fails."""
    if not isinstance(raw, bytes):
        return ""
    tries = [encoding] if encoding else []
    tries.append("utf-8")
    if util.IS_WINDOWS:
        tries.append(ansi_encoding())
    tries.append(locale.getpreferredencoding(False) or "latin-1")
    for enc in tries:
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("latin-1")


def _first_line(output):
    """The first non-empty line of p4's output (bytes), shortened for a warning. p4 prints UTF-8 for a unicode-mode
    server, otherwise the bytes it has, which on a workstation are normally in the system code page."""
    if not isinstance(output, bytes):
        return ""
    text = decode_output(output)
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:200]
    return ""


# p4 output that means the server or the login is unavailable: after one of these, every later p4 call would fail
# (or hang until its timeout) the same way, so the run goes on offline without calling p4 again
_OFFLINE_RX = re.compile(r"connect to server failed|tcp connect|tcp receive failed|tcp send failed|"
                         r"connection refused|unable to connect|could not resolve|host unknown|timed out|"
                         r"partner exited unexpectedly|rpctransport|ssl connect|can't be established|"
                         r"session has expired|please login|p4passwd|password .*invalid|not logged in|"
                         r"client unknown|unknown client", re.I)
_CONNECT_RX = re.compile(r"connect to server failed|tcp |connection refused|unable to connect|could not resolve|"
                         r"host unknown|timed out|can't be established|partner exited|rpctransport|ssl connect", re.I)

RECONCILE_HOW = ("When p4 works again, re-run setup (it opens them for you), or open them with `p4 reconcile` on "
                 "the folder you open your agents in (preview first with `p4 reconcile -n`; P4V: Reconcile Offline "
                 "Work). reconcile honours P4IGNORE when it is set (`p4 set \"P4IGNORE=.p4ignore\"`), which keeps the "
                 "machine-local files AgentKit's .p4ignore block lists out (AgentKit/.local/, AgentKit/.backup/, "
                 "*.agentkit-new); without P4IGNORE, reconcile only the listed paths")


def _problem_lines(output, limit=2, encoding=None):
    """The first `limit` non-empty lines of p4's output (bytes), joined; p4 prints "Perforce client error:" on one
    line and the reason on the next."""
    if not isinstance(output, bytes):
        return ""
    text = decode_output(output, encoding)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return " ".join(lines[:limit])[:300]


class Perforce(object):
    def __init__(self, console, offline=False):
        self.console = console
        self.available = bool(util.which("p4"))
        self.output = ""                # first line p4 printed for the last command, shortened: for messages only
        self.problem = ""               # 7.1: what the last command's failure would be reported as (quiet calls)
        self.text = ""                  # everything p4 printed for the last command (stdout and stderr): match on this
        self.warned = False
        # offline: never call p4 (--offline, UAK_OFFLINE=1), or p4 could not reach the server / is not logged in:
        # every file is still written (a read-only one made writable), and reconciled later
        self.offline = bool(offline)
        self.offline_reason = "setup was run with --offline" if offline else ""
        self.unopened = []              # versioned paths written or deleted without being opened in Perforce

    def went_offline(self, problem):
        """Stop calling p4 for the rest of the run (the server or login is unavailable)."""
        if not self.offline:
            self.offline = True
            self.offline_reason = problem

    def _not_opened(self, problem, path=None):
        """A file is written or deleted anyway without being opened in Perforce (a read-only one has its read-only bit
        cleared): say so once per run, with how to open what was missed, instead of leaving it to be found later."""
        if path and path not in self.unopened:
            self.unopened.append(path)
        if self.warned or self.console is None:
            return
        self.warned = True
        if self.offline:
            text = ("%s. Setup carries on without Perforce: the files it writes are not opened in a changelist (and "
                    "p4 is not called again this run). %s." % (problem.rstrip("."), RECONCILE_HOW))
        else:
            text = ("%s. Setup carried on: files it could not open in Perforce were still written (read-only ones "
                    "made writable) or deleted, but they are not in a changelist. %s." % (problem.rstrip("."),
                                                                                           RECONCILE_HOW))
        # p4's output and the path can hold characters the console cannot print (a piped, non-UTF-8 stdout): replace
        # those rather than fail in the middle of writing a file
        encoding = getattr(getattr(self.console, "stream", None), "encoding", None)
        if encoding:
            try:
                text = text.encode(encoding, "replace").decode(encoding)
            except LookupError:
                pass
        self.console.warn(text)

    def _p4(self, path, *args, **kw):
        """Run `p4 <args> <path>`: True if it exited 0. p4 missing, not runnable, offline or failing is reported once;
        a connection or login failure switches the run to offline, so p4 is not called again. quiet=True (7.1): a
        plain failure of the command is not reported (the caller looks at `text` and decides; `problem` holds what
        would have been said); p4 missing or unreachable is still reported."""
        quiet = bool(kw.get("quiet"))
        command = "`p4 %s %s`" % (" ".join(args), path)
        self.output = self.text = self.problem = ""
        if self.offline:
            self._not_opened("Perforce is not used: %s" % self.offline_reason, path)
            return False
        if not self.available:
            self.went_offline("p4 was not found on PATH")
            self._not_opened("p4 was not found on PATH", path)
            return False
        # run next to the file so p4 picks up the workspace's P4CONFIG (.p4config) rather than the caller's cwd
        cwd = os.path.dirname(path)
        while cwd and not os.path.isdir(cwd):
            parent = os.path.dirname(cwd)
            cwd = "" if parent == cwd else parent
        try:
            proc = subprocess.run(["p4"] + list(args) + [path], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  timeout=30, cwd=cwd or None, env=_p4_env(cwd or os.getcwd()))
        except subprocess.TimeoutExpired:
            self.went_offline("%s did not answer within 30 seconds (is the server reachable?)" % command)
            self._not_opened(self.offline_reason, path)
            return False
        except (OSError, subprocess.SubprocessError) as exc:
            self.went_offline("%s could not run (%s)" % (command, exc))
            self._not_opened(self.offline_reason, path)
            return False
        self.output = _first_line(proc.stderr) or _first_line(proc.stdout)
        # match on the whole output: a long path pushes p4's message past the shortened line people see
        self.text = decode_output(proc.stdout) + "\n" + decode_output(proc.stderr)
        if proc.returncode != 0:
            detail = _problem_lines(proc.stderr) or _problem_lines(proc.stdout) or self.output
            problem = "%s failed: %s" % (command, detail or "exit code %s" % proc.returncode)
            self.problem = problem
            if _OFFLINE_RX.search(self.text):
                self.went_offline("p4 cannot reach the server or is not logged in (%s)" % detail)
                quiet = False
            if not quiet:
                self._not_opened(problem, path)
            return False
        return True

    def login_state(self, cwd=None):
        """("ok", ticket text) when `p4 login -s` says a ticket is valid, ("expired", message) when it is not,
        ("unknown", message) when p4 is missing, offline or did not answer. Never changes anything."""
        if self.offline:
            return "unknown", self.offline_reason
        if not self.available:
            return "unknown", "p4 was not found on PATH"
        try:
            proc = subprocess.run(["p4", "login", "-s"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15,
                                  cwd=cwd or None, env=_p4_env(cwd or os.getcwd()))
        except (OSError, subprocess.SubprocessError) as exc:
            return "unknown", "p4 login -s could not run (%s)" % exc
        text = _problem_lines(proc.stderr) or _problem_lines(proc.stdout) or _first_line(proc.stdout)
        if proc.returncode == 0:
            return "ok", text
        if _CONNECT_RX.search(decode_output(proc.stdout) + "\n" + decode_output(proc.stderr)):
            return "unknown", text        # the server is unreachable: nothing to say about the login
        return "expired", text or "exit code %s" % proc.returncode

    def set_executable(self, path):
        """Give a newly added launcher the text+x type so teammates sync it executable (best effort)."""
        if not self.offline and self.available:
            self._p4(path, "reopen", "-t", "text+x")

    def make_writable(self, path):
        """p4 edit; True only if the file really became writable (p4 exits 0 on many warnings, such as for a file that
        is not in the depot). On False the caller clears the read-only bit, which is reported here."""
        if not self._p4(path, "edit"):
            return False
        if os.access(path, os.W_OK):
            return True
        self._not_opened("`p4 edit %s` did not check it out (%s)" % (path, self.output or "it is still read-only"),
                         path)
        return False

    def added(self, path):
        self._p4(path, "add")

    def deleting(self, path):
        """Open for delete (also removes the local file). A file already opened for add/edit is reverted first,
        keeping the local copy, so the delete can go through; the caller removes whatever is left.
        7.1: p4 refuses to delete a file that is opened ("can't delete (already opened for edit)"); that is the
        normal case for AgentKit/manifest.json, which the uninstall has just saved, and for every file of a setup
        that was never submitted. It is no failure, so it is no longer reported as one: the file is reverted and
        then deleted, and a file that was only opened for add (it is not in the depot) is done after the revert.
        Only what still fails after that is reported."""
        if self._p4(path, "delete", quiet=True) and not os.path.exists(path):
            return
        if self.offline:
            return                      # reported by _p4 (p4 missing or not reachable)
        first, said = self.problem, (self.text or "").lower()
        opened_for_add = "opened for add" in said or "opened for move/add" in said
        if not os.path.exists(path):
            if first:
                self._not_opened(first, path)
            return
        if not self._p4(path, "revert", "-k", quiet=True):
            if self.offline:
                return
            # not opened at all: the first answer was the real one, reported as before 7.1
            self._not_opened(first or self.problem, path)
            return
        if opened_for_add:
            return                      # it was never in the depot: nothing to open for delete
        if not self._p4(path, "delete", quiet=True) and not self.offline:
            if not _P4_NOT_THERE.search(self.text or ""):
                self._not_opened(self.problem, path)


# --------------------------------------------------------------------------- local mode (answers["vcs_files"] local)
# Setup never opens, adds, deletes or submits anything then; these only ask which files are in version control (a
# read-only query), so that local mode leaves such files alone (a file teammates sync is never changed) and knows
# when AgentKit's own files have left version control. Each returns (states, why): states maps a workspace-relative
# path to {"depot": bool, "action": str, "have": bool, "change": str} for every asked file (or file below an asked
# folder) that is in version control or opened in it, and is None when the tool could not answer (then `why` says why).

P4_DELETING = ("delete", "move/delete")         # opened actions that take the file out of the depot at submit
# the start of the `why` p4_states gives when p4 uses a workspace (client) that does not hold this folder
WRONG_CLIENT = "p4 is set to the workspace"


def _state(depot=False, action="", have=False, change="", behind=False):
    return {"depot": bool(depot), "action": action or "", "have": bool(have), "change": change or "",
            "behind": bool(behind)}


def _rel_in(path, workspace):
    """`path` relative to `workspace` (posix), or None when it lies outside it."""
    try:
        rel = util.relposix(path, workspace)
    except ValueError:
        return None
    return None if rel == "." or rel.startswith("../") else rel


def git_states(workspace, rels, dirs=()):
    """git: what `git ls-files` lists (in the index: committed, or added and not committed yet) among `rels` and below
    the folders `dirs` (workspace-relative, ending in "/"). Every tracked file counts as {"depot": True}."""
    if not util.which("git"):
        return None, "git was not found on PATH"
    asked = list(rels) + [d.rstrip("/") for d in dirs]
    found = {}
    for i in range(0, len(asked), 200):
        chunk = asked[i:i + 200]
        try:
            proc = subprocess.run(["git", "-C", workspace, "ls-files", "-z", "--"] + chunk, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            return None, "`git ls-files` could not run (%s)" % exc
        if proc.returncode != 0:
            return None, "`git ls-files` failed: %s" % (_problem_lines(proc.stderr) or "exit code %s" % proc.returncode)
        for name in proc.stdout.decode("utf-8", "replace").split("\0"):
            if name:
                found[name.replace("\\", "/")] = _state(depot=True, have=True)
    return found, ""


def _git(workspace, *args, **kw):
    """`git -C <workspace> <args>`: its stdout bytes, or None when git is missing or fails. Read-only uses only."""
    if not util.which("git"):
        return None
    try:
        proc = subprocess.run(["git", "-C", workspace] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=kw.get("timeout", 60))
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout if proc.returncode == 0 else None


def git_toplevel(workspace):
    """The top folder of the git repository that holds `workspace`, or None."""
    out = _git(workspace, "rev-parse", "--show-toplevel")
    text = decode_output(out).strip() if out is not None else ""
    return os.path.normpath(text) if text else None


def git_index_bytes(workspace, rel):
    """What git holds for `rel` (workspace-relative) in its index (the content the last checkout, pull or `git add`
    put there), or None. Read-only."""
    return _git(workspace, "show", ":./" + rel)


def git_upstream_files(workspace, rels):
    """(upstream branch, [paths]): which of `rels` (workspace-relative files, or folders ending in "/") the current
    branch's upstream already holds, as of the last fetch (`git ls-tree`, read-only, no fetch). (None, []) without an
    upstream."""
    name = _git(workspace, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    name = decode_output(name).strip() if name is not None else ""
    if not name:
        return None, []
    out = _git(workspace, "ls-tree", "-r", "--name-only", "-z", "@{u}", "--", *[r.rstrip("/") for r in rels])
    if out is None:
        return None, []
    return name, [n for n in out.decode("utf-8", "replace").split("\0") if n]


# --- p4's own settings, as p4 sees them from a folder (`p4 set` is a local query that never contacts the server)

_SET_CACHE = {}
_SET_RX = re.compile(r"^(P4\w+)=(.*?)(?:\s+\(((?:config|set|enviro)[^)]*)\))?\s*$", re.I)
# p4 charsets (P4CHARSET, P4COMMANDCHARSET) and Python's codec for each; the UTF-16/32 ones need a UTF-8 command
# charset, so their paths are UTF-8 too
_P4_CODECS = {"utf8": "utf-8", "utf8-bom": "utf-8", "utf8unchecked": "utf-8", "utf8unchecked-bom": "utf-8",
              "utf16": "utf-8", "utf16-nobom": "utf-8", "utf16le": "utf-8", "utf16le-bom": "utf-8",
              "utf16be": "utf-8", "utf16be-bom": "utf-8", "utf32": "utf-8", "utf32-nobom": "utf-8",
              "utf32le": "utf-8", "utf32le-bom": "utf-8", "utf32be": "utf-8", "utf32be-bom": "utf-8",
              "winansi": "cp1252", "iso8859-1": "latin-1", "iso8859-5": "iso8859-5", "iso8859-7": "iso8859-7",
              "iso8859-15": "iso8859-15", "macosroman": "mac_roman", "shiftjis": "cp932", "eucjp": "euc_jp",
              "cp850": "cp850", "cp858": "cp858", "cp936": "cp936", "cp949": "cp949", "cp950": "cp950",
              "cp1251": "cp1251", "cp1253": "cp1253", "koi8-r": "koi8-r"}


def _p4_env(cwd):
    """The environment for a p4 run in `cwd`: p4 takes its current folder from PWD when that is set (Git Bash sets it
    to where the shell is), so PWD names `cwd` and the P4CONFIG search starts there."""
    env = dict(os.environ)
    if cwd:
        env["PWD"] = os.path.abspath(cwd)
    return env


def p4_settings(cwd):
    """{NAME: (value, note)} as `p4 set` shows them from `cwd`; note is p4's annotation ("config '<file>'", "set",
    "enviro") or "". None when p4 cannot run. Cached per folder."""
    key = os.path.normcase(os.path.abspath(cwd or "."))
    if key in _SET_CACHE:
        return _SET_CACHE[key]
    out = None
    if util.which("p4"):
        try:
            proc = subprocess.run(["p4", "set"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10,
                                  cwd=cwd or None, env=_p4_env(cwd))
            if proc.returncode == 0:
                out = {}
                for line in decode_output(proc.stdout).splitlines():
                    m = _SET_RX.match(line.strip())
                    if m:
                        out[m.group(1).upper()] = (m.group(2).strip(), (m.group(3) or "").strip())
        except (OSError, subprocess.SubprocessError):
            out = None
    _SET_CACHE[key] = out
    return out


def p4_config_file(cwd, settings=None):
    """The P4CONFIG file p4 reads from `cwd`, or None. P4CONFIG names it (the environment, else `p4 set`: on Windows
    usually the registry), and p4 searches for it from `cwd` upwards; with P4CONFIG unset p4 reads no such file, so a
    .p4config or p4config.txt lying there is never taken for one."""
    for _value, note in (settings or {}).values():
        m = re.match(r"config\s+'(.+)'$", note or "", re.I)
        if m and os.path.isfile(m.group(1)):
            return os.path.normpath(m.group(1))
    name = os.environ.get("P4CONFIG") or ((settings or {}).get("P4CONFIG") or ("", ""))[0]
    if not name or name.lower() == "noconfig":
        return None
    if os.path.isabs(name):
        return name if os.path.isfile(name) else None
    d = os.path.abspath(cwd or ".")
    while True:
        hit = os.path.join(d, name)
        if os.path.isfile(hit):
            return hit
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _config_value(path, name):
    m = re.search(r"^\s*%s\s*=\s*(.*?)\s*$" % re.escape(name), util.read_text(path) or "", re.M | re.I)
    return m.group(1) if m else ""


def p4_setting(cwd, name, offline=False):
    """(value, source, config file) of a p4 setting as p4 uses it from `cwd`, in p4's own order: the P4CONFIG file
    ("config"), the environment ("env"), else `p4 set` (the registry or p4 enviro file: "set"). value is "" when unset
    and None when it could not be read (p4 missing or offline, and neither a P4CONFIG named in the environment nor the
    environment has it)."""
    settings = None if offline else p4_settings(cwd)
    if settings is not None:
        value, note = settings.get(name, ("", ""))
        if (note or "").lower().startswith("config"):
            return value, "config", p4_config_file(cwd, settings)
        if os.environ.get(name):
            return os.environ[name], "env", None
        return value, "set", None
    cfg = p4_config_file(cwd, None)
    if cfg and _config_value(cfg, name):
        return _config_value(cfg, name), "config", cfg
    if os.environ.get(name):
        return os.environ[name], "env", None
    return None, "set", None


def p4_cwd(start, workspace):
    """The folder setup runs p4 in for this project, and names for the commands it prints: the workspace, unless the
    project's P4CONFIG file (searched from `start`, the project folder, upwards) lies below it, then that file's
    folder, so p4 reads this workspace's settings as setup's per-file p4 calls do."""
    if not start or not util.which("p4"):
        return workspace
    cfg = p4_config_file(start, p4_settings(start))
    if not cfg:
        return workspace
    d = os.path.dirname(os.path.abspath(cfg))
    ws = os.path.abspath(workspace)
    above = os.path.normcase(ws) == os.path.normcase(d) or os.path.normcase(ws).startswith(
        os.path.normcase(d).rstrip(os.sep) + os.sep)
    return workspace if above else d


def p4_encoding(cwd, offline=False):
    """The encoding p4 reads paths in (stdin and -x files) and prints them in. Windows: the ANSI code page, unless
    P4COMMANDCHARSET or P4CHARSET (P4CONFIG file, environment or `p4 set`) names another charset (utf8, for a unicode
    server). Elsewhere p4 passes the file system's bytes through."""
    if not util.IS_WINDOWS:
        return sys.getfilesystemencoding() or "utf-8"
    for name in ("P4COMMANDCHARSET", "P4CHARSET"):
        value = (p4_setting(cwd, name, offline)[0] or "").strip().lower()
        if value and value not in ("none", "auto"):
            return _P4_CODECS.get(value, ansi_encoding())
    return ansi_encoding()


def encode_p4_list(lines, encoding):
    """The bytes of a `p4 -x` list file: one path per line in p4's encoding (UTF-8 for a path that encoding cannot
    hold, which p4 could not take anyway)."""
    text = "\n".join(lines) + "\n"
    try:
        return text.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return text.encode("utf-8")


def _p4_info(cwd):
    """{clientName, clientRoot, caseHandling, ...} from `p4 -ztag info` (read-only), {} when it cannot be had."""
    try:
        proc = subprocess.run(["p4", "-ztag", "info"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
                              cwd=cwd or None, env=_p4_env(cwd))
    except (OSError, subprocess.SubprocessError):
        return {}
    out = {}
    for line in decode_output(proc.stdout).splitlines():
        m = re.match(r"^\.\.\.\s+(\w+)\s?(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def _wrong_client(cwd, line):
    """The `why` for a p4 answer that this folder is not in the workspace p4 uses."""
    info = _p4_info(cwd)
    name, root = info.get("clientName") or os.environ.get("P4CLIENT") or "?", info.get("clientRoot") or ""
    if not root:
        m = re.search(r"client'?s root '(.*)'", line)
        root = m.group(1) if m else "?"
    return ("%s %s (root %s), which does not include this folder: set P4CLIENT to the workspace that maps this "
            "folder, or set P4CONFIG so p4 reads this workspace's .p4config" % (WRONG_CLIENT, name, root))


# 7.92, from the owner's Windows PC: "`p4 fstat` failed: ... - must create client 'DevPC' to access local files". No
# workspace was set for the folder, so p4 used its default, the computer's name, and the server has no workspace by that
# name. Setup then looks for the owner's workspace whose root holds the project folder and uses it for this run.
_P4_NO_CLIENT = re.compile(r"must create client '([^']+)'", re.I)
P4_NOTES = []           # what setup found out about p4's workspace this run, for the notes at the end


def p4_workspace_for(folder, cwd=None):
    """7.92: the name of the user's Perforce workspace whose root (or one of its AltRoots) holds `folder`, the
    deepest root first; "" when there is none, or more than one at the same depth, or p4 cannot be asked. Read-only:
    `p4 -ztag info` for the user and the computer, `p4 -ztag clients -u <user>` for the workspaces."""
    info = _p4_info(cwd or folder)
    user, host = info.get("userName") or "", (info.get("clientHost") or "").lower()
    if not user:
        return ""
    try:
        proc = subprocess.run(["p4", "-ztag", "clients", "-u", user], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=30, cwd=cwd or folder or None, env=_p4_env(cwd or folder))
    except (OSError, subprocess.SubprocessError):
        return ""
    target = os.path.normcase(os.path.abspath(folder))
    hits, block = [], {}
    for line in decode_output(proc.stdout).splitlines() + [""]:
        m = re.match(r"^\.\.\.\s+(\w+)\s?(.*)$", line)
        if m:
            key = m.group(1)
            if key.startswith("AltRoots"):
                block.setdefault("alt", []).append(m.group(2).strip())
            else:
                block[key] = m.group(2).strip()
            continue
        if block:
            name, owner_host = block.get("client", ""), block.get("Host", "").lower()
            for root in [block.get("Root", "")] + block.get("alt", []):
                r = os.path.normcase(os.path.abspath(root)) if root else ""
                if name and r and (target == r or target.startswith(r.rstrip("\\/") + os.sep)) and \
                        (not owner_host or not host or owner_host == host):
                    hits.append((len(r), name))
                    break
            block = {}
    if not hits:
        return ""
    hits.sort(reverse=True)
    if len(hits) > 1 and hits[0][0] == hits[1][0]:
        return ""                   # two workspaces hold it at the same depth: the owner must choose
    return hits[0][1]


def p4_no_client(cwd, line):
    """7.92: p4 named a workspace the server does not have (the default: this computer's name). Use the user's
    workspace that holds this folder, when there is exactly one, for the rest of this run (P4CLIENT in setup's own
    environment; a P4CONFIG file would have named one already), and say so. Returns True when one was found."""
    m = _P4_NO_CLIENT.search(line or "")
    wrong = m.group(1) if m else "?"
    found = p4_workspace_for(cwd, cwd)
    if found and found != wrong:
        os.environ["P4CLIENT"] = found
        _SET_CACHE.clear()
        note = ("Perforce: no workspace was set for this folder, so p4 used its default, this computer's name (%s), "
                "and the server has no workspace by that name. Setup used your workspace %s, whose root holds this "
                "folder. To make p4 and P4V use it here too, run once in a command window: p4 set P4CLIENT=%s"
                % (wrong, found, found))
        if note not in P4_NOTES:
            P4_NOTES.append(note)
        return True
    return False


def _config_names_client(folder):
    """7.92: whether the P4CONFIG file p4 reads for `folder` (the file named by P4CONFIG in the environment, the first
    one found from the folder upwards) names a workspace (P4CLIENT=...). Read here, without asking p4."""
    name = os.environ.get("P4CONFIG", "").strip()
    if not name or os.path.basename(name) != name:
        return False
    d = os.path.abspath(folder)
    while True:
        path = os.path.join(d, name)
        if os.path.isfile(path):
            text = util.read_text(path) or ""
            return any(re.match(r"\s*P4CLIENT\s*=\s*\S", line) for line in text.splitlines())
        parent = os.path.dirname(d)
        if parent == d:
            return False
        d = parent


def p4_ensure_client(folder):
    """7.92: once per setup run, before p4 opens anything: when p4's workspace for this folder does not exist on the
    server (`p4 -ztag info` has a client name but no client root: no P4CLIENT or P4CONFIG names one, so p4 uses this
    computer's name), use the user's workspace that holds the folder for this run (p4_no_client). Read-only; quiet
    when p4 is missing, offline or fine."""
    if not util.which("p4") or os.environ.get("P4CLIENT") or _config_names_client(folder):
        return                      # a workspace is named: p4 opens nothing under the computer's name
    info = _p4_info(folder)
    name = info.get("clientName") or ""
    if not info.get("userName") or info.get("clientRoot") or not name:
        return
    p4_no_client(folder, "must create client '%s'" % name.strip("*"))


def no_client_why(line):
    """7.92: the plain words for "must create client" when no workspace of the user holds this folder."""
    m = _P4_NO_CLIENT.search(line or "")
    wrong = m.group(1) if m else "?"
    return ("p4 has no workspace set for this folder: it used its default, this computer's name (%s), and the server "
            "has no workspace by that name, and none of your workspaces has this folder under its root. In P4V, look "
            "at the name of the workspace that holds this project (above the files on the left), then run once in a "
            "command window: p4 set P4CLIENT=<that name>. If no workspace holds it yet, make one in P4V (Connection, "
            "New Workspace) with this folder under its root" % wrong)


_P4_GONE = ("delete", "move/delete", "purge", "archive")
_P4_NOT_THERE = re.compile(r"no such file|not on client|not in client view|file\(s\) not", re.I)
_P4_NOT_IN_VIEW = re.compile(r"not in client view", re.I)
_P4_NOT_UNDER_ROOT = re.compile(r"not under client'?s root", re.I)


def p4_states(workspace, rels, dirs=(), start=None, _retry=False):
    """Perforce: one `p4 -ztag -x - fstat` (a query that opens nothing; the paths go on stdin, in p4's encoding, so
    any number fit one call) for `rels` and everything below the folders `dirs` (`<folder>/...`), run in p4_cwd (from
    `start`, the project folder). "depot": a live head revision (submitted, not deleted at head); "action": how it is
    opened on this client (add, edit, delete, ...) and "change" in which changelist; "have": synced here (haveRev);
    "behind": synced at an older revision than the head (haveRev is not headRev: a teammate submitted a newer one).
    A folder p4's workspace does not include is "cannot ask", never "nothing is versioned"."""
    if not util.which("p4"):
        return None, "p4 was not found on PATH"
    cwd = p4_cwd(start, workspace)
    enc = p4_encoding(cwd)
    args = [os.path.join(workspace, *r.split("/")) for r in rels]
    args += [os.path.join(workspace, *d.rstrip("/").split("/")) + os.sep + "..." for d in dirs]
    if not args:
        return {}, ""
    try:
        data = ("\n".join(args) + "\n").encode(enc)
    except (UnicodeEncodeError, LookupError):
        return None, ("this folder's path (%s) holds characters p4 cannot read in this computer's code page (%s)"
                      % (workspace, enc))
    try:
        proc = subprocess.run(["p4", "-ztag", "-x", "-", "fstat", "-T",
                               "clientFile,headAction,headRev,haveRev,action,change"],
                              input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90, cwd=cwd,
                              env=_p4_env(cwd))
    except subprocess.TimeoutExpired:
        return None, "`p4 fstat` did not answer within 90 seconds (is the server reachable?)"
    except (OSError, subprocess.SubprocessError) as exc:
        return None, "`p4 fstat` could not run (%s)" % exc
    out = decode_output(proc.stdout, enc)
    err = decode_output(proc.stderr, enc)
    detail = _problem_lines(proc.stderr, encoding=enc) or _problem_lines(proc.stdout, encoding=enc)
    if _OFFLINE_RX.search(err) or _OFFLINE_RX.search(out[:400]):
        return None, "p4 cannot reach the server or is not logged in (%s)" % detail
    lines = [l for l in err.splitlines() if l.strip()]
    no_client = next((l for l in lines if _P4_NO_CLIENT.search(l)), None)
    if no_client:
        # 7.92: p4 used a workspace the server does not have (this computer's name): the user's own that holds this
        # folder, once, else the plain words of what to do
        if not _retry and p4_no_client(cwd, no_client):
            return p4_states(workspace, rels, dirs, start, _retry=True)
        return None, no_client_why(no_client)
    root = next((l for l in lines if _P4_NOT_UNDER_ROOT.search(l)), None)
    if root:
        return None, _wrong_client(cwd, root)
    unexplained = [l for l in lines if not _P4_NOT_THERE.search(l)]
    if proc.returncode != 0 and "... " not in out and unexplained:
        return None, "`p4 fstat` failed: %s" % (detail or "exit code %s" % proc.returncode)
    if "... " not in out and len([l for l in lines if _P4_NOT_IN_VIEW.search(l)]) >= len(args):
        # not one asked path is in the workspace's view: p4 uses a workspace that does not map this folder
        return None, _wrong_client(cwd, "")
    records = []
    block = {}
    for line in out.splitlines() + [""]:
        m = re.match(r"^\.\.\.\s+(\w+)\s?(.*)$", line)
        if m:
            block[m.group(1)] = m.group(2).strip()
            continue
        if not line.strip() and block:
            records.append(block)
            block = {}
    found = {}
    respell = _respeller(rels, dirs, cwd)
    for block in records:
        rel = _rel_in(os.path.normpath(block.get("clientFile", "")), workspace) if block.get("clientFile") else None
        head = block.get("headAction", "")
        depot = bool(head) and head not in _P4_GONE
        action = block.get("action", "")
        if rel and (depot or action):
            have = block.get("haveRev", "")
            found[respell(rel)] = _state(depot=depot, action=action, have=bool(have),
                                         change=block.get("change", "") if action else "",
                                         behind=bool(have) and depot and have != block.get("headRev", have))
    return found, ""


def _respeller(rels, dirs, cwd):
    """fstat names a file in the depot's spelling. Where file names are not case-sensitive (Windows and macOS, or a
    case-insensitive server), a file setup asked about under another case is the same file: give it back the asked
    spelling (a file below an asked folder gets the folder's), so it matches setup's own paths."""
    exact = set(rels)
    folded = dict((r.casefold(), r) for r in rels)
    folders = [(d.casefold(), d) for d in dirs]
    state = {"insensitive": util.IS_WINDOWS or sys.platform == "darwin" or None}

    def respell(rel):
        if rel in exact or any(rel.startswith(d) for _f, d in folders):
            return rel
        lo = rel.casefold()
        hit = folded.get(lo) or next((d + rel[len(d):] for f, d in folders if lo.startswith(f)), None)
        if hit is None:
            return rel
        if state["insensitive"] is None:
            state["insensitive"] = _p4_info(cwd).get("caseHandling", "").lower() == "insensitive"
        return hit if state["insensitive"] else rel
    return respell


def p4_print(path, cwd):
    """The depot's head revision of `path` (`p4 print -q`, read-only), or None."""
    if not util.which("p4"):
        return None
    try:
        proc = subprocess.run(["p4", "print", "-q", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
                              cwd=cwd or None, env=_p4_env(cwd))
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or proc.stderr.strip():
        return None
    return proc.stdout


LOCAL_P4IGNORE = ".agentkit.p4ignore"


def p4ignore_setting(workspace, offline=False):
    """(value, source, config file) of P4IGNORE as p4 sees it here (p4_setting): the P4CONFIG file p4 reads ("config"),
    else the environment ("env"), else `p4 set` (the registry or p4 enviro file: "set"). Where P4CONFIG comes from is
    asked of p4 too (on Windows usually the registry), so a .p4config p4 does not read is never named. value is ""
    when unset and None when it could not be read (p4 missing or offline, and neither a P4CONFIG named in the
    environment nor the environment has it)."""
    return p4_setting(workspace, "P4IGNORE", offline)


def p4ignore_names(value):
    """The entries of a P4IGNORE value, as written (absolute paths kept)."""
    sep = ";" if util.IS_WINDOWS else ":"
    return [v.strip() for v in (value or "").split(sep) if v.strip()]


def p4ignore_value_with_kit(value, workspace=None, vcs_root=None):
    """The full P4IGNORE value that keeps the user's entries (as written) and adds LOCAL_P4IGNORE; with no entries
    yet, the ignore files p4 would otherwise use by default (.p4ignore, and p4ignore.txt where it exists)."""
    sep = ";" if util.IS_WINDOWS else ":"
    names = p4ignore_names(value)
    if not names:
        names = [n for n in (".p4ignore", "p4ignore.txt") if any(
            os.path.isfile(os.path.join(r, n)) for r in (workspace, vcs_root) if r)] or [".p4ignore"]
    return sep.join(names + [LOCAL_P4IGNORE])


def p4ignore_names_kit(value):
    return LOCAL_P4IGNORE in [os.path.basename(v.replace("\\", "/")) for v in p4ignore_names(value)]


def p4ignore_advice(workspace, vcs_root, offline=False):
    """How to make p4 reconcile / P4V's Reconcile Offline Work skip AgentKit's local files: P4IGNORE must name
    LOCAL_P4IGNORE. The whole value is built first and the printed `p4 set` command quotes the whole assignment, so
    the `;` of a Windows list survives PowerShell and Git Bash. Where P4IGNORE comes from the environment or the
    P4CONFIG file, that is the place to change (`p4 set` would be overridden by it). Returns "" when P4IGNORE
    already names it."""
    value, source, config = p4ignore_setting(workspace, offline)
    if value and p4ignore_names_kit(value):
        return ""
    full = p4ignore_value_with_kit(value, workspace, vcs_root)
    # `p4 set` saves the setting for this user (the registry on Windows), so any folder works
    where = ("in a Command Prompt (Start menu, type cmd, press Enter; any folder works)" if util.IS_WINDOWS else
             "in a terminal (any folder works)")
    if source == "config":
        return "change the P4IGNORE line in %s to `P4IGNORE=%s` (it reads `P4IGNORE=%s`)" % (
            config or "your P4CONFIG file", full, value)
    if source == "env":
        return ("set your P4IGNORE environment variable to `%s` (now `%s`; `p4 set` cannot override the environment)"
                % (full, value))
    if value is None:
        return ("run this once %s: `p4 set \"P4IGNORE=%s\"` (setup does not run it; if `p4 set` already shows a "
                "P4IGNORE, keep its entries in front of %s)" % (where, full, LOCAL_P4IGNORE))
    return "run this once %s: `p4 set \"P4IGNORE=%s\"` (setup does not run it)" % (where, full)
