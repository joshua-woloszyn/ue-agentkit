"""Turns desired outputs + the previous manifest into a plan of file actions, then applies it safely.

Ownership rules (content/kit/MAINTAINING.md, "Rules that must not break"):
  * whole files we own are hashed (line-ending normalized); if you edited one we keep yours and write <file>.agentkit-new
  * shared files only get managed blocks / JSON keys / list items / ini keys / plugin entries we track individually
  * anything we produced before and no longer produce is removed (only if unmodified), restoring previous values
  * values that were already there are yours (also when equal to ours): never tracked, changed or removed; ini keys
    and plugin entries record your previous value and get it back
  * an ini key or plugin entry you changed after we wrote it (a plugin you turned off) is yours: kept on re-runs
  * in a machine-local file (Saved/) whose entry the committed manifest may have recorded on another machine, we only
    remove our own value: never restore that machine's previous value or create the file; the file is deleted (backed
    up first) only when nothing is left in it
  * paths that are one physical file (CLAUDE.md linked to AGENTS.md) are written once, under one path
  * a file whose block markers are damaged is not touched; JSON files we did not create always stay valid JSON
  * nothing is ever written or deleted outside the root (except explicitly allowed paths such as .git/info/exclude);
    entries of the old manifest may also lie in old_roots (where agents were opened before the workspace changed)
"""

import json
import os
import re
import shutil
import time
from collections import OrderedDict

from agentkit import formats, util
from agentkit.outputs import BlockOut, FileOut, IniOut, JsonListOut, JsonOut, UpluginOut

NEW_SUFFIX = ".agentkit-new"
LAUNCHER_NAMES = ("uak", "agentkit")     # the POSIX launchers (no extension); uak.cmd / agentkit.cmd are Windows


class Action(object):
    def __init__(self, path, op, detail="", data=None, backup=False, hint=""):
        self.path = path            # posix, relative to root
        self.op = op                # create | update | unchanged | delete | conflict | skip
        self.detail = detail
        self.data = data            # bytes to write (None for delete/skip/unchanged)
        self.backup = backup
        self.hint = hint            # e.g. a snippet the user can paste

    def __repr__(self):
        return "<%s %s %s>" % (self.op, self.path, self.detail)


class Plan(object):
    def __init__(self):
        self.actions = []
        self.entries = []           # new manifest entries
        self.notes = []
        self.old_root_paths = set() # paths outside the root that are allowed because an old entry lies in an old root

    def changed(self):
        return [a for a in self.actions if a.op in ("create", "update", "delete")]

    def by_op(self, op):
        return [a for a in self.actions if a.op == op]


def entry_key(e):
    kind = e["kind"]
    if kind == "file":
        return ("file", e["path"])
    if kind == "block":
        return ("block", e["path"], e["id"])
    if kind in ("json", "jsonlist"):
        return (kind, e["path"], tuple(e["key"]))
    if kind == "ini":
        return ("ini", e["path"], e["section"], e["key"])
    if kind == "uplugin":
        return ("uplugin", e["path"], e["name"])
    return (kind, e.get("path"))


def _owned(entry, digest):
    """True if `digest` is a hash we recorded for this entry (pending_sha: written by an interrupted run)."""
    return bool(entry and digest and digest in (entry.get("sha"), entry.get("pending_sha")))


def _same_json(a, b):
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def ini_kept(entry, current):
    """True when ini manifest `entry`'s key now holds `current`, a value other than the one AgentKit last wrote
    (entry["value"]): you changed it since, so it is yours, kept like an edited JSON value. An absent key, AgentKit's
    own value, and what a run that stopped part way may already have written are AgentKit's: an entry that run was
    adding or taking back ("pending"), or the new value of an existing one (its hash is the entry's "pending_sha", see
    state.union_entries)."""
    value = entry.get("value")
    return (current is not None and isinstance(value, str) and current != value and not entry.get("pending")
            and util.sha(current) != entry.get("pending_sha"))


def plugin_kept(entry, doc):
    """True when AgentKit enabled manifest `entry`'s plugin and you turned it off since: Edit > Plugins removes the
    reference of a plugin that is off by default (FProjectManager::SetPluginEnabled), a hand edit sets "Enabled":
    false. A pending entry (a run that stopped part way was enabling it or turning it off, see ini_kept) is still
    AgentKit's."""
    return not entry.get("pending") and not doc.plugin_state(entry["name"])


def take_back_ini(doc, entry, path):
    """Edits IniDoc `doc` (file `path`) as a run that no longer writes ini manifest `entry` does. Returns "kept" when
    the key holds a value you changed since (ini_kept: it stays), "changed" when `doc` changed, else None.
    The value AgentKit replaced (entry["previous"]) is put back, or the key removed when there was none. In a
    machine-local file (not versioned_path: Saved/) the entry may have been recorded on another machine, since the
    manifest is committed, so there AgentKit's own value is only removed: another user's previous value is never
    written into this machine's file."""
    section, key = entry["section"], entry["key"]
    current = doc.get(section, key)
    if ini_kept(entry, current):
        return "kept"
    previous = entry.get("previous")
    if previous is None or not versioned_path(path):
        if current is None:
            return None
        doc.delete(section, key)
        return "changed"
    if current == previous:
        return None
    doc.set(section, key, previous)
    return "changed"


def _posix_basename(path):
    return path.rsplit("/", 1)[-1]


# 7.1: a hook entry is AgentKit's by what it runs, not by being exactly the entry setup wrote. A command that starts
# AgentKit's launcher (AgentKit/tools/uak, uak.cmd or uak.py) with the word `hook` runs AgentKit's hook, whatever
# the owner changed around it (a timeout, a matcher).
_HOOK_RUN = re.compile(r"""([^\s"']*AgentKit[/\\]+tools[/\\]+uak(?:\.cmd|\.py)?)\\?["']?\)?\s+hook\s+([a-z][a-z-]*)"""
                       r"""(?:\s+--agent\s+([A-Za-z0-9_-]+))?""")
# 10.55 (M35e): double-quoted sh launcher path with spaces or escaped quotes/$/backticks
_HOOK_QUOTED_RUN = re.compile(
    r'"((?:\\.|[^"\n])*?AgentKit[/\\]+tools[/\\]+uak(?:\.cmd|\.py)?)"\s+hook\s+([a-z][a-z-]*)'
    r'(?:\s+--agent\s+([A-Za-z0-9_-]+))?'
)
# 9.9: Factory Droid, Goose and Qwen Code put the launcher path into a shell variable `f="..."` and run `exec sh "$f"`.
_HOOK_VAR_RUN = re.compile(
    r"""f=\\?["']([^"'\n]*AgentKit[/\\]+tools[/\\]+uak(?:\.cmd|\.py)?)\\?["'];[^;\n]*;[^\n]*?"""
    r"""\\?["']\$f\\?["']\s+hook\s+([a-z][a-z-]*)(?:\s+--agent\s+([A-Za-z0-9_-]+))?"""
)
# 10.50: Codex on Windows walks up in PowerShell using Join-Path $d '<rel uak.cmd>'.
_HOOK_PS_JOIN_RUN = re.compile(
    r"""Join-Path\s+\$d\s+'([^'\n]*(?:''[^'\n]*)*AgentKit[/\\]+tools[/\\]+uak(?:\.cmd|\.py)?)'\)\s+hook\s+([a-z][a-z-]*)"""
    r"""(?:\s+--agent\s+([A-Za-z0-9_-]+))?"""
)


# 10.52: JSON exec-form hook entries ("args": [..., "AgentKit/tools/uak.py", "hook", "<event>", "--agent", "<agent>"]).
_HOOK_EXEC_JSON_RUN = re.compile(
    r'"([^"\n]*AgentKit[/\\]+tools[/\\]+uak\.py)"\s*,\s*"hook"\s*,\s*"([a-z][a-z-]*)"'
    r'(?:\s*,\s*"--agent"\s*,\s*"([A-Za-z0-9_-]+)")?'
)


def hook_command_texts(item, depth=0):
    """Every command text of a hook entry of any of the hooked agents' layouts: "command" (with "args", the form that
    starts Python directly), "commandWindows" (Codex on Windows), "bash" and "powershell" (Copilot), and the handlers
    under "hooks" (Claude Code, Gemini CLI, Antigravity, Codex, Qwen Code, Factory Droid, Goose)."""
    out = []
    if not isinstance(item, dict) or depth > 3:
        return out
    command = item.get("command")
    if isinstance(command, str):
        args = item.get("args")
        out.append(" ".join([command] + [str(a) for a in args]) if isinstance(args, list) else command)
    for key in ("bash", "powershell", "commandWindows"):
        if isinstance(item.get(key), str):
            out.append(item[key])
    inner = item.get("hooks")
    if isinstance(inner, list):
        for handler in inner:
            out.extend(hook_command_texts(handler, depth + 1))
    return out


def hook_runs(item):
    """What of AgentKit's a hook entry runs: a frozenset of (launcher as written, event, agent), empty for an entry
    that does not run AgentKit's hook. Two entries with the same set run the same hook calls."""
    found = set()
    for text in hook_command_texts(item):
        covered = []
        for rx in (_HOOK_PS_JOIN_RUN, _HOOK_VAR_RUN, _HOOK_QUOTED_RUN, _HOOK_RUN):
            for m in rx.finditer(text):
                s, e = m.span()
                if rx is _HOOK_RUN and any(cs <= s and e <= ce for cs, ce in covered):
                    continue
                if rx is not _HOOK_RUN:
                    covered.append((s, e))
                launcher = _unescape_launcher(m.group(1), from_ps=(rx is _HOOK_PS_JOIN_RUN), from_json=False)
                found.add((launcher, m.group(2), m.group(3) or ""))
    return frozenset(found)


def hook_calls(item):
    """The hook calls of hook_runs without the launcher's spelling: a frozenset of (event, agent)."""
    return frozenset((event, agent) for _launcher, event, agent in hook_runs(item))


def _unescape_launcher(raw, from_ps=False, from_json=False):
    """Unescape shell/JSON/PowerShell escapes in a matched launcher path without corrupting folder names."""
    s = raw or ""
    if from_ps:
        return s.replace("''", "'").replace("\\", "/")
    if from_json:
        s = s.replace('\\"', '"').replace("\\\\", "\\")
    # Unescape sh double-quote escapes (\$ \` \" \\) without turning escaped characters into path separators
    out, i, n = [], 0, len(s)
    while i < n:
        if s[i] == "\\" and i + 1 < n and s[i + 1] in ('$', '`', '"', '\\'):
            out.append(s[i + 1])
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out).replace("\\", "/")


def _launcher_matches_prefix(launcher_posix, want):
    parts = [part for part in launcher_posix.split("/") if part]
    before = parts[:parts.index("AgentKit")] if "AgentKit" in parts else []
    if want:
        return before[-len(want):] == want or (bool(before) and before[-1] == want[-1].split(" ")[-1])
    last = before[-1] if before else ""
    return not last or last[0] in "$.(%" or "}" in last or ":" in last


def _iter_hook_handlers(node):
    """Yield individual leaf hook handler dicts from a parsed JSON hook config."""
    if isinstance(node, list):
        for x in node:
            for h in _iter_hook_handlers(x):
                yield h
    elif isinstance(node, dict):
        if any(isinstance(node.get(k), str) for k in ("command", "bash", "powershell", "commandWindows")):
            yield node
        for v in node.values():
            if isinstance(v, (dict, list)):
                for h in _iter_hook_handlers(v):
                    yield h


def _text_hook_matches(body, from_json=False):
    covered = []
    matches = []
    rxs = (_HOOK_PS_JOIN_RUN, _HOOK_VAR_RUN, _HOOK_EXEC_JSON_RUN, _HOOK_RUN) if from_json else (
        _HOOK_PS_JOIN_RUN, _HOOK_VAR_RUN, _HOOK_QUOTED_RUN, _HOOK_EXEC_JSON_RUN, _HOOK_RUN)
    for rx in rxs:
        for m in rx.finditer(body):
            s, e = m.span()
            if rx is _HOOK_RUN and any(cs <= s and e <= ce for cs, ce in covered):
                continue
            if rx is not _HOOK_RUN:
                covered.append((s, e))
            matches.append((s, e, rx, m))
    matches.sort(key=lambda t: t[0])
    out = []
    for s, e, rx, m in matches:
        raw = _unescape_launcher(m.group(1), from_ps=(rx is _HOOK_PS_JOIN_RUN), from_json=from_json)
        out.append((s, e, rx, m, raw))
    return out


def text_hook_lines(text, prefix=""):
    """How many places in `text` (a settings or hook file of any agent) run the hook of the AgentKit folder at
    `prefix` ("" for one in the folder the file's agent is started in, "Game/" for one below it). A line of another
    project that shares the workspace (its launcher sits in another folder) is not counted."""
    want = [part for part in prefix.replace("\\", "/").split("/") if part]
    body = text or ""
    stripped = body.lstrip()
    if stripped.startswith(("{", "[")):
        try:
            parsed = json.loads(body)
        except ValueError:
            parsed = None
        if isinstance(parsed, (dict, list)):
            count = 0
            for handler in _iter_hook_handlers(parsed):
                seen_in_handler = set()
                for cmd_text in hook_command_texts(handler):
                    for _s, _e, _rx, m, raw in _text_hook_matches(cmd_text, from_json=False):
                        if not _launcher_matches_prefix(raw, want):
                            continue
                        key = (m.group(2), m.group(3) or "")
                        if key not in seen_in_handler:
                            seen_in_handler.add(key)
                            count += 1
            return count
    count = 0
    last_on_line = {}
    for s, e, rx, m, raw in _text_hook_matches(body, from_json=True):
        if not _launcher_matches_prefix(raw, want):
            continue
        if rx is _HOOK_EXEC_JSON_RUN:
            count += 1
            continue
        # Deduplicate multi-branch fallback chains (e.g. Windows cmd `if exist ... else if exist ...`) on one line
        # that invoke the same (event, agent), while keeping separate JSON objects or chained `;` commands distinct.
        line_no = body.count("\n", 0, s)
        key = (line_no, m.group(2), m.group(3) or "")
        prev_e = last_on_line.get(key)
        if prev_e is not None and not any(ch in body[prev_e:s] for ch in ("}", ";")):
            last_on_line[key] = e
            continue
        last_on_line[key] = e
        count += 1
    return count


def _hook_launchers(items):
    out = set()
    for item in items or []:
        out.update(run[0] for run in hook_runs(item))
    return out


def _hook_difference(mine, theirs):
    """The fields in which the owner's edited hook entry differs from AgentKit's, for a note ("timeout, matcher")."""
    names = []

    def walk(a, b, prefix=""):
        if isinstance(a, dict) and isinstance(b, dict):
            for key in list(a) + [k for k in b if k not in a]:
                if a.get(key) != b.get(key):
                    walk(a.get(key), b.get(key), key)
        elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
            for x, y in zip(a, b):
                walk(x, y, prefix)
        elif prefix and prefix not in names:
            names.append(prefix)
    walk(mine, theirs)
    return ", ".join(names) or "its fields"


def _prune_empty_dicts(node):
    """Remove empty dict values from a dict tree, bottom up (lists are left alone)."""
    if not isinstance(node, dict):
        return
    for key in list(node):
        value = node[key]
        if isinstance(value, dict):
            _prune_empty_dicts(value)
            if not value:
                del node[key]


# folders and suffixes AgentKit's own ignore block (.p4ignore / .gitignore) keeps out of version control
LOCAL_DIR_NAMES = (".local", ".backup")


def versioned_path(path):
    """False for machine-local files that must never be opened for add, edit or delete in Perforce: anything in a
    Saved/ folder (Unreal's per-user, per-machine state, such as the editor's preferences ini), AgentKit's .local/
    and .backup/ folders, and the <file>.agentkit-new copies written beside a file you edited (all three are in
    AgentKit's .p4ignore block, so `p4 add` would only warn or fail). `path` is relative to the workspace root, so a
    workspace that itself lives under some "Saved" folder is not affected."""
    if os.path.isabs(path):
        return True
    posix = path.replace("\\", "/")
    if posix.endswith(NEW_SUFFIX):
        return False
    parts = posix.split("/")[:-1]
    return not any(part.lower() == "saved" or part in LOCAL_DIR_NAMES for part in parts)


class Writer(object):
    def __init__(self, root, console=None, policy="keep", vcs=None, backup_dir=None, allow_outside=None,
                 readopt=False, old_roots=None):
        self.root = os.path.abspath(root)
        self.console = console or util.Console(quiet=True)
        self.policy = policy            # keep | overwrite  (for user-modified owned files)
        self.vcs = vcs                  # object with make_writable(path), added(path), deleting(path) or None
        self.backup_dir = backup_dir
        # the manifest was lost: ini keys / plugin entries that already equal exactly what we write are taken back
        # as ours (removed on uninstall) instead of being recorded as the user's previous value
        self.readopt = readopt
        # folders an earlier workspace setting may have put our files in (validated by the caller): old manifest
        # entries there are still removed/updated, but nothing new is ever written there
        self.old_roots = [os.path.abspath(r) for r in old_roots or [] if r]
        # paths never sent to the vcs hooks: what a local-mode setup wrote was never in version control, so the run
        # that switches to shared files removes it without p4 delete (cli.Session.apply)
        self.unversioned = set()
        # paths in the depot but not opened whose local copy may be writable (local -> shared, a file a teammate
        # submitted): checked out (p4 edit) before an update even though no read-only bit asks for it
        self.checkout = set()
        self._real_roots = {}
        # absolute paths outside root we may still edit (e.g. the repo's .git/info/exclude)
        self.allow_outside = set()
        for p in allow_outside or []:
            self.allow_outside.add(os.path.normcase(os.path.normpath(os.path.abspath(p))))
            self.allow_outside.add(os.path.normcase(util.resolve_path(p)))

    # ------------------------------------------------------------------ helpers

    def _abs(self, rel):
        if os.path.isabs(rel):          # only ever an allow_outside path (unsafe() refuses any other)
            return os.path.normpath(rel)
        return os.path.normpath(os.path.join(self.root, *rel.split("/")))

    def _allowed_outside(self, full):
        return bool(self.allow_outside) and (os.path.normcase(full) in self.allow_outside or
                                             os.path.normcase(util.resolve_path(full)) in self.allow_outside)

    def _real_root(self, root):
        if root not in self._real_roots:
            self._real_roots[root] = os.path.normcase(util.resolve_path(root)).rstrip(os.sep)
        return self._real_roots[root]

    def _containing_root(self, full, old=False):
        """The root (or, for old entries, old root) that `full` really lies in, or None."""
        real = os.path.normcase(util.resolve_path(full))
        for root in [self.root] + (self.old_roots if old else []):
            if real.startswith(self._real_root(root) + os.sep):
                return root
        return None

    def unsafe(self, rel, old=False):
        """Why AgentKit must not write or delete `rel` (absolute, drive, escapes the root via .. or a symlink, inside
        a .git folder), or None. Paths in allow_outside are always fine; `old` (a path from the old manifest) may
        also lie in one of old_roots."""
        if isinstance(rel, str) and rel and "\0" not in rel and os.path.isabs(rel) and \
                self._allowed_outside(os.path.normpath(rel)):
            return None
        why = util.unsafe_rel_path(rel)
        if why:
            return why
        full = self._abs(rel)
        if self._allowed_outside(full):
            return None
        if any(part.lower() == ".git" for part in rel.replace("\\", "/").split("/")):
            return "it is inside a .git folder"
        if self._containing_root(full, old) is None:
            return "it resolves outside %s" % self.root
        return None

    def _read_bytes(self, rel):
        try:
            with open(self._abs(rel), "rb") as f:
                return f.read()
        except (IOError, OSError):
            return None

    # ------------------------------------------------------------------ planning

    def plan(self, outputs, old_entries):
        plan = Plan()
        outs_by_path = OrderedDict()
        refused = OrderedDict()
        for out in outputs:
            why = self.unsafe(out.path)
            if why:
                refused.setdefault(out.path, why)
                continue
            outs_by_path.setdefault(out.path, []).append(out)
        olds_by_path = OrderedDict()
        for e in old_entries or []:
            why = self.unsafe(e.get("path"), old=True)
            if why:
                plan.notes.append("ignored AgentKit/manifest.json entry for %r (%s); AgentKit never writes or deletes "
                                  "there" % (e.get("path"), why))
                continue
            if e["path"] not in outs_by_path and self.unsafe(e["path"]):
                plan.old_root_paths.add(e["path"])      # only reachable through an old root: removals only
            olds_by_path.setdefault(e["path"], []).append(e)
        for path, why in refused.items():
            plan.actions.append(Action(path, "skip", "refused: %s; AgentKit only writes inside the workspace" % why))
        self._merge_links(plan, outs_by_path, olds_by_path)
        for path in sorted(set(outs_by_path) | set(olds_by_path)):
            outs = outs_by_path.get(path, [])
            olds = olds_by_path.get(path, [])
            kinds = set(o.kind for o in outs) | set(e["kind"] for e in olds)
            if "file" in kinds:
                self._plan_file(plan, path, outs, olds)
            elif kinds & {"json", "jsonlist"}:
                self._plan_json(plan, path, outs, olds)
            elif "block" in kinds:
                self._plan_blocks(plan, path, outs, olds)
            elif "ini" in kinds:
                self._plan_ini(plan, path, outs, olds)
            elif "uplugin" in kinds:
                self._plan_uproject(plan, path, outs, olds)
        return plan

    def _merge_links(self, plan, outs_by_path, olds_by_path):
        """Paths that are one physical file (CLAUDE.md a symlink or hard link to AGENTS.md, a linked folder) are
        planned once, under one path: planned separately, each would replace the other's block and the file would
        flip on every run. The other paths' outputs become skips; their old entries move to the kept path, minus
        those it already has an old entry for (same kind and key), so the shared block is never removed or
        rewritten twice."""
        order = []
        for path in list(outs_by_path) + list(olds_by_path):
            if path not in order and not os.path.isabs(path) and path not in plan.old_root_paths:
                order.append(path)
        groups = OrderedDict()
        for path in order:
            groups.setdefault(util.file_identity(self._abs(path)), []).append(path)
        real_root = self._real_root(self.root)

        def is_target(p):           # the path itself is the file, not a link to it (hard links: both are)
            return os.path.normcase(util.resolve_path(self._abs(p))) == \
                os.path.normcase(os.path.join(real_root, *p.split("/")))

        for paths in groups.values():
            if len(paths) < 2:
                continue
            targets = set(p for p in paths if is_target(p))
            # AGENTS.md first: the shared guide must win over a stub that only imports it (whichever way it is
            # linked), then the link target, then plan order; a path we no longer write never displaces one we do
            kept = min(paths, key=lambda p: (p not in outs_by_path, _posix_basename(p) != "AGENTS.md",
                                             p not in targets, order.index(p)))
            # an entry the kept path lacks moves over (with its previous value / added items), even when the kept
            # path still writes that key: it is what an earlier run recorded for this very file
            have = set(entry_key(e) for e in olds_by_path.get(kept, []))
            for alias in paths:
                if alias == kept:
                    continue
                for e in olds_by_path.pop(alias, []):
                    moved = OrderedDict(e)
                    moved["path"] = kept
                    if entry_key(moved) in have:
                        continue
                    if moved.get("created_file"):
                        moved["created_file"] = False   # the kept file may hold the user's text: never delete it
                    have.add(entry_key(moved))
                    olds_by_path.setdefault(kept, []).append(moved)
                if outs_by_path.pop(alias, None):
                    plan.actions.append(Action(alias, "skip", self._link_note(alias, kept, targets)))

    @staticmethod
    def _link_note(alias, kept, targets):
        if alias in targets and kept in targets:
            how = "%s is the same file as %s (a hard link)" % (alias, kept)
        elif alias in targets:
            how = "%s is a link to %s" % (kept, alias)
        else:
            how = "%s is a link to %s" % (alias, kept)
        note = "%s; AgentKit writes %s only" % (how, kept)
        if _posix_basename(kept) == "AGENTS.md":
            note += (", so the agent that reads %s gets the full shared guide (AgentKit's notes for that agent are "
                     "not added)" % _posix_basename(alias))
        return note

    def _maybe_delete_stale_new(self, plan, path):
        new_path = path + NEW_SUFFIX
        if not self.unsafe(new_path) and os.path.isfile(self._abs(new_path)):
            plan.actions.append(Action(new_path, "delete", "stale .agentkit-new copy"))
        elif path in plan.old_root_paths and not self.unsafe(new_path, old=True) and os.path.isfile(self._abs(new_path)):
            plan.old_root_paths.add(new_path)
            plan.actions.append(Action(new_path, "delete", "stale .agentkit-new copy"))

    def _plan_file(self, plan, path, outs, olds):
        old = next((e for e in olds if e["kind"] == "file"), None)
        fo = next((o for o in outs if isinstance(o, FileOut)), None)
        current = self._read_bytes(path)
        cur_text = util.decode(current)[0] if current is not None else None
        if fo is None:
            # previously generated, no longer wanted
            self._maybe_delete_stale_new(plan, path)
            if current is None:
                return
            if _owned(old, util.sha(cur_text)):
                plan.actions.append(Action(path, "delete", "no longer generated"))
            else:
                plan.actions.append(Action(path, "skip", "no longer generated, but you modified it; left in place"))
            return
        newline = fo.newline
        data = util.encode(util.norm_text(fo.content).replace("\n", newline), "utf-8")
        want_sha = util.sha(fo.content)
        if fo.seed:
            if current is None:
                plan.actions.append(Action(path, "create", "starter file (yours to edit)", data))
            return
        entry = OrderedDict([("kind", "file"), ("path", path), ("sha", want_sha), ("owner", fo.owner)])
        if current is None:
            plan.actions.append(Action(path, "create", fo.owner, data))
            self._maybe_delete_stale_new(plan, path)
        elif util.sha(cur_text) == want_sha:
            plan.actions.append(Action(path, "unchanged", fo.owner))
            self._maybe_delete_stale_new(plan, path)
        elif _owned(old, util.sha(cur_text)):
            plan.actions.append(Action(path, "update", fo.owner, data))
            self._maybe_delete_stale_new(plan, path)
        elif self.policy == "overwrite":
            plan.actions.append(Action(path, "update", "overwriting your modified copy (backed up)", data, backup=True))
            self._maybe_delete_stale_new(plan, path)
        else:
            old_sha = old.get("sha") if old else ""
            offered_sha = old.get("offered_sha") if old else ""
            if old and want_sha in (old_sha, offered_sha):
                plan.actions.append(Action(path, "skip", "you modified it; kept yours (generated file unchanged)"))
                entry["sha"] = old_sha or ""
                if old_sha and want_sha == old_sha:
                    self._maybe_delete_stale_new(plan, path)
                elif offered_sha:
                    entry["offered_sha"] = offered_sha
                if old.get("conflict"):
                    entry["conflict"] = True
            else:
                why = "you modified it" if old else "a file with this name already exists"
                plan.actions.append(Action(path, "conflict", "%s; kept yours, wrote %s" % (why, path + NEW_SUFFIX)))
                plan.actions.append(Action(path + NEW_SUFFIX, "create", "new generated version for review", data))
                entry["sha"] = old_sha or ""
                entry["offered_sha"] = want_sha
                entry["conflict"] = True
        plan.entries.append(entry)

    def _plan_blocks(self, plan, path, outs, olds):
        current = self._read_bytes(path)
        text, enc = util.decode(current) if current is not None else ("", "utf-8")
        newline = util.detect_newline(text) if current is not None else "\n"
        created = current is None or any(e.get("created_file") for e in olds)
        new_text = util.norm_text(text)
        wanted = OrderedDict((o.block_id, o) for o in outs if isinstance(o, BlockOut))
        old_blocks = OrderedDict((e["id"], e) for e in olds if e["kind"] == "block")
        styles = OrderedDict((bid, e.get("style", "md")) for bid, e in old_blocks.items())
        styles.update((bid, o.style) for bid, o in wanted.items())
        # damaged markers: do not touch the file at all (a stray begin marker would swallow the user's lines)
        damaged = [(bid, style, formats.block_damage(new_text, style, bid)) for bid, style in styles.items()]
        damaged = [d for d in damaged if d[2]]
        if damaged:
            hint = []
            for bid, style, why in damaged:
                begin, end = formats.marker_lines(style, bid)
                hint.append("block '%s': %s. Each block needs exactly one line starting with" % (bid, why))
                hint.append("  %s" % begin.split(" (")[0])
                hint.append("followed later by exactly this line:")
                hint.append("  %s" % end)
            hint.append("Fix the marker lines (or delete the whole block, markers included; AgentKit/.backup/ and")
            hint.append("version control have earlier copies), then run setup again.")
            plan.actions.append(Action(path, "skip", "AgentKit block markers are damaged; file left unchanged",
                                       hint="\n".join(hint)))
            plan.entries.extend(olds)
            return
        if self.readopt and not olds and not created:
            created = self._readopt_created_blocks(new_text, wanted)
        # the notes comment we add around the block of a file we create is ours too (create_prefix/suffix)
        affixes = set(e.get("create_affix") for e in olds if e.get("create_affix"))
        for e in old_blocks.values():
            if e["id"] not in wanted:
                new_text = formats.remove_block(new_text, e.get("style", "md"), e["id"])
        first_insert = current is None or not new_text.strip()
        all_ids = list(styles)
        guarded = False
        for bid, o in wanted.items():
            guard = o.guard
            if isinstance(guard, dict) and formats.guard_found(new_text, guard, o.style, all_ids):
                # a second top-level YAML key would silently replace the user's (loaders keep the last one): ours is
                # never added, and one an earlier run added is removed, so theirs is the one that loads
                new_text = formats.remove_block(new_text, o.style, bid)
                action = self._yaml_guard_action(path, new_text, guard, o, all_ids)
                if action:
                    guarded = True
                    plan.actions.append(action)
                continue
            if isinstance(guard, str) and guard and formats.has_marker_outside(new_text, guard, o.style, all_ids):
                guarded = True
                plan.actions.append(Action(
                    path, "skip", "%s is already defined outside AgentKit's block; kept yours, did not add ours" % guard,
                    hint="A second copy would make the file invalid. To let AgentKit manage it, delete your %s\n"
                         "section and run setup again. AgentKit's version:\n%s" % (guard, o.content.rstrip("\n"))))
                if bid in old_blocks:
                    plan.entries.append(old_blocks[bid])
                continue
            existed = formats.find_block(new_text, o.style, bid) is not None
            new_text = formats.set_block(new_text, o.style, bid, o.content, o.position)
            if first_insert and not existed:
                new_text = o.create_prefix + new_text + o.create_suffix
                first_insert = False
            entry = OrderedDict([("kind", "block"), ("path", path), ("id", bid), ("style", o.style),
                                 ("owner", o.owner), ("created_file", created)])
            affix = (o.create_prefix + o.create_suffix).strip()
            if created and affix:
                entry["create_affix"] = affix
                affixes.add(affix)
            plan.entries.append(entry)
        if guarded and current is not None and util.norm_text(text) == new_text:
            return                  # the skip action already describes this file
        if created and new_text.strip() in affixes:
            new_text = ""           # only our own notes comment is left in a file we created
        self._finish_text(plan, path, current, text, new_text, enc, newline, created, ", ".join(wanted) or "remove blocks")

    @staticmethod
    def _yaml_guard_action(path, text, guard, out, block_ids):
        """The skip action for a block whose top-level YAML key the user already defines, with the exact list to put
        in their own key; None when their key already lists every value of ours (nothing to add or say)."""
        key = guard["yaml_key"]
        theirs = formats.yaml_top_key(formats.strip_blocks(text, out.style, block_ids), key)[1]
        ours = formats.yaml_top_key(out.content, key)[1] or []
        have = set(formats.yaml_unquote(v) for v in theirs or [])
        missing = [v for v in ours if formats.yaml_unquote(v) not in have]
        if theirs is not None and not missing:
            return None
        if theirs is not None:
            how = "Add %s to your own `%s:` list instead, for example:\n%s:\n%s" % (
                ", ".join(missing), key, key, "\n".join("  - " + v for v in theirs + missing))
        else:
            how = "Add these items to your own `%s:` value instead:\n%s" % (key, "\n".join("  - " + v for v in missing))
        return Action(path, "skip", "your own top-level `%s:` key is kept; AgentKit did not add a second one" % key,
                      hint="A second `%s:` key would silently replace yours (YAML loaders keep only the last one).\n%s"
                           % (key, how))

    @staticmethod
    def _readopt_created_blocks(text, wanted):
        """Manifest lost: True if the file holds nothing but our blocks (and the notes comment we add when we create
        it), so we must have created it and may delete it once our blocks are gone."""
        if not text.strip() or not any(formats.find_block(text, o.style, bid) is not None for bid, o in wanted.items()):
            return False
        rest = text
        for bid, o in wanted.items():
            rest = formats.remove_block(rest, o.style, bid)
        affixes = set((o.create_prefix + o.create_suffix).strip() for o in wanted.values())
        return rest.strip() in affixes | {""}

    def _has_other_names(self, rel):
        """True if deleting `rel` would leave its text under another name: the file has hard links (CLAUDE.md made
        the same file as AGENTS.md after setup created both), or `rel` is itself a symlink. Such a file is emptied
        instead. (A symlink pointing at `rel` is only left dangling, which holds no text.)"""
        full = self._abs(rel)
        try:
            return os.path.islink(full) or os.stat(full).st_nlink > 1
        except (OSError, ValueError):
            return False

    def _finish_text(self, plan, path, current, old_text, new_text, enc, newline, created, detail):
        if not new_text.strip():
            if current is not None and created and not self._has_other_names(path):
                plan.actions.append(Action(path, "delete", "nothing left in generated file"))
            elif current is not None and util.norm_text(old_text) != new_text:
                plan.actions.append(Action(path, "update", detail, util.encode(new_text, enc, path), backup=True))
            return
        data = util.encode(new_text.replace("\n", newline), enc, path)
        if current is None:
            plan.actions.append(Action(path, "create", detail, data))
        elif util.norm_text(old_text) == new_text:
            plan.actions.append(Action(path, "unchanged", detail))
        else:
            plan.actions.append(Action(path, "update", detail, data, backup=not created))

    @staticmethod
    def _remove_list_items(doc, e):
        """Takes AgentKit's items out of the list of manifest entry `e`. Returns how many entries were removed that
        the owner had edited or added and that run AgentKit's hook (7.1): the list is no longer written (an
        uninstall, --no-hooks, an agent taken out), so such an entry would go on running the hook, or, after an
        uninstall, a program that is gone, which Claude Code and Gemini CLI read as "block the call"."""
        lst = doc.get(e["key"])
        if not isinstance(lst, list):
            return 0
        for item in e.get("added", []):
            if item in lst:
                lst.remove(item)
        launchers = _hook_launchers(e.get("added"))
        edited = [item for item in lst if launchers and any(run[0] in launchers for run in hook_runs(item))]
        for item in edited:
            lst.remove(item)
        if "original" in e and lst == [e["original"]]:
            doc.set(e["key"], e["original"])        # it was a plain string before we made it a list
        elif not lst and not e.get("existed"):
            doc.delete(e["key"], keep=e.get("parents", 0))
        return len(edited)

    @staticmethod
    def _prune_made_parents(doc, olds, outs):
        """In a file the owner already had: remove the containers AgentKit itself made once its last key under
        them is gone (`"ue-agentkit": {}` in a team's .agents/hooks.json, `"hooks": {}` in a settings file). Several
        of our keys share one parent, and only the first of them recorded that it made the parent ("parents": how
        many leading parents were there before), so the per-key removal leaves the parent behind. A container that
        was in the file before us, that still holds anything, or that this run writes into again, stays."""
        made = set()
        for e in olds:
            key = list(e.get("key") or [])
            for depth in range(len(key) - 1):
                if int(e.get("parents", 0) or 0) <= depth:
                    made.add(tuple(key[:depth + 1]))
        wanted = [list(o.json_key) for o in outs if isinstance(o, (JsonOut, JsonListOut))]
        for parent in sorted(made, key=len, reverse=True):
            node = doc.get(list(parent))
            if isinstance(node, dict) and not node and \
                    not any(key[:len(parent)] == list(parent) for key in wanted):
                doc.delete(list(parent), keep=len(parent) - 1)

    @staticmethod
    def _claude_settings(path):
        """True for Claude Code's two settings files in a project (also the copy in a project subfolder)."""
        return ("/" + path).endswith(("/.claude/settings.json", "/.claude/settings.local.json"))

    def _plan_json(self, plan, path, outs, olds):
        current = self._read_bytes(path)
        text, enc = util.decode(current) if current is not None else ("", "utf-8")
        created = current is None or any(e.get("created_file") for e in olds)
        try:
            doc = formats.JsonDoc(text)
            before = formats.JsonDoc(text).dumps()
        except ValueError as exc:
            # Claude Code skips a settings file it cannot parse (generate.claude_reads): entries added by hand to it
            # would not count
            plan.actions.append(Action(path, "skip", "cannot parse existing JSON (%s); %s" % (
                exc, "repair the file and run setup again" if self._claude_settings(path) else
                "add our entries by hand"), hint=self._json_snippet(outs)))
            plan.entries.extend(olds)
            return
        # manifest lost: keys and list items that are exactly ours are taken back (with the parents we created)
        readopt = self.readopt and not olds
        if readopt and not created:
            created = self._readopt_created_json(text, outs)
        old_by_key = dict((entry_key(e), e) for e in olds)
        wanted_keys = set(o.key() for o in outs)
        notes = []
        edited_gone = 0             # 7.1: the owner's edited hook entries this plan takes out (backed up first)
        # removals
        for e in olds:
            if entry_key(e) in wanted_keys:
                continue
            if e["kind"] == "json":
                cur = doc.get(e["key"])
                if cur is not None and _owned(e, util.sha(cur)):
                    doc.delete(e["key"], keep=e.get("parents", 0))
                elif cur is not None:
                    notes.append("left %s in %s (you changed it)" % ("/".join(e["key"]), path))
            elif e["kind"] == "jsonlist":
                gone = self._remove_list_items(doc, e)
                if gone:
                    edited_gone += gone
                    notes.append("removed %d entr%s under %s in %s that you had edited or added and that ran "
                                 "AgentKit's hook: AgentKit's hooks are no longer written there, and such a line "
                                 "would go on calling AgentKit's program (after an uninstall it is gone, and a hook "
                                 "line that fails can block every tool call). A copy of the file as it was is in "
                                 "AgentKit/.backup/." % (gone, "y" if gone == 1 else "ies", "/".join(e["key"]), path))
        if created:
            # a file we created holds only our keys and the containers they needed: once a key is gone, its empty
            # container goes too (several of our keys may share one parent, so counting parents per key is not enough)
            _prune_empty_dicts(doc.data)
        else:
            self._prune_made_parents(doc, olds, outs)
        # desired
        for o in outs:
            if not isinstance(o, (JsonOut, JsonListOut)):
                continue
            label = "/".join(o.json_key)
            old = old_by_key.get(o.key())
            blocked = doc.blocked_parent(o.json_key)
            if blocked:
                notes.append("%s in %s is not an object; left it alone - add %s by hand" % ("/".join(blocked), path, label))
                continue
            cur = doc.get(o.json_key)
            if isinstance(o, JsonOut):
                want = util.sha(o.value)
                if not old and not readopt and cur is not None and util.sha(cur) == want:
                    # it was there before us and happens to equal ours (e.g. the unreal-mcp entry Epic's
                    # GenerateClientConfig writes): still the user's, never tracked, so uninstall keeps it
                    continue
                if old:
                    parents = old.get("parents", 0)
                elif readopt and cur is not None and util.sha(cur) == want:
                    parents = 0         # remove parents left empty too: we most likely created them
                else:
                    parents = doc.existing_parents(o.json_key)
                entry = OrderedDict([("kind", "json"), ("path", path), ("key", o.json_key), ("sha", want),
                                     ("parents", parents), ("owner", o.owner), ("created_file", created)])
                if cur is None or util.sha(cur) == want or _owned(old, util.sha(cur)):
                    doc.set(o.json_key, o.value)
                elif not old:
                    # it was there before us: it is the user's, never tracked, changed or removed
                    notes.append("%s already exists in %s with different settings; left yours alone (delete it and "
                                 "re-run setup to use AgentKit's)" % (label, path))
                    continue
                elif self.policy == "overwrite":
                    doc.set(o.json_key, o.value)
                else:
                    notes.append("kept your edited %s in %s" % (label, path))
                    entry["sha"] = old.get("sha")
                plan.entries.append(entry)
            elif isinstance(o, JsonListOut):
                entry = OrderedDict([("kind", "jsonlist"), ("path", path), ("key", o.json_key)])
                if cur is None:
                    lst = []
                    entry["parents"] = old.get("parents", 0) if old else doc.existing_parents(o.json_key)
                    entry["existed"] = bool(old and old.get("existed"))
                elif isinstance(cur, list) and readopt:
                    lst = cur
                    existed = any(item not in o.items for item in cur)
                    entry["parents"] = len(o.json_key) - 1 if existed else 0
                    entry["existed"] = existed
                elif isinstance(cur, list):
                    lst = cur
                    entry["parents"] = old.get("parents", 0) if old else len(o.json_key) - 1
                    entry["existed"] = bool(old.get("existed")) if old else True
                elif isinstance(cur, str):
                    if all(item == cur for item in o.items):
                        continue            # the user's string already says what we want; nothing to add or track
                    lst = [cur]             # e.g. Gemini "fileName": "AGENTS.md" -> ["AGENTS.md", ...]
                    entry["parents"] = len(o.json_key) - 1
                    entry["existed"] = True
                    entry["original"] = cur
                else:
                    notes.append("%s in %s is a %s, not a list; left it alone - add %s by hand"
                                 % (label, path, type(cur).__name__, json.dumps(o.items)))
                    continue
                if old and "original" in old and "original" not in entry:
                    entry["original"] = old["original"]
                added = list(old.get("added", [])) if old else []
                if readopt and isinstance(cur, list):
                    added = [item for item in o.items if item in cur]      # ours, as far as anyone can tell
                # 7.1: an entry of AgentKit's that the owner edited is still AgentKit's (it runs AgentKit's hook):
                # it is kept, or replaced with --overwrite, and never gets a second copy beside it
                kept_edits = self._match_edited_hooks(lst, o.items, added, path, label, notes)
                kept_by_want = dict((id(w), t) for w, t in kept_edits)
                kept_theirs = [t for _w, t in kept_edits]
                for item in list(added):
                    if item not in o.items:
                        if item in lst:
                            lst.remove(item)
                        added.remove(item)
                user_items = [x for x in lst if x not in o.items and not any(x is t for t in kept_theirs)]
                kit_items = [kept_by_want[id(item)] if id(item) in kept_by_want else item for item in o.items]
                lst[:] = user_items + kit_items
                added = list(o.items)
                if lst is not cur and (lst or cur is not None):
                    doc.set(o.json_key, lst)
                entry["added"] = added
                entry["owner"] = o.owner
                entry["created_file"] = created
                plan.entries.append(entry)
        if created:
            order_by_parent = OrderedDict()
            for o in outs:
                for depth in range(len(o.json_key)):
                    parent = tuple(o.json_key[:depth])
                    child = o.json_key[depth]
                    bucket = order_by_parent.setdefault(parent, [])
                    if child not in bucket:
                        bucket.append(child)
            for parent, want_keys in order_by_parent.items():
                node = doc.data if not parent else doc.get(list(parent))
                if isinstance(node, dict):
                    reordered = OrderedDict()
                    for k in want_keys:
                        if k in node:
                            reordered[k] = node[k]
                    for k, v in node.items():
                        if k not in reordered:
                            reordered[k] = v
                    if list(reordered.keys()) != list(node.keys()):
                        node.clear()
                        node.update(reordered)
        changed = doc.dumps() != before
        if doc.had_comments and changed:
            # Claude Code skips a settings file with a comment completely (generate.claude_reads): entries added by
            # hand next to the comment would not count, so the advice for its two files is another one
            plan.actions.append(Action(path, "skip", "file has comments (JSONC); not rewriting it - %s" % (
                "Claude Code does not read a settings file with comments: take them out and run setup again"
                if self._claude_settings(path) else "add our entries by hand"), hint=self._json_snippet(outs)))
            plan.entries = [e for e in plan.entries if e.get("path") != path] + olds
            return
        newline = util.detect_newline(text) if text else "\n"
        data = util.encode(doc.dumps().replace("\n", newline), enc, path)
        if current is None:
            if not doc.is_empty():
                plan.actions.append(Action(path, "create", "json keys", data))
        elif not changed:
            plan.actions.append(Action(path, "unchanged", "json keys"))
        elif doc.is_empty() and created:
            plan.actions.append(Action(path, "delete", "nothing left in generated file", backup=bool(edited_gone)))
        else:
            # a file we did not create keeps whatever structure is left ({} at worst): never emptied or made invalid
            plan.actions.append(Action(path, "update", "json keys", data, backup=not created or bool(edited_gone)))
        for n in notes:
            plan.notes.append(n)

    def _match_edited_hooks(self, lst, items, added, path, label, notes):
        """7.1 / 10.55 (M29): finds, for each of AgentKit's hook entries in `items` that is not in `lst` as written,
        the entry in `lst` that is the owner's edited copy of it (matched by exact (calls, matcher) first, then by
        remaining unmatched calls). Without --overwrite, edits to timeout/matcher keep their place; an entry whose
        command wrapper differs from what this setup writes is upgraded in place. Returns [(AgentKit's entry, theirs)]
        for the entries kept."""
        wanted = [(item, hook_calls(item)) for item in items]
        if not any(calls for _item, calls in wanted):
            return []
        launchers = _hook_launchers(items) | _hook_launchers(added)

        def _lscope(launcher):
            parts = [part for part in str(launcher).replace("\\", "/").split("/") if part]
            before = parts[:parts.index("AgentKit")] if "AgentKit" in parts else []
            while before and (before[0][0] in "$.(%" or "}" in before[0] or ":" in before[0]):
                before.pop(0)
            return tuple(before)

        lscopes = set(_lscope(l) for l in launchers)

        def scope(entry):
            return entry.get("matcher") if isinstance(entry, dict) else None

        strays = [x for x in lst if isinstance(x, dict) and x not in items and x not in added and
                  any(run[0] in launchers or _lscope(run[0]) in lscopes for run in hook_runs(x))]
        kept = []
        matched_items = set()

        def _apply(item, theirs):
            # an edited copy whose command wrapper is from an earlier setup is replaced so wrapper fixes land
            replace = (self.policy == "overwrite" or hook_runs(theirs) != hook_runs(item) or
                       hook_command_texts(theirs) != hook_command_texts(item))
            strays.remove(theirs)
            if item in lst:
                # the second copy a setup before 7.1 added beside the edited one: one of the two goes
                lst.remove(theirs if replace else item)
            elif replace:
                lst[lst.index(theirs)] = item
            if replace:
                if self.policy != "overwrite":
                    notes.append("replaced your edited AgentKit hook entry under %s in %s with AgentKit's own: its "
                                 "command was the line an earlier setup wrote, which this setup no longer uses "
                                 "(you had changed: %s)" % (label, path, _hook_difference(item, theirs)))
                return
            kept.append((item, theirs))
            notes.append("kept your edited AgentKit hook entry under %s in %s (you changed: %s); setup did not add "
                         "AgentKit's own entry beside it, so each call is checked once. To get AgentKit's entry "
                         "back, run setup with --overwrite (or delete yours and run setup again)"
                         % (label, path, _hook_difference(item, theirs)))

        # Pass 1: exact (hook_calls, matcher) matches first so distinct matchers never steal each other's stray
        for idx, (item, calls) in enumerate(wanted):
            if not calls:
                continue
            theirs = next((x for x in strays if hook_calls(x) == calls and scope(x) == scope(item)), None)
            if theirs is not None:
                matched_items.add(idx)
                _apply(item, theirs)
        # Pass 2: fallback for entries whose matcher the owner edited (only when item itself is not already in lst)
        for idx, (item, calls) in enumerate(wanted):
            if idx in matched_items or not calls or item in lst:
                continue
            theirs = next((x for x in strays if hook_calls(x) == calls), None)
            if theirs is not None:
                _apply(item, theirs)
        return kept

    @staticmethod
    def _readopt_created_json(text, outs):
        """Manifest lost: True if the JSON file holds nothing but values that are exactly ours."""
        try:
            doc = formats.JsonDoc(text)
        except ValueError:
            return False
        found = False
        for o in outs:
            cur = doc.get(o.json_key)
            if isinstance(o, JsonOut) and cur is not None and util.sha(cur) == util.sha(o.value):
                doc.delete(o.json_key)
                found = True
            elif isinstance(o, JsonListOut) and isinstance(cur, list) and any(item in o.items for item in cur):
                if any(item not in o.items for item in cur):
                    return False
                doc.delete(o.json_key)
                found = True
        return found and doc.is_empty()

    @staticmethod
    def _json_snippet(outs):
        parts = []
        for o in outs:
            if isinstance(o, JsonOut):
                parts.append("%s -> %s" % ("/".join(o.json_key), json.dumps(o.value)))
            elif isinstance(o, JsonListOut):
                parts.append("%s += %s" % ("/".join(o.json_key), json.dumps(o.items)))
        return "\n".join(parts)

    def _plan_ini(self, plan, path, outs, olds):
        current = self._read_bytes(path)
        # a machine-local file's (Saved/) created_file may have been recorded on another machine (the manifest is
        # committed), so it is not used there: such a file is deleted only when taking AgentKit's keys back leaves
        # nothing in it, and backed up first (below)
        local = not versioned_path(path)
        created = current is None or (not local and any(e.get("created_file") for e in olds))
        doc = formats.IniDoc(current)
        before = doc.dumps_bytes()
        if self.readopt and not olds and not created:
            # manifest lost: a file holding nothing but our exact keys was created by us
            probe = formats.IniDoc(current)
            hits = [o for o in outs if probe.get(o.section, o.ini_key) == o.value]
            for o in hits:
                probe.delete(o.section, o.ini_key)
            created = bool(hits) and not any(l.strip() for l in probe.lines)
        old_by_key = dict((entry_key(e), e) for e in olds)
        wanted = set(o.key() for o in outs)
        for e in olds:
            if entry_key(e) not in wanted:
                done = take_back_ini(doc, e, path)
                if done == "kept":
                    plan.notes.append("left %s=%s in %s (you changed it)" % (e["key"], doc.get(e["section"], e["key"]),
                                                                              path))
                elif done:
                    # in the manifest saved before applying only (state.union_entries copies the old entry; the one
                    # saved after this run no longer has it): after an interrupted run the value put back is still
                    # AgentKit's doing, not your edit (ini_kept)
                    e["pending"] = True
        for o in outs:
            old = old_by_key.get(o.key())
            cur = doc.get(o.section, o.ini_key)
            value = o.value
            if old:
                previous = old.get("previous")
            else:
                previous = cur
                if self.readopt and previous == o.value:
                    previous = None     # the manifest was lost and it is exactly ours: remove it on uninstall
            if old and cur != o.value and ini_kept(old, cur) and self.policy != "overwrite":
                plan.notes.append("kept your edited %s=%s in %s (AgentKit's value: %s)" % (o.ini_key, cur, path, o.value))
                value = old["value"]                        # still what AgentKit last wrote
            elif cur != o.value:
                doc.set(o.section, o.ini_key, o.value)      # an equal value keeps the user's spelling (spaces, ...)
            # "sha" of the value: when this run changes an existing value, the manifest saved before applying keeps
            # the old entry and records this hash as its "pending_sha" (state.union_entries), see ini_kept
            entry = OrderedDict([("kind", "ini"), ("path", path), ("section", o.section), ("key", o.ini_key),
                                 ("value", value), ("sha", util.sha(value)), ("previous", previous),
                                 ("owner", o.owner), ("created_file", created)])
            if not old and cur != o.value:
                entry["pending"] = True     # in the manifest saved before applying only (apply() drops it)
            plan.entries.append(entry)
        after = doc.dumps_bytes()
        emptied = current is not None and not any(l.strip() for l in doc.lines)
        if emptied and created:
            plan.actions.append(Action(path, "delete", "nothing left in generated file"))
        elif emptied and local and after != before:
            plan.actions.append(Action(path, "delete", "nothing left in file", backup=True))
        elif current is None and outs:
            plan.actions.append(Action(path, "create", "editor settings", after))
        elif after != before:
            plan.actions.append(Action(path, "update", "editor settings", after, backup=True))
        elif current is not None:
            plan.actions.append(Action(path, "unchanged", "editor settings"))

    def _plan_uproject(self, plan, path, outs, olds):
        current = self._read_bytes(path)
        if current is None:
            plan.notes.append("%s not found; cannot enable plugins" % path)
            return
        try:
            doc = formats.UprojectDoc(current)
        except ValueError as exc:
            plan.actions.append(Action(path, "skip", "cannot parse %s (%s); enable the plugins in the editor instead"
                                       % (path, exc)))
            plan.entries.extend(olds)
            return
        before = doc.dumps_bytes()
        old_by_key = dict((entry_key(e), e) for e in olds)
        wanted = set(o.key() for o in outs)
        restored = []
        for e in olds:
            if entry_key(e) not in wanted:
                was_on, before_entry = doc.plugin_state(e["name"]), doc.get_entry(e["name"])
                doc.restore(e["name"], e.get("previous"))
                if doc.get_entry(e["name"]) != before_entry:
                    restored.append(e["name"])
                    if was_on and not doc.plugin_state(e["name"]):
                        # this run turns it off: marked in the manifest saved before applying only (see _plan_ini),
                        # so after an interrupted run that is still AgentKit's doing, not yours (plugin_kept)
                        e["pending"] = True
        enabled = []
        for o in outs:
            old = old_by_key.get(o.key())
            state = doc.plugin_state(o.name)
            entry = OrderedDict([("kind", "uplugin"), ("path", path), ("name", o.name), ("previous", None),
                                 ("owner", o.owner)])
            if old:
                entry["previous"] = old.get("previous")
            else:
                previous = doc.get_entry(o.name)
                ours = OrderedDict([("Name", o.name), ("Enabled", True)])
                ours.update(o.extra or {})
                if self.readopt and previous is not None and _same_json(previous, ours):
                    previous = None     # the manifest was lost and it is exactly the entry we add: remove on uninstall
                entry["previous"] = previous
            if old and plugin_kept(old, doc) and self.policy != "overwrite":
                plan.notes.append("kept %s turned off in %s: it is off there although AgentKit enabled it, so it stays "
                                  "as you set it. If you did not turn it off, turn it back on in Edit > Plugins (or "
                                  "re-run setup with --overwrite, which also overwrites generated files you edited, "
                                  "keeping backups)" % (o.name, path))
            else:
                if not state:
                    enabled.append(o.name)
                    if not old:
                        entry["pending"] = True     # in the manifest saved before applying only (apply() drops it)
                doc.enable(o.name, o.extra)
            plan.entries.append(entry)
        after = doc.dumps_bytes()
        if json.loads(util.decode(after)[0]) != json.loads(util.decode(before)[0]):
            what = ["enable plugins: " + ", ".join(enabled)] if enabled else []
            what += ["restore plugin entries: " + ", ".join(restored)] if restored else []
            plan.actions.append(Action(path, "update", "; ".join(what) or "plugins", after, backup=True))
        else:
            plan.actions.append(Action(path, "unchanged", "plugins"))

    # ------------------------------------------------------------------ applying

    @staticmethod
    def _apply_order(actions):
        """7.1: the order the actions are applied in. AgentKit's program and launchers (AgentKit/tools/) are written
        before anything else and deleted after everything else, so a run that stops half-way (Ctrl+C, an error, a
        full disk) never leaves a hook line in an agent's settings that points at a program that is not there:
        Claude Code and Gemini CLI read a hook line that fails that way as "block the call"."""
        def phase(action):
            tools = "/AgentKit/tools/" in "/" + action.path.replace("\\", "/")
            if tools and action.op in ("create", "update"):
                return 0
            if tools and action.op == "delete":
                return 2
            return 1
        return sorted(actions, key=phase)       # sorted() keeps the plan's order inside each phase

    def apply(self, plan):
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for action in self._apply_order(plan.actions):
            if action.op not in ("create", "update", "delete"):
                continue
            old = action.path in plan.old_root_paths
            why = self.unsafe(action.path, old=old)
            if why:
                self.console.warn("refused to %s %s: %s" % (action.op, action.path, why))
                continue
            full = self._abs(action.path)
            if action.backup and self.backup_dir and os.path.isfile(full):
                rel = util.relposix(full, self.root) if not os.path.isabs(action.path) else os.path.basename(full)
                dest = os.path.join(self.backup_dir, stamp, *rel.replace("..", "_up_").split("/"))
                util.ensure_dir(os.path.dirname(dest))
                shutil.copyfile(full, dest)     # not copy2: a read-only (synced) original would give a read-only backup
            vcs = self.vcs if versioned_path(action.path) and action.path not in self.unversioned else None
            if action.op == "delete":
                stop = self._containing_root(full, old) or self.root
                util.vcs_remove(full, vcs)
                self._prune_dirs(os.path.dirname(full), stop)
                continue
            if vcs is not None and action.path in self.checkout and os.path.isfile(full):
                vcs.make_writable(full)
            util.vcs_write_bytes(full, action.data, vcs)
        # the POSIX launchers must be executable: hosts run hooks through them, and git or a zip may have dropped the
        # bit, so it is set on every run (and the Perforce file type made text+x for a newly added launcher)
        if not util.IS_WINDOWS:
            added = set(a.path for a in plan.actions if a.op == "create")
            for e in plan.entries:
                if e.get("kind") != "file" or _posix_basename(e["path"]) not in LAUNCHER_NAMES:
                    continue
                full = self._abs(e["path"])
                try:
                    if os.path.isfile(full) and not os.access(full, os.X_OK):
                        os.chmod(full, os.stat(full).st_mode | 0o111)
                except OSError:
                    pass
                if self.vcs is not None and e["path"] in added and versioned_path(e["path"]):
                    self.vcs.set_executable(full)
        # everything is written: the manifest saved after this run no longer needs the marks the one saved before it
        # carried for values this run was about to write (see ini_kept); a file left untouched (skip) keeps them
        skipped = set(a.path for a in plan.actions if a.op == "skip")
        for e in plan.entries:
            if e.get("path") not in skipped:
                e.pop("pending", None)

    def _prune_dirs(self, d, root):
        root = os.path.normcase(root)
        while os.path.normcase(d).startswith(root.rstrip(os.sep) + os.sep):
            try:
                if os.listdir(d):
                    return
                os.rmdir(d)
            except OSError:
                return
            d = os.path.dirname(d)
