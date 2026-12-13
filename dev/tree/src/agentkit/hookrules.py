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
import json
import os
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
MAX_ENTRY = 300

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
    doc["_how"] = ("Switch it in the UE AgentKit app (pick the project, More, Project rules) or change \"on\" here "
                   "to true or false. The rule's name is this file's name. Agents cannot change this file.")
    return json.dumps(doc, indent=2) + "\n"


def custom_file_text():
    """AgentKit/custom/hooks.json as setup writes it once: four empty lists."""
    doc = OrderedDict((key, []) for key in LIST_KEYS)
    doc["_how"] = ("Your own rules for agents in this project. Fill them in the UE AgentKit app (pick the project, "
                   "More, Project rules) or here. never_touch / ask_first: a folder or file from the project folder "
                   "(Content/Core), or a name with * (*.pem). never_run / ask_before_run: the words of a command "
                   "(git reset --hard). Agents cannot change this file.")
    return json.dumps(doc, indent=2) + "\n"


def _read(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f, object_pairs_hook=OrderedDict), ""
    except (OSError, IOError, ValueError) as exc:
        return None, str(exc)[:120]


def _write(path, doc):
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        os.makedirs(folder)
    tmp = "%s.tmp%d" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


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
    found = dict((n[:-5].lower(), n) for n in names)
    out = []
    for rule_id, enforces, keep in RULES:
        row = {"id": rule_id, "name": rule_name(rule_id), "on": True, "enforces": enforces, "keep_on": keep,
               "known": True, "problem": "", "path": os.path.join(folder, found.get(rule_id, rule_id + ".json"))}
        if rule_id in found:
            doc, why = _read(row["path"])
            if not isinstance(doc, dict):
                row["problem"] = "The file cannot be read (%s), so the rule is on." % (why or "it is not a JSON object")
            else:
                row["on"] = not is_off(doc.get("on"))
        out.append(row)
    for key in sorted(found):
        if key in RULE_IDS:
            continue
        path = os.path.join(folder, found[key])
        doc, _why = _read(path)
        doc = doc if isinstance(doc, dict) else {}
        out.append({"id": key, "name": rule_name(key), "on": not is_off(doc.get("on")),
                    "enforces": str(doc.get("enforces") or "This app does not know this rule (it may be from a "
                                                           "newer AgentKit)."),
                    "keep_on": str(doc.get("keep_on") or ""), "known": False, "problem": "", "path": path})
    return out


def set_switch(project_dir, rule_id, on):
    """Write "on" into the rule's file, keeping what else it holds (a new file gets the rule's own words)."""
    path = os.path.join(rules_dir(project_dir), rule_id + ".json")
    doc, _why = _read(path) if os.path.isfile(path) else (None, "")
    if not isinstance(doc, dict):
        doc = json.loads(rule_file_text(rule_id, on), object_pairs_hook=OrderedDict) if rule_id in RULE_IDS \
            else OrderedDict()
    doc["on"] = bool(on)
    _write(path, doc)


def read_custom(project_dir):
    """({list: [entries]}, problem) from AgentKit/custom/hooks.json; a missing file is four empty lists."""
    out = OrderedDict((key, []) for key in LIST_KEYS)
    path = custom_path(project_dir)
    if not os.path.isfile(path):
        return out, ""
    doc, why = _read(path)
    if not isinstance(doc, dict):
        return out, "AgentKit/custom/%s cannot be read (%s). None of its rules is in force." % (
            CUSTOM_FILE, why or "it is not a JSON object")
    for key in LIST_KEYS:
        value = doc.get(key)
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str) and item.strip() and item.strip() not in out[key]:
                    out[key].append(item.strip())
    return out, ""


def clean_entry(key, text):
    """(entry, "") or ("", why not) for a line typed on the page."""
    entry = " ".join(str(text).split()) if key in ("never_run", "ask_before_run") else str(text).strip()
    if key in ("never_touch", "ask_first"):
        entry = entry.strip("\"'").replace("\\", "/")
        while entry.startswith("./"):
            entry = entry[2:]
        if len(entry) > 1:
            entry = entry.rstrip("/") or entry
    if not entry:
        return "", "Type something first."
    if len(entry) > MAX_ENTRY or "\n" in entry:
        return "", "That is too long (%d characters at most, one line)." % MAX_ENTRY
    if key in ("never_touch", "ask_first") and entry in (".", "*", "**", "/", "*.*"):
        return "", "That would be every file of the project. Name a folder, a file or an ending (*.pem)."
    if key in ("never_run", "ask_before_run") and entry.strip("*? ") == "":
        return "", "That would be every command. Type the words of the command (git reset --hard)."
    return entry, ""


def _change_custom(project_dir, key, change):
    path = custom_path(project_dir)
    doc, why = _read(path) if os.path.isfile(path) else (None, "")
    if os.path.isfile(path) and not isinstance(doc, dict):
        raise ValueError("AgentKit/custom/%s cannot be read (%s). Put the file right (or delete it) first."
                         % (CUSTOM_FILE, why or "it is not a JSON object"))
    if not isinstance(doc, dict):
        doc = json.loads(custom_file_text(), object_pairs_hook=OrderedDict)
    entries = [x for x in doc.get(key, []) if isinstance(x, str)] if isinstance(doc.get(key), list) else []
    doc[key] = change(entries)
    _write(path, doc)


def add_custom(project_dir, key, entry):
    _change_custom(project_dir, key, lambda entries: entries if entry in entries else entries + [entry])


def remove_custom(project_dir, key, entry):
    _change_custom(project_dir, key, lambda entries: [x for x in entries if x.strip() != entry])
