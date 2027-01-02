"""Persistent state in <Project>/AgentKit: project.json (answers), manifest.json (ownership), .local/ (machine)."""

import json
import os
import socket
from collections import OrderedDict

from agentkit import SCHEMA_VERSION, VERSION, util



def _cmd_safe_path(path):
    """6.9: uak.cmd reads python.txt in cmd's code page, where letters outside ASCII (a user folder such as
    C:\\Users\\Jos\u00e9) come out wrong: on Windows such a path is written in its short 8.3 form (ASCII), when the
    disk keeps one."""
    if os.name != "nt" or not path:
        return path
    try:
        path.encode("ascii")
        return path
    except UnicodeError:
        pass
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(path, buf, 1024)
        if 0 < n < 1024:
            buf.value.encode("ascii")
            return buf.value
    except Exception:  # noqa: BLE001 - any failure keeps the full path (uak.cmd then finds Python another way)
        pass
    return path

class StateError(Exception):
    pass


def _hostname():
    try:
        return socket.gethostname() or ""
    except (OSError, UnicodeError):
        return ""


def version_tuple(text):
    """Order kit versions as decimal numbers (7.9 < 7.91 < 7.911 < 7.92 < 7.99 < 7.991 < 8.0), matching
    projects.version_tuple and updates.version_key."""
    parts = str(text or "0").split(".")
    digits = lambda s: "".join(ch for ch in s if ch.isdigit())
    major = int(digits(parts[0]) or 0) if parts else 0
    minor = (digits(parts[1]) if len(parts) > 1 else "").rstrip("0")
    patch = int(digits(parts[2]) or 0) if len(parts) > 2 else 0
    return (major, minor, patch)


# --------------------------------------------------------------------------- migrations



# index i migrates schema i -> i+1
MIGRATIONS = []


def migrate(data):
    raw = data.get("schema_version", 1)
    try:
        v = None if isinstance(raw, bool) else int(raw)
    except (TypeError, ValueError):
        v = None
    if v is None or v < 1:
        raise StateError("AgentKit/project.json is damaged (\"schema_version\" is %r, not a positive whole number).\n%s"
                         % (raw, RECOVER))
    if v > SCHEMA_VERSION:
        raise StateError("AgentKit/project.json was written by a newer AgentKit (schema %d). Use the newer setup file, "
                         "or pass --force." % v)
    while v < SCHEMA_VERSION:
        data = MIGRATIONS[v - 1](data)
        v += 1
    data["schema_version"] = SCHEMA_VERSION
    return data


# --------------------------------------------------------------------------- manifest entries

# fields each entry kind needs; entries missing them are dropped instead of trusted
ENTRY_FIELDS = {
    "file": ("path",),
    "block": ("path", "id"),
    "json": ("path", "key"),
    "jsonlist": ("path", "key"),
    "ini": ("path", "section", "key"),
    "uplugin": ("path", "name"),
}

# AgentKit/.backup/ only holds copies of user files AgentKit changed, never its own state files
RECOVER = ("Restore it from version control if it is in it, or delete it to start fresh, then run setup again.")


# answers whose type the code relies on (None means "not set" everywhere); other keys are passed through
ANSWER_TYPES = OrderedDict([
    ("agents", "strings"), ("features", "strings"), ("platforms", "strings"), ("roles_enable", "strings"),
    ("roles_disable", "strings"), ("agent_scope", "object"), ("game_mode", "string"), ("net_topology", "string"),
    ("net_backend", "string"), ("lang", "string"), ("autonomy", "string"), ("editor_link", "string"),
    ("workspace", "string"), ("editor_port", "port"), ("editor_consent", "bool"),
    ("exclude_platform_folders", "bool"), ("delegation", "string"), ("spawn_agents", "string"), ("hooks", "bool"),
    ("bridge_activation", "string"), ("graph_plugin", "bool"), ("vcs_files", "string"), ("readonly_mcp", "strings"),
    ("readonly_editor_mcp", "bool"), ("overlay", "bool"),
])
_TYPE_TEXT = {"strings": "a list of strings", "object": "an object", "string": "a string", "port": "a port number",
              "bool": "true or false"}
# answers that must be one of a fixed set (a misspelling would silently fall back to the default otherwise)
ANSWER_CHOICES = OrderedDict([
    ("delegation", ("flexible", "strict")),
    ("spawn_agents", ("never", "ask", "always")),
    ("bridge_activation", ("uproject", "uplugin")),
    ("autonomy", ("ask", "balanced", "autonomous")),
    ("vcs_files", ("local", "shared")),
])


def answers_problem(answers):
    """None, or why `answers` (from project.json or an --answers file) has a value of the wrong type."""
    for key, kind in ANSWER_TYPES.items():
        value = answers.get(key)
        if value is None:
            continue
        if kind == "strings":
            ok = isinstance(value, list) and all(isinstance(v, str) for v in value)
        elif kind == "object":
            ok = isinstance(value, dict)
        elif kind == "string":
            ok = isinstance(value, str)
        elif kind == "port":
            ok = (isinstance(value, int) and not isinstance(value, bool)) or \
                (isinstance(value, str) and value.strip().isdigit())
        else:
            ok = isinstance(value, bool)
        if not ok:
            return "\"%s\" is %s, not %s" % (key, json.dumps(value)[:60], _TYPE_TEXT[kind])
    for key, choices in ANSWER_CHOICES.items():
        value = answers.get(key)
        if value is not None and value not in choices:
            return "\"%s\" is %s, not one of %s" % (key, json.dumps(value)[:60], ", ".join(choices))
    return None


# 6.2: an --answers file is checked more closely than a saved project.json (which an older kit may have written): a
# misspelled value there gave a setup that fits no choice (a multiplayer game without its network roles, an editor
# link written as none) without a word. "" stands for "not set" in the two network answers.
ANSWERS_FILE_CHOICES = OrderedDict([
    ("game_mode", ("single", "multi", "single_online", "local_coop", "undecided")),
    ("lang", ("cpp", "hybrid", "bp")),
    ("editor_link", ("native", "bridge", "none")),
    ("net_topology", ("", "listen", "dedicated", "both")),
    ("net_backend", ("", "none", "eos", "steam", "custom")),
])


def answers_file_problem(extra):
    """None, or why an --answers file cannot be used: answers_problem, a value that is none of the choices setup
    itself offers, or a port that is no port."""
    why = answers_problem(extra)
    if why:
        return why
    for key, choices in ANSWERS_FILE_CHOICES.items():
        value = extra.get(key)
        if value is not None and value not in choices:
            return "\"%s\" is %s, not one of %s" % (key, json.dumps(value)[:60],
                                                  ", ".join(c for c in choices if c))
    port = extra.get("editor_port")
    if port is not None and not valid_port(port):
        return "\"editor_port\" is %s, not a port number from 1 to 65535" % json.dumps(port)[:60]
    return None


def valid_port(value):
    """7.1: True for a port number from 1 to 65535, as a number or as text of digits (one rule for the --answers
    file, the saved answers, --editor-port and the setup question)."""
    if isinstance(value, bool):
        return False
    if isinstance(value, str):
        value = value.strip()
        if not value.isdigit() or len(value) > 6:
            return False
        value = int(value)
    return isinstance(value, int) and 1 <= value <= 65535


def answers_file_unknown(extra):
    """The keys of an --answers file that setup does not know (a misspelled key changes nothing), sorted."""
    return sorted(k for k in extra if k not in ANSWER_TYPES)


# project.json "detected": what detection suggested when the answers were saved (profile.detected_snapshot). A saved
# answer equal to it was the detected default, so a re-run may follow a new detection; one that differs was chosen.
DETECTED_TYPES = OrderedDict([
    ("lang", "string"), ("features", "strings"), ("platforms", "strings"), ("editor_link", "string"),
    ("engine_found", "bool"),
])


def detected_problem(snapshot):
    """None, or why a project.json "detected" snapshot cannot be used."""
    if not isinstance(snapshot, dict):
        return "it is not an object"
    for key, kind in DETECTED_TYPES.items():
        value = snapshot.get(key)
        if kind == "strings":
            ok = isinstance(value, list) and all(isinstance(v, str) for v in value)
        elif kind == "string":
            ok = isinstance(value, str)
        else:
            ok = isinstance(value, bool)
        if not ok:
            return "\"%s\" is %s, not %s" % (key, "missing" if value is None else json.dumps(value)[:60],
                                             _TYPE_TEXT[kind])
    return None


def valid_entry(e):
    if not isinstance(e, dict) or e.get("kind") not in ENTRY_FIELDS:
        return False
    for field in ENTRY_FIELDS[e["kind"]]:
        value = e.get(field)
        if field == "key" and e["kind"] in ("json", "jsonlist"):
            if not isinstance(value, list) or not value or not all(isinstance(k, str) for k in value):
                return False
        elif not isinstance(value, str) or not value:
            return False
    return True


def union_entries(old_entries, new_entries, key_fn):
    """Entries covering both what the old manifest owned and what a plan is about to write.

    Saved before applying, so a crash mid-apply never leaves something we wrote untracked. For keys in both the
    old entry wins (it still matches anything not written yet) and remembers the new hash as `pending_sha`."""
    new_by_key = OrderedDict((key_fn(e), e) for e in new_entries)
    out, seen = [], set()
    for e in old_entries:
        k = key_fn(e)
        seen.add(k)
        new = new_by_key.get(k)
        e = OrderedDict(e)
        if new is not None:
            if new.get("sha") and new.get("sha") != e.get("sha"):
                e["pending_sha"] = new["sha"]
            if e["kind"] == "jsonlist":
                added = list(e.get("added") or [])
                e["added"] = added + [i for i in new.get("added") or [] if i not in added]
                if "original" in new and "original" not in e:
                    e["original"] = new["original"]
        out.append(e)
    for k, e in new_by_key.items():
        if k not in seen:
            out.append(e)
    return out


# --------------------------------------------------------------------------- files

class State(object):
    def __init__(self, project_dir, vcs=None):
        self.dir = os.path.join(project_dir, "AgentKit")
        self.project_json = os.path.join(self.dir, "project.json")
        self.manifest_json = os.path.join(self.dir, "manifest.json")
        self.local_dir = os.path.join(self.dir, ".local")
        self.snapshot_dir = os.path.join(self.local_dir, "backups")     # `uak backup` (uak.py BACKUPS_DIR_NAME)
        self.custom_dir = os.path.join(self.dir, "custom")
        self.backup_dir = os.path.join(self.dir, ".backup")
        self.project_dir = project_dir
        self.vcs = vcs                  # same object the Writer gets (make_writable/added/deleting) or None
        self.warnings = []              # problems found while reading state; the CLI prints them

    def exists(self):
        return os.path.isfile(self.project_json)

    def manifest_missing(self):
        """project.json exists but manifest.json is missing or lists nothing: we no longer know what we wrote.
        (A damaged manifest.json raises StateError instead.)"""
        if not self.exists():
            return False
        if not os.path.isfile(self.manifest_json):
            return True
        return not (self.load_manifest() or {}).get("entries")

    def _load(self, path):
        """The file's JSON object, or None if there is no such file. Anything else raises StateError."""
        name = "AgentKit/" + os.path.basename(path)
        if not os.path.lexists(path):
            return None
        try:
            data = util.load_json(path, None)
        except ValueError as exc:
            raise StateError("%s is damaged (not valid JSON: %s).\n%s%s" % (name, exc, RECOVER, self._fresh_hint(path)))
        if data is None and util.read_text(path) is None:
            raise StateError("%s could not be read (is it a file you have permission to read?).\n%s%s"
                             % (name, RECOVER, self._fresh_hint(path)))
        if not isinstance(data, dict):
            raise StateError("%s is damaged (not a JSON object).\n%s%s" % (name, RECOVER, self._fresh_hint(path)))
        return data

    def _fresh_hint(self, path):
        if path == self.manifest_json:
            return ("\nWithout a manifest, AgentKit re-adopts only files and settings that match exactly what it would "
                    "write; anything else is treated as yours.")
        return "\nWithout project.json, the setup asks its questions again."

    def _write(self, path, text, add=True):
        # machine-local files (.local/) are never opened in Perforce, not even for edit
        local = os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(os.path.abspath(self.local_dir)))
        util.vcs_write_bytes(path, util.encode(util.norm_text(text), "utf-8"), None if local else self.vcs, add=add)

    def _warn(self, text):
        if text not in self.warnings:
            self.warnings.append(text)

    def load_answers(self, force=False):
        data = self._load(self.project_json)
        if data is None:
            return None
        try:
            data = migrate(data)
        except StateError:
            if not force:
                raise
        answers = data.get("answers")
        if answers is None:
            answers = {}
        if not isinstance(answers, dict):
            raise StateError("AgentKit/project.json is damaged (\"answers\" is not an object).\n" + RECOVER)
        answers = OrderedDict(answers)
        if answers.get("editor_port") in (0, "0"):
            # 7.1: the port prompt of 7.0 and older took 0 and saved it, while the files got the default port
            del answers["editor_port"]
            self._warn("AgentKit/project.json has \"editor_port\": 0, which is no port: setup uses the default port "
                       "instead, as the files already do (to pick another one, run setup with --editor-port N)")
        # 7.1: the saved answers are checked as an --answers file is (a port outside 1-65535, a game type or an
        # editor link that is none of the choices): a hand-edited value used to be taken without a word
        why = answers_file_problem(answers)
        if why:
            raise StateError("AgentKit/project.json is damaged (in \"answers\", %s).\nCorrect that value, or %s"
                             % (why, RECOVER[0].lower() + RECOVER[1:]))
        return answers

    def load_detected(self):
        """The "detected" snapshot saved with the answers, or None (none yet: saved by an older AgentKit). A damaged
        snapshot is ignored with a warning: re-runs then treat the answers like an older AgentKit's."""
        data = self._load(self.project_json)
        if data is None or data.get("detected") is None:
            return None
        why = detected_problem(data["detected"])
        if why:
            self._warn("ignored \"detected\" in AgentKit/project.json (%s); this run compares fresh detection with "
                       "your saved answers instead, and saves a new one" % why)
            return None
        return OrderedDict((k, data["detected"][k]) for k in DETECTED_TYPES)

    def accepted_overrides(self):
        """7.1: {key: mark} of the files in AgentKit/custom/ that replace a part of the kit the safety hooks depend on
        and that a person accepted (cli.Session.check_safety_overrides): saved in AgentKit/project.json, which agents
        cannot edit. {} when there is none, or the file cannot be read."""
        try:
            data = self._load(self.project_json)
        except StateError:
            return {}
        found = (data or {}).get("accepted_overrides")
        if not isinstance(found, dict):
            return {}
        return dict((str(k), v) for k, v in found.items() if isinstance(v, str))

    def save_answers(self, answers, project_name, detected=None, link=None, vcs_kind=None, vcs_files=None,
                     readonly_roles=None, specialist_roles=None, accepted=None):
        """link: the editor link agents get (profile.live_link), for uak; answers["editor_link"] when None.
        vcs_kind: the version control detected (perforce, git, plastic, none), kept for offline re-runs.
        vcs_files: where AgentKit's files live (profile.vcs_files: local, shared or none), for uak.
        readonly_roles: the ids of the roles this run made read-only (built-in and custom), for `uak hook`: the
        hook must know them from a file agents cannot edit, not only from the agent files.
        specialist_roles: the ids of every installed specialist role (tier != director), for strict delegation."""
        data = OrderedDict([
            ("schema_version", SCHEMA_VERSION),
            ("generator_version", VERSION),
            ("project", OrderedDict([("name", project_name)])),
            ("answers", answers),
        ])
        if detected is not None:
            data["detected"] = detected
        if vcs_kind is not None:
            data["vcs"] = OrderedDict([("kind", vcs_kind)])
            if vcs_files is not None:
                data["vcs"]["files"] = vcs_files
        # uak reads these (content/runtime/uak.py)
        data["editor"] = OrderedDict([("link", answers.get("editor_link") if link is None else link),
                                      ("port", answers.get("editor_port"))])
        data["game"] = OrderedDict([("mode", answers.get("game_mode"))])
        data["net"] = OrderedDict([("topology", answers.get("net_topology") or "")])
        if readonly_roles is not None or specialist_roles is not None:
            roles_doc = OrderedDict()
            if readonly_roles is not None:
                roles_doc["readonly"] = sorted(str(r) for r in readonly_roles)
            if specialist_roles is not None:
                roles_doc["specialists"] = sorted(str(r) for r in specialist_roles)
            data["roles"] = roles_doc
        if accepted:
            # 7.1: only when there is something (a project without such files gets the project.json of 7.0)
            data["accepted_overrides"] = OrderedDict(sorted(accepted.items()))
        self._write(self.project_json, util.dump_json(data))

    def load_manifest(self):
        data = self._load(self.manifest_json)
        if data is not None and not isinstance(data.get("entries"), list):       # also: {} or no "entries"
            raise StateError("AgentKit/manifest.json is damaged (\"entries\" is not a list).\n%s%s"
                             % (RECOVER, self._fresh_hint(self.manifest_json)))
        if data is not None and not isinstance(data.get("workspace") or ".", str):
            raise StateError("AgentKit/manifest.json is damaged (\"workspace\" is not a folder path).\n%s%s"
                             % (RECOVER, self._fresh_hint(self.manifest_json)))
        return data

    def manifest_workspace(self):
        """The workspace (relative to the project folder) the manifest's entries are relative to, or None."""
        data = self.load_manifest()
        return (data.get("workspace") or ".") if data else None

    def manifest_entries(self, workspace_dir, allow_outside=()):
        """Old manifest entries with paths rebased onto the current workspace root (malformed entries dropped).
        allow_outside: absolute paths AgentKit may edit outside any workspace (the git exclude file); entries for
        them are kept wherever they were recorded."""
        data = self.load_manifest()
        if not data:
            return []
        allowed = set()
        for p in allow_outside:
            allowed.add(os.path.normcase(os.path.normpath(os.path.abspath(p))))
            allowed.add(os.path.normcase(util.resolve_path(p)))
        old_ws = os.path.normpath(os.path.join(self.project_dir, data.get("workspace") or "."))
        entries = []
        for e in data.get("entries") or []:
            if valid_entry(e):
                entries.append(e)
            else:
                self._warn("ignored a malformed entry in AgentKit/manifest.json: %s" % str(e)[:160])
        if os.path.normcase(old_ws) == os.path.normcase(os.path.normpath(workspace_dir)):
            return entries
        rebased = []
        old_prefix = os.path.normcase(old_ws).rstrip(os.sep) + os.sep
        for e in entries:
            e = OrderedDict(e)
            if util.unsafe_rel_path(e["path"]) is None:     # unsafe ones are refused by the Writer
                full = os.path.normpath(os.path.join(old_ws, *e["path"].split("/")))
                outside_ok = os.path.normcase(full) in allowed or os.path.normcase(util.resolve_path(full)) in allowed
                if outside_ok:
                    try:
                        e["path"] = util.relposix(full, workspace_dir)
                    except ValueError:          # another drive: the Writer accepts the allowed absolute path
                        e["path"] = full
                    rebased.append(e)
                    continue
                if not os.path.normcase(full).startswith(old_prefix):
                    # AgentKit only writes inside the workspace: an entry outside the one it was recorded for is not
                    # ours, and rebasing could carry it into the new workspace
                    self._warn("ignored AgentKit/manifest.json entry for %r (it is outside the workspace %s it was "
                               "recorded for); AgentKit never writes or deletes there" % (e["path"], old_ws))
                    continue
                e["path"] = util.relposix(full, workspace_dir)
            rebased.append(e)
        return rebased

    def check_downgrade(self, force=False):
        data = self.load_manifest() or {}
        theirs = data.get("generator_version")
        if theirs and version_tuple(theirs) > version_tuple(VERSION) and not force:
            raise StateError("This project was last generated by AgentKit %s, which is newer than this setup file (%s). "
                             "Run AgentKit/agentkit.cmd (the newer copy) or pass --force." % (theirs, VERSION))

    def save_manifest(self, entries, workspace_rel):
        data = OrderedDict([
            ("generator_version", VERSION),
            ("schema_version", SCHEMA_VERSION),
            ("workspace", workspace_rel),
            ("entries", entries),
        ])
        self._write(self.manifest_json, util.dump_json(data))

    def snapshots(self):
        """(files, bytes) of the `uak backup` snapshots in AgentKit/.local/backups/, its index not counted."""
        count = size = 0
        for folder, _dirs, names in os.walk(self.snapshot_dir):
            for name in names:
                path = os.path.join(folder, name)
                if folder == self.snapshot_dir and name == "index.jsonl":
                    continue
                count += 1
                try:
                    size += os.path.getsize(path)
                except OSError:
                    pass
        return count, size

    def remove_local(self):
        """Uninstall: delete AgentKit/.local/, except the `uak backup` snapshots: one can be the only copy of work
        that was never submitted. They stay where `uak backup --restore` finds them after a new setup."""
        # a .local that is a link or a Windows junction (os.path.islink is False for one) leads to another folder:
        # rmtree refuses it, and the loop below would delete what is there
        linked = os.path.normcase(util.resolve_path(self.local_dir)) != os.path.normcase(
            os.path.join(util.resolve_path(self.dir), ".local"))
        if linked or not self.snapshots()[0]:
            util.rmtree_force(self.local_dir)
            return
        for name in os.listdir(self.local_dir):
            path = os.path.join(self.local_dir, name)
            if os.path.normcase(path) == os.path.normcase(self.snapshot_dir):
                continue
            if os.path.isdir(path) and not os.path.islink(path):
                util.rmtree_force(path)
                continue
            try:
                util.vcs_remove(path)
            except OSError:
                pass            # in use: left, as rmtree_force leaves it

    def remove_state_files(self, keep=()):
        """Uninstall: delete project.json and manifest.json (p4 delete when versioned) and the machine-local folder
        (remove_local). keep: those of the two to leave as they are (local mode: they are in version control)."""
        for path in (self.project_json, self.manifest_json):
            if os.path.lexists(path) and path not in keep:
                util.vcs_remove(path, self.vcs)
        self.remove_local()

    def machine_value(self, key):
        """A string from AgentKit/.local/machine.json, or "" (no such file, key or string; an unreadable file only
        cached this machine's engine and Python, and the next run rewrites it)."""
        try:
            data = util.load_json(os.path.join(self.local_dir, "machine.json"), {})
        except ValueError:
            return ""
        value = data.get(key) if isinstance(data, dict) else None
        return value if isinstance(value, str) else ""

    def saved_vcs_kind(self):
        """The version-control kind saved with the answers, or ""."""
        try:
            data = self._load(self.project_json)
        except StateError:
            return ""
        kind = ((data or {}).get("vcs") or {}).get("kind") if isinstance((data or {}).get("vcs"), dict) else None
        return kind if isinstance(kind, str) else ""

    def machine_list(self, key):
        """A list of strings from AgentKit/.local/machine.json, or []."""
        try:
            data = util.load_json(os.path.join(self.local_dir, "machine.json"), {})
        except ValueError:
            return []
        value = data.get(key) if isinstance(data, dict) else None
        return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []

    def machine_data(self):
        """AgentKit/.local/machine.json as an object ({} when missing or unreadable)."""
        try:
            data = util.load_json(os.path.join(self.local_dir, "machine.json"), {})
        except ValueError:
            return OrderedDict()
        return OrderedDict(data) if isinstance(data, dict) else OrderedDict()

    def update_machine(self, values):
        """Set (or, with None, remove) keys of AgentKit/.local/machine.json, keeping the others (a run that changes
        nothing else in the project: the request to switch to local files)."""
        data = self.machine_data()
        for key, value in values.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        util.ensure_dir(self.local_dir)
        self._write(os.path.join(self.local_dir, "machine.json"), util.dump_json(data), add=False)

    def save_machine(self, engine, python_path, keep_engine=False, offline=False, unopened=(), extra=None):
        """engine None (not found this run): keep_engine keeps the engine saved before (uak still uses it), else
        engine_root and engine_version are blanked (cli.Session.saved_engine decides). extra: more keys to save (a
        pending request to switch to local files is not carried over: a run that saves this file applied its mode)."""
        util.ensure_dir(self.local_dir)
        if engine is not None:
            root, version = engine.root, engine.version
        elif keep_engine:
            root, version = self.machine_value("engine_root"), self.machine_value("engine_version")
        else:
            root, version = "", ""
        data = OrderedDict([
            ("engine_root", root),
            ("engine_version", version),
            ("python", python_path or ""),
            ("host", _hostname()),      # the bridge stays idle where a (wrongly versioned) marker names another host
            ("last_setup_offline", bool(offline)),   # p4 was not reached: generated files may be unversioned
            ("unopened", list(unopened)),            # files written without being opened in Perforce (reconciled later)
        ])
        data.update(extra or {})
        # .local/ is never versioned: make read-only files writable, but never open them for add
        self._write(os.path.join(self.local_dir, "machine.json"), util.dump_json(data), add=False)
        self._write(os.path.join(self.local_dir, "python.txt"), _cmd_safe_path(python_path or "") + "\n", add=False)
