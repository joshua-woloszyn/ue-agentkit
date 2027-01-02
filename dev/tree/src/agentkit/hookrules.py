"""10.2: the project's rules for agents, as files the owner switches and fills.

Two places in a project:
- AgentKit/custom/hooks/<name>.json: one switch per stock rule of the safety hook ({"on": true}). The rule's name is the
  file's name (binary-assets.json is "Binary assets"). Setup creates each file once; after that it is the owner's.
- AgentKit/custom/hooks.json: the owner's own lists (folders and files agents never touch or ask about first,
  commands they never run or ask about first).

The hook (content/runtime/uak.py: HOOK_RULE_IDS, hook_rule_states, custom_rules) reads both at every call. This module
is what setup (generate.py) and the app's Project rules page (app.py) use to write them. Agents change neither file:
that wall has no switch.
"""
import hashlib
import json
import os
import re
import stat
import subprocess
import time
from collections import OrderedDict

RULES_DIR = "hooks"
CUSTOM_FILE = "hooks.json"
# (list in the file, heading on the page, what an entry is, an example)
LISTS = (
    ("never_touch", "Never touch", "Folders and files agents can never change, delete or move.",
     "Content/Core   or   *.pem"),
    ("ask_first", "Ask me first", "Folders and files an agent may change only after you said yes.",
     "Config/DefaultGame.ini"),
    ("never_run", "Never run", "Commands agents can never run.", "git reset --hard"),
    ("ask_before_run", "Ask before running", "Commands an agent may run only after you said yes.",
     "npm publish"),
)
LIST_KEYS = tuple(row[0] for row in LISTS)
LIST_LABELS = {"never_touch": "never touch", "ask_first": "ask first", "never_run": "never run",
               "ask_before_run": "ask before running"}
MAX_ENTRY = 300
MAX_ENTRIES = 2000              # per list: what the hook reads (uak.py CUSTOM_RULES_MAX)
SEAL_DIR = "rules"              # in the app's folder: the accepted copy of each project's rules (uak.py SEAL_DIR)
NO_WINDOW = 0x08000000
_COMMENT_RX = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', re.S)
_TRAILING_RX = re.compile(r'("(?:\\.|[^"\\])*")|,(\s*[}\]])')

# (file name without .json, what the rule enforces, why it should stay on ("" = no warning))
RULES = (
    ("binary-assets",
     "Agents cannot write .uasset, .umap and other binary Unreal files directly. They change assets through the "
     "editor instead.",
     "A binary asset written as a plain file is usually a broken asset."),
    ("delete-project-files",
     "You are asked before an agent deletes or moves an asset, a map or a source file.",
     "Without it an agent can delete your work without asking."),
    ("bulk-delete",
     "You are asked before a command that deletes files it does not name one by one (a search piped into a delete, "
     "find -delete, xargs rm).",
     "One wrong search can delete far more than was meant."),
    ("version-control",
     "You are asked before commands that publish or throw away work: git push, reset, clean, restore and branch "
     "deletion; Perforce submit, shelve, revert, sync and delete; Plastic checkin and undo; GitHub pull requests "
     "and releases; recursive deletes.",
     "These are the commands that are hard or impossible to undo."),
    ("engine-files",
     "Agents cannot change files of the Unreal Engine itself.",
     "A changed engine file breaks every project that uses that engine."),
    ("build-and-saved-folders",
     "Agents cannot write in Binaries, Intermediate, DerivedDataCache or Saved. Those are made by the build and the "
     "editor.",
     ""),
    ("outside-project",
     "You are asked before an agent's edit tool writes a file outside the project, and before a command writes to "
     "shell start files or system files.",
     ""),
    ("project-settings-files",
     "You are asked before an agent changes the .uproject or a .uplugin file (unless the project's autonomy is "
     "\"autonomous\"), and before it changes a Config .ini file (when autonomy is \"ask\").",
     ""),
    ("mcp-servers",
     "You are asked before an agent changes which MCP servers the agents can call (the link to the editor is one "
     "of them).",
     ""),
    ("agent-hook-settings",
     "You are asked before an agent changes an agent program's own hook and permission files (for example "
     ".claude/settings.json).",
     "An agent that can change these files can switch every other check off."),
    ("kit-files",
     "Agents cannot change AgentKit's own files: its program, the roles' tool limits, its records and the files "
     "setup generated. You are asked before an agent runs setup with changed answers.",
     "An agent that can change these files can switch every other check off."),
    ("snapshots",
     "Agents cannot change the snapshots that `uak backup` keeps. You are asked before one is deleted and before a "
     "whole task is undone.",
     "The snapshots are the way back when a change goes wrong."),
    ("unreadable-changes",
     "A patch or command the hook cannot read (an encoded command, a patch from a pipe, more files than it can "
     "check) is sent back to the agent or put to you.",
     "Without it a change nobody checked goes through."),
    ("strict-delegation",
     "In a project set up with strict delegation: only the specialist agents change project files, the Director "
     "does not. Does nothing in a project with flexible delegation.",
     ""),
    ("role-limits",
     "Read-only roles (code reviewer, Kit Doctor) cannot change files, and the Housekeeper only changes notes and "
     "scratch files.",
     ""),
)
RULE_IDS = tuple(row[0] for row in RULES)
KEEP_ON = frozenset(row[0] for row in RULES if row[2])


def rule_name(rule_id):
    """The rule's name as people read it, from its file name: binary-assets -> "Binary assets"."""
    text = str(rule_id).replace("-", " ").replace("_", " ").strip()
    text = " ".join("MCP" if w.lower() == "mcp" else w for w in text.split())      # (the one short form in a name)
    return text[:1].upper() + text[1:]


def rule_file_text(rule_id, on=True):
    """The switch file of a stock rule as setup writes it once."""
    row = next(r for r in RULES if r[0] == rule_id)
    doc = OrderedDict([("on", bool(on)), ("enforces", row[1])])
    if row[2]:
        doc["keep_on"] = row[2]
    doc["_how"] = ("Switch it in the UE AgentKit app (pick the project, More, Project rules). By hand: change \"on\" "
                   "here to true or false; switching a check OFF by hand counts only after you accepted it (the "
                   "app's Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). The "
                   "rule's name is this file's name. Agents cannot change this file.")
    return json.dumps(doc, indent=2) + "\n"


def custom_file_text():
    """AgentKit/custom/hooks.json as setup writes it once: four empty lists."""
    doc = OrderedDict((key, []) for key in LIST_KEYS)
    doc["_how"] = ("Your own rules for agents in this project. Fill them in the UE AgentKit app (pick the project, "
                   "More, Project rules) or here. never_touch / ask_first: a folder or file from the project folder "
                   "(Content/Core), or a name with * (*.pem). never_run / ask_before_run: the words of a command "
                   "(git reset --hard: the program first, then words it is run with). An entry you add by "
                   "hand holds at once; one you take out by hand still holds until you accepted that (the app's "
                   "Project rules page, or `AgentKit/tools/uak rules --accept` in your own terminal). Agents "
                   "cannot change this file.")
    return json.dumps(doc, indent=2) + "\n"


def loads_lenient(text):
    """JSON as people save it by hand: // and /* */ comments and a comma after the last entry are allowed (the hook
    reads the rule files the same way: uak.py loads_json_lenient)."""
    try:
        return json.loads(text, object_pairs_hook=OrderedDict)
    except ValueError:
        plain = _COMMENT_RX.sub(lambda m: m.group(1) or "", text)
        return json.loads(_TRAILING_RX.sub(lambda m: m.group(1) or m.group(2), plain), object_pairs_hook=OrderedDict)


def _read(path):
    """(the file's JSON or None, why not): UTF-8 with or without a mark, UTF-16 (Windows PowerShell's `>`)."""
    try:
        with open(path, "rb") as f:
            data = f.read()
        if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
            text = data.decode("utf-16", "replace")
        else:
            text = (data[3:] if data.startswith(b"\xef\xbb\xbf") else data).decode("utf-8", "replace")
        return loads_lenient(text), ""
    except RecursionError:
        return None, "it is nested too deep to read"
    except (OSError, IOError, ValueError) as exc:
        return None, str(exc)[:120]


def _shown(path):
    """A rule file's path as messages show it: from AgentKit/ on."""
    norm = path.replace("\\", "/")
    at = norm.lower().rfind("/agentkit/")
    return norm[at + 1:] if at >= 0 else os.path.basename(norm)


def vcs_kind(project_dir):
    """"perforce", "git", ... as setup wrote it into AgentKit/project.json ("" when not known)."""
    doc, _why = _read(os.path.join(project_dir, "AgentKit", "project.json"))
    vcs = doc.get("vcs") if isinstance(doc, dict) else None
    return str(vcs.get("kind") or "").lower() if isinstance(vcs, dict) else ""


def _is_local_mode(project_dir):
    """True when AgentKit/project.json says AgentKit's files are kept local (never touch VCS)."""
    doc, _why = _read(os.path.join(project_dir, "AgentKit", "project.json"))
    if not isinstance(doc, dict):
        return False
    vcs = doc.get("vcs") if isinstance(doc.get("vcs"), dict) else {}
    mode = str(vcs.get("files") or "").strip().lower()
    if mode:
        return mode == "local"
    answers = doc.get("answers") if isinstance(doc.get("answers"), dict) else {}
    return str(answers.get("vcs_files") or "").strip().lower() == "local"


def _p4_revert(path, project_dir, run=None):
    """Best-effort `p4 revert` used when rolling back a failed multi-switch write after `p4 edit`."""
    try:
        env = dict(os.environ)
        env["PWD"] = os.path.abspath(project_dir)
        kw = {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL,
              "cwd": project_dir, "env": env, "timeout": 30}
        if os.name == "nt":
            kw["creationflags"] = NO_WINDOW
        (run or subprocess.run)(["p4", "revert", path], **kw)
    except (OSError, subprocess.SubprocessError):
        pass


def read_only(path):
    """True for an existing file that is marked read-only: Windows' attribute, or no write bit for its owner (what
    Perforce gives the files it syncs; `os.access` alone says "writable" to an administrator)."""
    try:
        return not (os.stat(path).st_mode & stat.S_IWUSR) or not os.access(path, os.W_OK)
    except OSError:
        return False


def make_writable(path, project_dir=None, run=None, checked_out=None):
    """10.3 / 10.55 (M16): an existing read-only rule file before it is written. In a shared Perforce project (the
    files are read-only until checked out): `p4 edit`, so the change reaches the team; never run `p4 edit` when the
    project is in local files mode. Anywhere else (including local mode) the read-only bit is cleared directly."""
    if not os.path.exists(path) or not read_only(path):
        return
    if project_dir and vcs_kind(project_dir) == "perforce" and not _is_local_mode(project_dir):
        said = ""
        try:
            env = dict(os.environ)
            env["PWD"] = os.path.abspath(project_dir)
            kw = {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL,
                  "cwd": project_dir, "env": env, "timeout": 30}
            if os.name == "nt":
                kw["creationflags"] = NO_WINDOW
            p = (run or subprocess.run)(["p4", "edit", path], **kw)
            said = (p.stdout or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
            said = said[0][:160]
        except (OSError, subprocess.SubprocessError) as exc:
            said = "p4 could not be run: %s" % str(exc)[:120]
        if not read_only(path):
            if checked_out is not None:
                checked_out.append(path)
            return
        raise OSError("%s is read-only because it is in Perforce, and `p4 edit` did not check it out (%s). Check "
                      "it out in Perforce (p4 edit), then click again" % (_shown(path), said or "no answer"))
    os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE)


def _write(path, doc, project_dir=None, checked_out=None):
    """Write a rule file: beside it first, then in its place. 10.3: a read-only file is checked out or made
    writable (make_writable); Windows saying "in use" (a hook reading it, a virus scanner) is tried again a few
    times; whatever fails, the half-written file beside it is taken away and the error names the rule file."""
    if project_dir is not None:
        if not os.path.isdir(project_dir) or not os.path.isdir(os.path.join(project_dir, "AgentKit")):
            raise OSError("the project folder is no longer there (%s)" % project_dir)
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        os.makedirs(folder)
    if os.path.isdir(path):
        raise OSError("%s is a folder, not a file" % _shown(path))
    make_writable(path, project_dir, checked_out=checked_out)
    tmp = "%s.tmp%d" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(doc, f, indent=2)
            f.write("\n")
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.1)
    except OSError as exc:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise OSError("%s could not be written (%s)" % (_shown(path), exc.strerror or str(exc)[:120]))


def rules_dir(project_dir):
    return os.path.join(project_dir, "AgentKit", "custom", RULES_DIR)


def custom_path(project_dir):
    return os.path.join(project_dir, "AgentKit", "custom", CUSTOM_FILE)


def is_off(value):
    """As the hook reads "on": off only for false, 0 and the words off / no / false."""
    if isinstance(value, bool):
        return value is False
    if isinstance(value, (int, float)):
        return value == 0
    return isinstance(value, str) and value.strip().lower() in ("off", "no", "false", "0")


def _is_valid_on(value):
    """Matches uak.py hook_rule_states valid-on check (True or 'on'/'yes'/'true')."""
    return value is True or (isinstance(value, str) and value.strip().lower() in ("on", "yes", "true"))


def _find_switch_files(folder, rule_id):
    """All files in `folder` whose lowercase filename matches `<rule_id>.json`."""
    want = str(rule_id).lower() + ".json"
    if not os.path.isdir(folder):
        return []
    try:
        return sorted(n for n in os.listdir(folder) if n.lower() == want)
    except OSError:
        return []


def read_switches(project_dir):
    """The switches of a project, in the page's order: a list of {id, name, on, enforces, keep_on, known, problem}.
    First the stock rules this app knows whose file is there, then files it does not know (a newer kit's rule: named
    from its file, described from the file's own "enforces"). None when the project has no AgentKit/custom/hooks folder
    (set up by an AgentKit older than 10.2)."""
    folder = rules_dir(project_dir)
    if not os.path.isdir(folder):
        return None
    try:
        names = sorted(n for n in os.listdir(folder) if n.lower().endswith(".json"))
    except OSError:
        return None
    grouped = {}
    for n in names:
        grouped.setdefault(n[:-5].lower(), []).append(n)
    out = []
    for rule_id, enforces, keep in RULES:
        matches = grouped.get(rule_id) or []
        chosen = matches[0] if len(matches) == 1 else (rule_id + ".json")
        row = {"id": rule_id, "name": rule_name(rule_id), "on": True, "enforces": enforces, "keep_on": keep,
               "known": True, "problem": "", "path": os.path.join(folder, chosen)}
        if len(matches) > 1:
            row["problem"] = ("More than one file matches this rule (%s), so the rule stays on. Delete the extra file."
                              % ", ".join(matches))
        elif len(matches) == 1:
            doc, why = _read(row["path"])
            if not isinstance(doc, dict):
                row["problem"] = "The file cannot be read (%s), so the rule is on." % (why or "it is not a JSON object")
            else:
                val = doc.get("on")
                if is_off(val):
                    row["on"] = False
                elif not _is_valid_on(val):
                    row["problem"] = 'The file has no "on": true or "on": false, so the rule stays on.'
        out.append(row)
    for key in sorted(grouped):
        if key in RULE_IDS:
            continue
        matches = grouped[key]
        path = os.path.join(folder, matches[0])
        if len(matches) > 1:
            out.append({"id": key, "name": rule_name(key), "on": True,
                        "enforces": "This app does not know this rule (it may be from a newer AgentKit).",
                        "keep_on": "", "known": False,
                        "problem": "More than one file matches this rule (%s), so the rule stays on." % ", ".join(matches),
                        "path": path})
            continue
        doc, why = _read(path)
        problem = ""
        on = True
        if not isinstance(doc, dict):
            problem = "The file cannot be read (%s), so the rule is on." % (why or "it is not a JSON object")
            doc = {}
        else:
            val = doc.get("on")
            if is_off(val):
                on = False
            elif not _is_valid_on(val):
                problem = 'The file has no "on": true or "on": false, so the rule stays on.'
        out.append({"id": key, "name": rule_name(key), "on": on,
                    "enforces": str(doc.get("enforces") or "This app does not know this rule (it may be from a "
                                                           "newer AgentKit)."),
                    "keep_on": str(doc.get("keep_on") or ""), "known": False, "problem": problem, "path": path})
    return out


def _resolve_switch_path(folder, rule_id):
    matches = _find_switch_files(folder, rule_id)
    if len(matches) > 1:
        raise ValueError("More than one file matches %s (%s). Delete the extra file first"
                         % (rule_id, ", ".join(matches)))
    return os.path.join(folder, matches[0] if len(matches) == 1 else (rule_id + ".json"))


def set_switch(project_dir, rule_id, on, _checked_out=None):
    """Write "on" into the rule's file, keeping what else it holds (a new file gets the rule's own words)."""
    path = _resolve_switch_path(rules_dir(project_dir), rule_id)
    doc, _why = _read(path) if os.path.isfile(path) else (None, "")
    if not isinstance(doc, dict):
        doc = json.loads(rule_file_text(rule_id, on), object_pairs_hook=OrderedDict) if rule_id in RULE_IDS \
            else OrderedDict()
    doc["on"] = bool(on)
    _write(path, doc, project_dir, checked_out=_checked_out)


def set_switches(project_dir, changes):
    """Several switches at once ({rule id: on}), all or none (10.3: "All off..." left some checks off and some on
    when one file could not be written). Raises OSError / ValueError with nothing changed."""
    folder = rules_dir(project_dir)
    # Resolve all paths first so an ambiguity aborts before any file is touched
    targets = [(rule_id, _resolve_switch_path(folder, rule_id)) for rule_id in sorted(changes)]
    done = []
    checked_out = []
    try:
        for rule_id, path in targets:
            old = None
            if os.path.isfile(path):
                with open(path, "rb") as f:
                    old = f.read()
            set_switch(project_dir, rule_id, changes[rule_id], _checked_out=checked_out)
            done.append((path, old))
    except (OSError, ValueError) as exc:
        for path, old in reversed(done):
            try:
                if old is None:
                    os.remove(path)
                else:
                    with open(path, "wb") as f:
                        f.write(old)
            except OSError:
                pass
        for path in reversed(checked_out):
            _p4_revert(path, project_dir)
        raise OSError("%s. Nothing was changed" % str(exc).rstrip("."))


def _list_key(raw):
    """A list's name as the hook reads it: no letter case, - or a blank for _ ("Never-Touch")."""
    key = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
    return key if key in LIST_KEYS else ""


def lists_of(doc, problems=None):
    """{list: [entries]} of a parsed hooks.json, as the hook reads it (uak.py _custom_lists): a list's name in any
    letter case, one line of text for a list of one, entries that are no line of text left out, MAX_ENTRIES."""
    out = OrderedDict((key, []) for key in LIST_KEYS)
    if not isinstance(doc, dict):
        return out
    for raw, value in doc.items():
        key = _list_key(raw)
        if not key:
            if problems is not None and not str(raw).startswith("_"):
                problems.append('"%s" is not a list AgentKit knows: it does nothing.' % str(raw)[:40])
            continue
        if value is None:
            continue
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            if problems is not None:
                problems.append('"%s" must be a list of lines, not %s.' % (str(raw)[:40], type(value).__name__))
            continue
        if problems is not None and len(value) > MAX_ENTRIES:
            problems.append('"%s" has %d entries (only the first %d are read).' % (str(raw)[:40], len(value),
                                                                                   MAX_ENTRIES))
        bad = 0
        for item in value[:MAX_ENTRIES]:
            text = item.strip() if isinstance(item, str) else ""
            if text and len(text) <= MAX_ENTRY and "\n" not in text:
                if text not in out[key]:
                    out[key].append(text)
            else:
                bad += 1
        if problems is not None and bad:
            problems.append('"%s" has %d unreadable or blank %s that the hook ignores.'
                            % (str(raw)[:40], bad, "entry" if bad == 1 else "entries"))
    return out


def read_custom(project_dir):
    """({list: [entries]}, problem) from AgentKit/custom/hooks.json; a missing file is four empty lists."""
    out = OrderedDict((key, []) for key in LIST_KEYS)
    path = custom_path(project_dir)
    if not os.path.isfile(path):
        return out, ""
    doc, why = _read(path)
    if not isinstance(doc, dict):
        return out, ("AgentKit/custom/%s cannot be read (%s). Until it is put right, none of its rules is in force "
                     "and every change an agent makes is put to you." % (CUSTOM_FILE, why or "it is not a JSON object"))
    return lists_of(doc), ""


def read_custom_problems(project_dir):
    """Non-fatal warnings about hand-edited AgentKit/custom/hooks.json (unknown keys, bad entries) for RulesPage."""
    path = custom_path(project_dir)
    if not os.path.isfile(path):
        return []
    doc, _why = _read(path)
    if not isinstance(doc, dict):
        return []
    problems = []
    lists_of(doc, problems=problems)
    return problems


def clean_entry(key, text):
    """(entry, "") or ("", why not) for a line typed on the page."""
    entry = " ".join(str(text).split()) if key in ("never_run", "ask_before_run") else str(text).strip()
    if key in ("never_touch", "ask_first"):
        entry = entry.strip("\"'").strip().replace("\\", "/")
        unc = entry.startswith("//")
        entry = re.sub(r"/{2,}", "/", entry)        # 10.3: Content//Core named nothing
        if unc:
            entry = "/" + entry
        while entry.startswith("./"):
            entry = entry[2:]
        while entry.endswith("/."):
            entry = entry[:-2]
        if re.match(r"^[A-Za-z]:/?$", entry):
            entry = entry[:2] + "/"                 # a whole drive stays a drive (C:/), 10.2 stored "C:"
        elif len(entry) > 1:
            entry = entry.rstrip("/") or entry
    if not entry:
        return "", "Type something first."
    if len(entry) > MAX_ENTRY or "\n" in entry:
        return "", "That is too long (%d characters at most, one line)." % MAX_ENTRY
    if key in ("never_touch", "ask_first") and (
            entry.strip("*?/") == "" or entry in (".", "..", "*.*", "/*.*", "**/*.*")):
        return "", "That would be every file of the project. Name a folder, a file or an ending (*.pem)."
    if key in ("never_run", "ask_before_run") and entry.strip("*? ") == "":
        return "", "That would be every command. Type the words of the command (git reset --hard)."
    return entry, ""


def _change_custom(project_dir, key, change):
    path = custom_path(project_dir)
    doc, why = _read(path) if os.path.isfile(path) else (None, "")
    if os.path.isfile(path) and not isinstance(doc, dict):
        raise ValueError("AgentKit/custom/%s cannot be read (%s). Put the file right (or delete it) first"
                         % (CUSTOM_FILE, why or "it is not a JSON object"))
    if not isinstance(doc, dict):
        doc = json.loads(custom_file_text(), object_pairs_hook=OrderedDict)
    entries = lists_of(doc)[key]
    preserved_invalid = []
    for raw in list(doc.keys()):
        if _list_key(raw) == key:
            raw_val = doc[raw]
            if isinstance(raw_val, list):
                for item in raw_val:
                    text = item.strip() if isinstance(item, str) else ""
                    if not (text and len(text) <= MAX_ENTRY and "\n" not in text):
                        preserved_invalid.append(item)
            if raw != key:
                del doc[raw]        # the same list under another spelling: one list, under its own name
    updated = change(entries)
    # Keep all valid entries first (within MAX_ENTRIES) and any preserved invalid raw entries after them
    doc[key] = updated[:MAX_ENTRIES] + preserved_invalid
    _write(path, doc, project_dir)


def add_custom(project_dir, key, entry):
    def add(entries):
        if entry in entries:
            return entries
        if len(entries) >= MAX_ENTRIES:
            raise ValueError("This list is full (%d entries): the hook reads no more" % MAX_ENTRIES)
        return entries + [entry]
    _change_custom(project_dir, key, add)


def remove_custom(project_dir, key, entry):
    _change_custom(project_dir, key, lambda entries: [x for x in entries if x.strip() != entry])


def set_custom(project_dir, lists):
    """Write the four lists as given (undoing a change made outside the app), keeping the file's other keys."""
    path = custom_path(project_dir)
    doc, _why = _read(path) if os.path.isfile(path) else (None, "")
    if not isinstance(doc, dict):
        doc = json.loads(custom_file_text(), object_pairs_hook=OrderedDict)
    for raw in [k for k in doc if _list_key(k)]:
        del doc[raw]
    fresh = OrderedDict((key, list(lists.get(key) or [])) for key in LIST_KEYS)
    fresh.update(doc)
    _write(path, fresh, project_dir)


# ---- entries that name nothing -----------------------------------------------------------------------------------------
def _exists_any_case(root, rel):
    here = root
    for part in [x for x in rel.split("/") if x]:
        try:
            match = next((n for n in os.listdir(here) if n.lower() == part.lower()), None)
        except OSError:
            return False
        if match is None:
            return False
        here = os.path.join(here, match)
    return True


def names_nothing(project_dir, key, entry):
    """True for a never-touch / ask-first entry without * or ? that names no file or folder that exists now (read
    as the hook reads it: /Game/X is Content/X; an entry with a / in front counts from the project folder too)."""
    if key not in ("never_touch", "ask_first") or re.search(r"[*?]", entry):
        return False
    p = entry.replace("\\", "/")
    if p.startswith("~"):
        p = os.path.expanduser(p).replace("\\", "/")
    if re.match(r"^/game(?:/|$)", p, re.I):
        return not _exists_any_case(project_dir, "Content" + p[5:])
    if re.match(r"^[A-Za-z]:/", p) or p.startswith("//"):
        return not os.path.lexists(p)
    if p.startswith("/"):
        return not (os.path.lexists(p) or _exists_any_case(project_dir, p.strip("/")))
    return not _exists_any_case(project_dir, p)


# ---- do the project's agents run the hooks at all ----------------------------------------------------------------------
def hooks_state(project_dir):
    """{"wanted": the owner has the hooks on, "hooked": [names of the project's agents that run AgentKit's hooks],
    "unhooked": [names of those that have none]} from AgentKit/project.json. 10.3: the page said "All 15 are on" and
    "Saved" in a project where nothing calls the hook."""
    from agentkit import adapters
    doc, _why = _read(os.path.join(project_dir, "AgentKit", "project.json"))
    answers = doc.get("answers") if isinstance(doc, dict) and isinstance(doc.get("answers"), dict) else {}
    ids = [str(a) for a in answers.get("agents") or [] if isinstance(a, str)]
    custom_dir = os.path.join(project_dir, "AgentKit", "custom")
    reg = adapters.load_registry(custom_dir if os.path.isdir(custom_dir) else None)
    hooked = [reg[i].name for i in ids if i in reg and reg[i].get("hooks")]
    unhooked = [reg[i].name if i in reg else i for i in ids if i not in reg or not reg[i].get("hooks")]
    return {"wanted": answers.get("hooks") is not False, "hooked": hooked, "unhooked": unhooked,
            "known": isinstance(doc, dict)}


# ---- 10.46: spawning extra (ad-hoc) agents (stored in AgentKit/project.json, separate from delegation) ----------------
SPAWN_AGENT_MODES = (
    ("never", "Not allowed",
     "Only the installed AgentKit specialists may run. Creating or spawning extra ad-hoc agents is blocked."),
    ("ask", "At user's request",
     "The hook asks you first before the Director creates or spawns an extra ad-hoc agent (for example an adversarial reviewer)."),
    ("always", "Always (no approval)",
     "The Director may create and spawn extra in-workspace subagents without asking you first. Isolated branch/worktree clones still ask, and all project rules and read-only walls still hold."),
)
SPAWN_AGENT_VALID = tuple(row[0] for row in SPAWN_AGENT_MODES)


def read_spawn_agents(project_dir):
    """The project's spawn_agents setting ("never", "ask", or "always") from AgentKit/project.json ("ask" when unset)."""
    doc, _why = _read(os.path.join(project_dir, "AgentKit", "project.json"))
    answers = doc.get("answers") if isinstance(doc, dict) and isinstance(doc.get("answers"), dict) else {}
    val = str(answers.get("spawn_agents") or "").strip().lower()
    return val if val in SPAWN_AGENT_VALID else "ask"


def set_spawn_agents(project_dir, mode):
    """Save the project's spawn_agents setting into AgentKit/project.json (atomic write, Perforce checkout aware)."""
    mode = str(mode or "").strip().lower()
    if mode not in SPAWN_AGENT_VALID:
        raise ValueError("spawn_agents must be one of: %s" % ", ".join(SPAWN_AGENT_VALID))
    path = os.path.join(project_dir, "AgentKit", "project.json")
    doc, why = _read(path)
    if not isinstance(doc, dict):
        raise OSError("AgentKit/project.json could not be read (%s)" % (why or "missing"))
    answers = doc.get("answers")
    if not isinstance(answers, dict):
        answers = OrderedDict()
        doc["answers"] = answers
    answers["spawn_agents"] = mode
    _write(path, doc, project_dir)


# ---- 10.3: the accepted copy of a project's rules, in the app's folder ---------------------------------------------------
def _git_worktree_main(path):
    """If `path` sits inside a linked git worktree, return `(worktree_root, main_repo_root)` else `(None, None)`."""
    try:
        cur = os.path.realpath(os.path.abspath(path))
    except OSError:
        return None, None
    if not os.path.isdir(cur):
        cur = os.path.dirname(cur)
    for _ in range(40):
        dotgit = os.path.join(cur, ".git")
        if os.path.isdir(dotgit):
            return None, None
        if os.path.isfile(dotgit):
            try:
                with open(dotgit, "r", encoding="utf-8", errors="replace") as f:
                    line = (f.readline() or "").strip()
            except (OSError, IOError):
                return None, None
            if not line.lower().startswith("gitdir:"):
                return None, None
            gd = line.split(":", 1)[1].strip()
            if not os.path.isabs(gd):
                gd = os.path.join(cur, gd)
            gd = os.path.realpath(os.path.normpath(gd))
            common = os.path.join(gd, "commondir")
            main_git = ""
            if os.path.isfile(common):
                try:
                    with open(common, "r", encoding="utf-8", errors="replace") as f:
                        c = f.read().strip()
                    main_git = os.path.realpath(os.path.normpath(c if os.path.isabs(c) else os.path.join(gd, c)))
                except (OSError, IOError):
                    main_git = ""
            if not main_git and os.path.basename(os.path.dirname(gd)).lower() == "worktrees":
                main_git = os.path.dirname(os.path.dirname(gd))
            if main_git and os.path.isdir(main_git):
                main_root = os.path.dirname(main_git)
                if os.path.isdir(main_root) and os.path.normcase(main_root) != os.path.normcase(cur):
                    return cur, main_root
            return None, None
        parent = os.path.dirname(cur)
        if parent == cur:
            return None, None
        cur = parent
    return None, None


def worktree_main_dir(project_dir):
    """Map a linked git worktree project folder back to its main-repo project folder, or return project_dir."""
    pdir = os.path.abspath(project_dir)
    wt_root, main_root = _git_worktree_main(pdir)
    if wt_root and main_root:
        try:
            rel_wt = os.path.relpath(os.path.realpath(pdir), wt_root)
            cand = os.path.normpath(os.path.join(main_root, rel_wt))
            if os.path.isdir(cand):
                return os.path.abspath(cand)
        except (OSError, ValueError):
            pass
    return pdir


def local_dir_for(project_dir):
    """Unified AgentKit/.local path for a project (linked git worktrees share the main repo's AgentKit/.local)."""
    pdir = os.path.abspath(project_dir)
    main_dir = worktree_main_dir(pdir)
    if main_dir != pdir and os.path.isdir(os.path.join(main_dir, "AgentKit")):
        return os.path.join(main_dir, "AgentKit", ".local")
    return os.path.join(pdir, "AgentKit", ".local")


def _raw_seal_path(project_dir, home):
    full = os.path.normcase(os.path.realpath(project_dir))
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(full))[:40] or "project"
    tag = hashlib.sha256(full.encode("utf-8", "surrogateescape")).hexdigest()[:16]
    return os.path.join(home, SEAL_DIR, "%s-%s.json" % (name, tag))


def seal_path(project_dir, home):
    """The accepted copy's file for a project folder (uak.py seal_path works out the same name, mapping linked
    git worktrees back to the main repo so seal lookups agree with hooks)."""
    return _raw_seal_path(worktree_main_dir(project_dir), home)


def files_state(project_dir):
    """(set of rule ids the switch files have off, the lists of hooks.json, why hooks.json cannot be read or "")."""
    off = set()
    for row in read_switches(project_dir) or []:
        if row["known"] and not row["on"]:
            off.add(row["id"])
    lists, problem = read_custom(project_dir)
    return off, lists, problem


def read_seal(project_dir, home):
    """The accepted copy {"off": set, "lists": {...}}, or None when there is none. One that cannot be read counts as
    everything on and no list of its own (as the hook takes it)."""
    path = seal_path(project_dir, home)
    if not os.path.isfile(path):
        alt = _raw_seal_path(project_dir, home)
        if alt != path and os.path.isfile(alt):
            path = alt
    if not os.path.isfile(path):
        return None
    doc, _why = _read(path)
    if not isinstance(doc, dict):
        return {"off": set(), "lists": OrderedDict((key, []) for key in LIST_KEYS)}
    off = doc.get("off") if isinstance(doc.get("off"), list) else []
    return {"off": set(str(x) for x in off if isinstance(x, str)), "lists": lists_of(doc.get("lists"))}


def write_seal(project_dir, home, off, lists):
    base = worktree_main_dir(project_dir)
    doc = OrderedDict([("v", 1), ("project", base), ("t", time.strftime("%Y-%m-%dT%H:%M:%S")),
                       ("off", sorted(r for r in off if r in RULE_IDS)),
                       ("lists", OrderedDict((key, list(lists.get(key) or [])) for key in LIST_KEYS))])
    _write(_raw_seal_path(base, home), doc)


def accept(project_dir, home):
    """The rule files as they are now become the accepted copy."""
    off, lists, problem = files_state(project_dir)
    if problem:
        raise ValueError(problem.rstrip("."))
    write_seal(project_dir, home, off, lists)


def seal_missing(project_dir, home):
    """Keep an accepted copy when there is none yet and the project has rule files (the first time the owner sees
    them on the page, or right after setup). True when one was made."""
    if os.path.isfile(seal_path(project_dir, home)) or not os.path.isdir(rules_dir(project_dir)):
        return False
    try:
        accept(project_dir, home)
    except (OSError, ValueError):
        return False
    return True


def seal_switch(project_dir, home, rule_id, on):
    """The same click in the accepted copy (only this switch: what else differs stays for the owner to judge)."""
    seal = read_seal(project_dir, home)
    if seal is None:
        return accept(project_dir, home)
    (seal["off"].discard if on else seal["off"].add)(rule_id)
    write_seal(project_dir, home, seal["off"], seal["lists"])


def seal_entry(project_dir, home, key, entry, there):
    seal = read_seal(project_dir, home)
    if seal is None:
        return accept(project_dir, home)
    entries = [x for x in seal["lists"][key] if x != entry]
    seal["lists"][key] = entries + [entry] if there else entries
    write_seal(project_dir, home, seal["off"], seal["lists"])


def diff(project_dir, home):
    """What the files say that the accepted copy does not: [(words for the page, kind)], kind "looser" (it does NOT
    count until accepted) or "stricter" (it counts already). [] when they agree or there is no accepted copy."""
    seal = read_seal(project_dir, home)
    if seal is None:
        return []
    off, lists, problem = files_state(project_dir)
    out = []
    for rule_id in RULE_IDS:
        if rule_id in off and rule_id not in seal["off"]:
            out.append(("%s was switched off. It stays ON until you accept." % rule_name(rule_id), "looser"))
        elif rule_id in seal["off"] and rule_id not in off:
            out.append(("%s was switched on (you had it off). It is on." % rule_name(rule_id), "stricter"))
    if problem:
        out.append(("AgentKit/custom/%s cannot be read. Your accepted lists still hold." % CUSTOM_FILE, "looser"))
        return out
    for key in LIST_KEYS:
        for entry in seal["lists"][key]:
            if entry not in lists[key]:
                out.append(("%s was taken off the %s list. It still holds until you accept." % (
                    entry, LIST_LABELS[key]), "looser"))
        for entry in lists[key]:
            if entry not in seal["lists"][key]:
                out.append(("%s was added to the %s list. It holds." % (entry, LIST_LABELS[key]), "stricter"))
    return out


def undo(project_dir, home):
    """Put the rule files back to the accepted copy."""
    seal = read_seal(project_dir, home)
    if seal is None:
        return
    off, lists, problem = files_state(project_dir)
    changes = dict((r, r not in seal["off"]) for r in RULE_IDS if (r in off) != (r in seal["off"]))
    if changes:
        set_switches(project_dir, changes)
    if problem or any(lists[key] != seal["lists"][key] for key in LIST_KEYS):
        if problem:
            path = custom_path(project_dir)
            make_writable(path, project_dir)
            os.replace(path, path + ".unreadable")      # kept beside it: what was in it is the owner's to look at
        set_custom(project_dir, seal["lists"])
