"""Answers + detection -> the flat-ish facts dict that templates and conditions use (listed for users at the end of
AgentKit/custom/README.md)."""

import os
import re
import sys
import zlib
from collections import OrderedDict

from agentkit import CHECKED_ENGINE, DOCS_ENGINE, VERSION, detect, editorlink, util

GAME_MODES = OrderedDict([
    ("single", "Single-player"),
    ("multi", "Multiplayer (networked)"),
    ("single_online", "Single-player with online features (leaderboards, cloud saves, ...)"),
    ("local_coop", "Local co-op / split-screen (no netcode)"),
    ("undecided", "Undecided - keep it multiplayer-safe"),
])
TOPOLOGIES = OrderedDict([("listen", "Listen server (a player hosts)"), ("dedicated", "Dedicated server"),
                          ("both", "Both listen and dedicated")])
BACKENDS = OrderedDict([("none", "None / LAN / direct IP"), ("eos", "Epic Online Services"),
                        ("steam", "Steam"), ("custom", "Custom or other backend")])
LANGS = OrderedDict([("cpp", "C++ first"), ("hybrid", "C++ and Blueprints"), ("bp", "Blueprint only")])
# each label promises only what content/rules/agent-safety.md makes agents ask about at that level
AUTONOMY = OrderedDict([("ask", "Ask first - plan approval for multi-file work; agents confirm edits outside the task, "
                                "renames, .uproject/ini edits, packaging, editor/server launch, deletions"),
                        ("balanced", "Balanced - routine work is autonomous, risky steps need confirmation"),
                        ("autonomous", "Autonomous - only destructive/irreversible steps need confirmation")])
# 6.4: a new setup starts with strict delegation (the owner's decision); up to 6.3 it was flexible. A project keeps
# the answer it has saved, whichever it is.
DEFAULT_DELEGATION = "strict"
DELEGATION = OrderedDict([
    ("flexible", "Flexible - the Director does small single-domain work itself and delegates the rest"),
    ("strict", "Strict - the Director never changes project files; every change goes to a specialist named in "
               "the plan (routing table)"),
])
# 10.46: separate from delegation: controls whether the Director may create or spawn extra (ad-hoc) agents beyond
# the installed AgentKit specialists (for example adversarial reviewers, research helpers, or custom define_subagent).
DEFAULT_SPAWN_AGENTS = "ask"
SPAWN_AGENTS = OrderedDict([
    ("never", "Not allowed - only the installed AgentKit specialists may run; creating or spawning extra agents is "
              "blocked"),
    ("ask", "At user's request - ask you first before creating or spawning extra ad-hoc agents"),
    ("always", "Always (no approval) - the Director may create and spawn extra in-workspace subagents without asking "
               "(isolated branch/worktree clones still ask; all project rules and read-only walls still hold)"),
])
BRIDGE_ACTIVATION = OrderedDict([
    ("uproject", "Editor-only entry in the .uproject (default; keeps the plugin out of game targets)"),
    ("uplugin", "EnabledByDefault in the plugin's own .uplugin (no .uproject change; the plugin is listed for all "
                "targets, it adds nothing to packaged builds)"),
])
# Where AgentKit's own files live when the project is under team version control (answers["vcs_files"]):
# "local" keeps every file setup writes on this computer (never added, checked out or submitted; ignored through a
# local, unversioned ignore list; no shared project file such as the .uproject or a Default*.ini is changed), "shared"
# puts them in version control like any other project file (5.5 and earlier). A new setup defaults to local; a
# project set up before 5.6 keeps shared until the owner changes it.
VCS_FILES = OrderedDict([
    ("local", "On this computer only (recommended for teams: nothing to check out, submit or clash over; each "
              "person runs setup once; your AgentKit/custom/ notes and roles stay on this computer too)"),
    ("shared", "Shared through version control (you submit or commit them, so teammates get the same setup)"),
])
TEAM_VCS = ("perforce", "git", "plastic")
FEATURES = OrderedDict([
    ("gas", "Gameplay Ability System"), ("ai", "AI (Behavior Trees, StateTree, EQS, Mass)"),
    ("ui", "UI (UMG, CommonUI, MVVM)"), ("tech_art", "Tech art (materials, Niagara, animation, rendering)"),
    ("world", "World building (World Partition, PCG, levels, audio)"), ("enhanced_input", "Enhanced Input"),
    ("commonui", "CommonUI"), ("mass", "Mass Entity"), ("pcg", "PCG"), ("niagara", "Niagara"),
    ("metasounds", "MetaSounds"), ("statetree", "StateTree"),
    ("animation", "Animation (AnimBP, Motion Matching, Control Rig)"),
    ("game_features", "Game Features & Modular Gameplay"),
    ("localization", "Localization & String Tables"),
    ("sequencer", "Sequencer & Movie Render Graph"),
    ("xr", "XR / VR"), ("mobile", "Mobile"),
])


def default_port(project_name):
    """Stable per-project port so several editors can run side by side (8100-8899)."""
    return 8100 + (zlib.crc32(project_name.encode("utf-8")) % 800)


def link_port(det, link):
    """First-run port for `link`: the port the project's ini / MCP client configs already use for native MCP
    (editorlink.existing_port), so a later switch to native matches it too; AgentKitBridge keeps its per-project port,
    so it never takes over the native server's."""
    if link != "bridge":
        return editorlink.existing_port(det) or default_port(det.project.name)
    port = default_port(det.project.name)
    if det.engine is not None and det.engine.has_native_mcp and \
            editorlink.native_server_port(det.project.dir)[1] == port:
        port = 8100 + (port - 8100 + 1) % 800       # the per-project default is the native server's port: next one
    return port


def available_links(det):
    """Editor links the found engine supports for this project, best first (always ends with "none")."""
    engine = det.engine
    links = []
    if engine is not None and engine.has_native_mcp:
        links.append("native")
    if engine is not None and engine.has_python_plugin and det.project.kind == "game":
        links.append("bridge")
    return links + ["none"]


def default_link(det):
    """The editor link detection suggests: native MCP when the engine has it, else AgentKitBridge for a game, else
    none (also when the engine was not found)."""
    return available_links(det)[0]


def live_graph_plugin(det, answers):
    """True when the AgentKitGraph C++ editor plugin is written: asked for, the editor change consented to (its files
    and the .uproject entry are committed, so it is a team decision), a game project, and an engine was found."""
    return bool(answers.get("graph_plugin")) and bool(answers.get("editor_consent")) and \
        det.project.kind == "game" and det.engine is not None


def vcs_files(det, answers):
    """Where AgentKit's files live: "local" or "shared" under team version control (answers["vcs_files"]; not decided
    yet counts as shared, the behaviour before 5.6), "none" without version control."""
    if det.vcs not in TEAM_VCS:
        return "none"
    return "local" if answers.get("vcs_files") == "local" else "shared"


def live_link(det, answers):
    """The editor link agents actually get (facts editor.link, project.json editor.link): answers["editor_link"],
    except an AgentKitBridge that is not installed, which leaves them none. editorlink.outputs writes the plugin only
    with editor consent and only into a game project. The saved answer is kept, so a later run with consent turns the
    link on again."""
    link = answers.get("editor_link") or "none"
    if link == "bridge" and (not answers.get("editor_consent") or det.project.kind != "game"):
        return "none"
    return link


def version_pair(text):
    """(major, minor) of an engine version string such as "5.4" or "5.4.1", else (0, 0)."""
    m = re.match(r"\s*(\d+)\.(\d+)", text if isinstance(text, str) else "")
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def named_version(project):
    """(major, minor) the project names for its engine, used while that engine is not found: a launcher-style
    EngineAssociation such as "5.4", or a plugin's EngineVersion such as "5.4.0". (0, 0) when it names none (a source
    build's GUID, or an in-tree project)."""
    if project.kind == "game":
        return version_pair(project.association)
    return version_pair(project.descriptor.get("EngineVersion"))


def default_answers(det):
    """Answers suggested by detection (used when the user accepts defaults). The editor port is the native MCP port
    the project's ini / MCP client configs already use, else the per-project default."""
    link = default_link(det)
    return OrderedDict([
        ("agents", []),
        ("agent_scope", OrderedDict()),
        ("game_mode", det.net["mode"]),
        ("net_topology", det.net["topology"] or ("listen" if det.net["mode"] == "multi" else "")),
        ("net_backend", det.net["backend"]),
        ("lang", det.code["lang"]),
        ("features", list(det.features)),
        ("platforms", list(det.platforms)),
        ("autonomy", "balanced"),
        ("delegation", DEFAULT_DELEGATION),
        ("spawn_agents", DEFAULT_SPAWN_AGENTS),
        ("hooks", True),
        ("overlay", True),                  # 6.3: the always-on-top window that shows what the agents are doing
        ("bridge_activation", "uproject"),
        ("graph_plugin", None),             # None = not decided yet (wizard: yes for C++ projects, no for Blueprint-only)
        ("editor_link", link),
        ("editor_port", link_port(det, link)),
        ("editor_consent", None),          # None = not decided yet (wizard suggests Yes; --yes treats it as No)
        ("workspace", util.relposix(det.workspace, det.project.dir)),
        ("roles_enable", []),
        ("roles_disable", []),
        ("exclude_platform_folders", False),
        ("vcs_files", None),                # None = not decided yet (cli: local for a new setup, shared before 5.6)
    ])


def merge_answers(base, override):
    out = OrderedDict(base)
    for k, v in (override or {}).items():
        if v is not None:
            out[k] = v
    return out


# --------------------------------------------------------------------------- re-detection on re-runs

def detected_snapshot(det, previous=None):
    """What detection suggests for the answers re-runs may follow, saved as "detected" in AgentKit/project.json
    beside the answers (state.DETECTED_TYPES). platforms are only those the project names (never this machine's
    fallback, which differs between teammates). Without an engine nothing is known about the editor link, so the
    previous snapshot's link is kept."""
    snap = OrderedDict([
        ("lang", det.code["lang"]),
        ("features", list(det.features)),
        ("platforms", detect.declared_platforms(det.project)),
        ("editor_link", default_link(det)),
        ("engine_found", det.engine is not None),
    ])
    if det.engine is None and previous and previous.get("engine_found"):
        snap["editor_link"] = previous["editor_link"]
        snap["engine_found"] = True
    return snap


REDETECT_HOW = "re-run setup and choose \"Change project settings\", or set \"%s\" in an --answers file"


def _lang_text(value):
    return "%s (%s)" % (LANGS.get(value, value), value)


# platform names that mean the same platform: detect.platforms() falls back to "Win64" on Windows, while .uproject
# TargetPlatforms and Config/<Platform>/ folders say "Windows"
PLATFORM_ALIASES = {"Win64": "Windows", "Windows": "Win64"}


def _added_lists(answers, saved, snapshot, fresh, key, title, fixed, notes):
    """Lists (features, platforms) only grow: newly detected values are added, ones no longer detected are kept."""
    if key in fixed or saved.get(key) is None:
        return
    current = list(saved[key])
    base = snapshot[key] if snapshot is not None else current
    added = [v for v in fresh[key] if v not in base and v not in current and
             (key != "platforms" or PLATFORM_ALIASES.get(v) not in current)]
    if added:
        answers[key] = current + added
        notes.append("%s: newly detected %s, added%s. To remove %s, %s." % (
            title, ", ".join(added), " (with their specialists and rules)" if key == "features" else "",
            "them" if len(added) > 1 else "it", REDETECT_HOW % key))
    if snapshot is not None:
        gone = [v for v in snapshot[key] if v not in fresh[key] and v in current]
        if gone:
            notes.append("%s: %s no longer detected, kept (AgentKit never removes %s on its own). To remove %s, %s."
                         % (title, ", ".join(gone), "a specialist" if key == "features" else "a platform",
                            "them" if len(gone) > 1 else "it", REDETECT_HOW % key))


def redetect(answers, saved, snapshot, det, fixed=(), pending=None):
    """A re-run: let answers follow what changed in the project since they were saved.

    saved: the answers from AgentKit/project.json; snapshot: its "detected" (detected_snapshot() of that run), or
    None when an older AgentKit saved them. A saved value equal to the snapshot was the detected default and follows
    fresh detection; one that differs was chosen and is kept. Without a snapshot, only additive or contradictory
    changes are taken (a Blueprint-only project that now has C++, new features). Lists only grow. fixed: keys this
    run's --answers file or flags set (they win, so they are left alone). editor_port and workspace never change here.
    A detected editor link is not adopted while the saved one was set up with the user's consent and the engine
    still supports it (consent is never implied for the new link, so adopting it would remove a working link):
    the old link is kept and, when pending is a list, ("editor_link", new link) is appended to it so an interactive
    run can offer the switch.
    Returns (answers, notes): one note per change, saying what changed, what was done and how to change it."""
    out = OrderedDict(answers)
    notes = []
    fresh = detected_snapshot(det, snapshot)
    # code language
    if "lang" not in fixed and saved.get("lang") is not None:
        current, new = saved["lang"], fresh["lang"]
        if snapshot is not None:
            old = snapshot["lang"]
            if new != old and new != current:
                if current == old:
                    out["lang"] = new
                    notes.append("Code: detected %s -> %s; adopted, since the last setup used the detected value. "
                                 "To change it, %s." % (_lang_text(old), _lang_text(new), REDETECT_HOW % "lang"))
                else:
                    notes.append("Code: detected %s -> %s; kept your choice %s. To change it, %s." % (
                        _lang_text(old), _lang_text(new), _lang_text(current), REDETECT_HOW % "lang"))
        elif current == "bp" and (new != "bp" or det.targets):
            new = new if new != "bp" else "hybrid"
            out["lang"] = new
            notes.append("Code: %s -> %s; adopted, since the project now has C++ modules or targets. To change it, "
                         "%s." % (_lang_text(current), _lang_text(new), REDETECT_HOW % "lang"))
    _added_lists(out, saved, snapshot, fresh, "features", "Features", fixed, notes)
    _added_lists(out, saved, snapshot, fresh, "platforms", "Platforms", fixed, notes)
    # editor link: only an engine found now says anything about it, and only a snapshot tells a default from a choice
    if "editor_link" not in fixed and saved.get("editor_link") is not None and snapshot is not None and \
            det.engine is not None:
        current, old, new = saved["editor_link"], snapshot["editor_link"], fresh["editor_link"]
        if new != old and new != current:
            why = "the engine was not found at the last setup" if not snapshot["engine_found"] else "the engine changed"
            if current == old and current != "none" and "editor_consent" not in fixed and                     out.get("editor_consent") and current in available_links(det):
                # a working, consented link: switching needs consent for the new one, so keep it until it is given
                if pending is not None:
                    pending.append(("editor_link", new))
                notes.append("Editor link: detected %s -> %s (%s); kept %s, which you allowed AgentKit to set up and "
                             "which still works, since %s needs your consent first. To switch, re-run setup and "
                             "choose \"Change project settings\", or pass --editor-link %s --allow-editor-config."
                             % (old, new, why, current, new, new))
            elif current == old:
                out["editor_link"] = new
                consent = ""
                if new != "none" and "editor_consent" not in fixed:
                    if out.get("editor_consent"):
                        out["editor_consent"] = None    # given for the old link, never implied for the new one
                    consent = (" Enabling it in the .uproject, ini files or Plugins/ still needs your consent: re-run "
                               "setup and choose \"Change project settings\", or pass --allow-editor-config.")
                notes.append("Editor link: %s -> %s (%s); adopted, since the last setup used the detected value.%s "
                             "To change it, %s." % (old, new, why, consent, REDETECT_HOW % "editor_link"))
            else:
                notes.append("Editor link: detected %s -> %s (%s); kept your choice %s. To change it, %s." % (
                    old, new, why, current, REDETECT_HOW % "editor_link"))
    return out, notes


def _within(path, parent):
    c = os.path.normcase(os.path.normpath(os.path.abspath(path)))
    p = os.path.normcase(os.path.normpath(os.path.abspath(parent)))
    return c == p or c.startswith(p.rstrip(os.sep) + os.sep)


def workspace_ceilings(det):
    """Highest folders agents may be opened in: detected workspace / shared root, VCS root, in-tree engine root."""
    pdir = det.project.dir
    out = [pdir]
    engine_root = det.engine.root if det.engine is not None else ""
    for c in (det.workspace, getattr(det, "root_candidate", ""), det.vcs_root, engine_root):
        if c and _within(pdir, c) and c not in out and not detect.too_broad_root(c):
            out.append(c)
    return out


def _resolve_workspace(det, answers):
    """(absolute workspace, problem or None). Invalid values resolve to the project folder."""
    pdir = os.path.normpath(det.project.dir)
    rel = answers.get("workspace") or "."
    if not isinstance(rel, str):
        return pdir, "workspace %r is not a folder path" % (rel,)
    path = os.path.normpath(os.path.join(pdir, rel))
    if not _within(pdir, path):
        return pdir, "workspace %r (%s) is not the project folder or one of its parent folders" % (rel, path)
    if os.path.normcase(path) != os.path.normcase(pdir) and detect.too_broad_root(path):
        return pdir, "workspace %r (%s) is your home folder, a folder above it or a drive root" % (rel, path)
    ceilings = workspace_ceilings(det)
    if not any(_within(path, c) for c in ceilings):
        if len(ceilings) == 1:
            return pdir, "workspace %r (%s) is outside the project folder and no usable repository root was detected" % (
                rel, path)
        return pdir, "workspace %r (%s) is above the repository / engine root (%s)" % (
            rel, path, " or ".join(ceilings[1:]))
    if os.sep == "/" and "\\" in os.path.relpath(pdir, path):
        # every path AgentKit records is written with "/" and a backslash is read as "/" (Windows): below such a
        # workspace the project's files would land in another folder (Ga\me -> Ga/me). Rare, macOS and Linux only.
        return pdir, ("workspace %r (%s): a folder name between it and the project folder has a backslash, which "
                      "AgentKit cannot write in a file path (rename that folder to use the workspace)" % (rel, path))
    return path, None


def workspace_dir(det, answers):
    """Where agents are opened: answers["workspace"] relative to the project folder, but only the project folder or a
    parent no higher than the detected workspace / VCS root / in-tree engine root; anything else -> project folder."""
    return _resolve_workspace(det, answers)[0]


def workspace_problem(det, answers):
    """None, or a warning that answers["workspace"] was rejected (workspace_dir() then uses the project folder)."""
    problem = _resolve_workspace(det, answers)[1]
    if problem is None:
        return None
    text = "Ignoring %s; agents will be opened in the project folder %s instead." % (problem, det.project.dir)
    old, names = _legacy_workspace_files(det, answers)
    if names:
        text += (" An earlier setup wrote %s in %s, which AgentKit no longer manages: remove what it added there by "
                 "hand if no other project uses it (files it created, and its marked blocks/keys in your own files)."
                 % (", ".join(names), old))
    return text


def _legacy_workspace_files(det, answers):
    """(folder, top-level names) of what AgentKit/manifest.json says an earlier run wrote outside the project folder
    when that run used the now rejected workspace (e.g. a parent folder saved by a version without this check), or
    ('', [])."""
    rel = answers.get("workspace")
    try:
        data = util.load_json(os.path.join(det.project.dir, "AgentKit", "manifest.json"), None)
    except ValueError:
        return "", []
    if not isinstance(rel, str) or not isinstance(data, dict) or not isinstance(data.get("workspace"), str):
        return "", []
    pdir = os.path.normpath(det.project.dir)
    old = os.path.normpath(os.path.join(pdir, data["workspace"] or "."))
    if os.path.normcase(old) != os.path.normcase(os.path.normpath(os.path.join(pdir, rel or "."))) or \
            os.path.normcase(old) == os.path.normcase(pdir):
        return "", []
    names = []
    for e in data.get("entries") or []:
        path = e.get("path") if isinstance(e, dict) else None
        if not isinstance(path, str) or util.unsafe_rel_path(path) is not None:
            continue
        parts = path.replace("\\", "/").split("/")
        if ".." in parts or _within(os.path.join(old, *parts), pdir):     # project files are still managed
            continue
        name = parts[0] + ("/" if len(parts) > 1 else "")
        if name not in names:
            names.append(name)
    names.sort(key=lambda n: n.lower())
    if len(names) > 8:
        names = names[:8] + ["..."]
    return old, names


def build_facts(det, answers, agents_meta=None):
    """facts dict for templates. agents_meta: list of {id, name} of enabled adapters."""
    project = det.project
    engine = det.engine
    ws = workspace_dir(det, answers)
    rel = util.relposix(project.dir, ws)
    prefix = "" if rel == "." else rel.rstrip("/") + "/"
    mode = answers.get("game_mode") or "single"
    topology = answers.get("net_topology") or ""
    if mode != "multi":
        topology = ""
    lang = answers.get("lang") or "hybrid"
    link = live_link(det, answers)
    port = int(answers.get("editor_port") or default_port(project.name))
    features = list(answers.get("features") or [])
    major, minor = (engine.major, engine.minor) if engine else named_version(project)

    facts = OrderedDict()
    facts["generator"] = OrderedDict([("version", VERSION)])
    facts["project"] = OrderedDict([
        ("name", project.name), ("kind", project.kind), ("uproject", project.filename),
    ])
    facts["paths"] = OrderedDict([
        ("project", prefix),
        ("agentkit", prefix + "AgentKit/"),
        ("uak", prefix + "AgentKit/tools/uak"),
        ("uak_cmd", (prefix + "AgentKit/tools/uak.cmd").replace("/", "\\")),
        ("touched", prefix + "AgentKit/.local/touched.jsonl"),
    ])
    facts["engine"] = OrderedDict([
        ("version", engine.version if engine else "unknown"),
        ("major", major), ("minor", minor),
        ("kind", engine.kind if engine else "launcher"),
        ("label", ("UE %d.%d" % (major, minor)) if engine else "Unreal Engine"),
    ])
    facts["lang"] = lang
    facts["modules"] = project.modules()
    facts["targets"] = det.targets
    facts["targets_label"] = ", ".join("`%s` (%s)" % (t["name"], t["type"]) for t in det.targets)
    facts["game"] = OrderedDict([("mode", mode), ("mode_label", GAME_MODES.get(mode, mode))])
    facts["net"] = OrderedDict([
        ("topology", topology),
        ("backend", (answers.get("net_backend") or "none") if mode in ("multi", "single_online") else ""),
        ("iris", bool(det.code.get("iris"))),
        ("push_model", bool(det.code.get("push_model"))),
        ("repgraph", bool(det.code.get("repgraph"))),
    ])
    facts["features"] = features
    facts["vcs"] = det.vcs
    facts["editor"] = OrderedDict([
        ("link", link), ("port", port), ("url", "http://127.0.0.1:%d/mcp" % port),
    ])
    facts["autonomy"] = answers.get("autonomy") or "balanced"
    # delegation: "flexible" (the Director may do small single-domain work itself) or "strict" (the Director never
    # changes project files; every change goes to a specialist named in the plan)
    facts["delegation"] = answers.get("delegation") if answers.get("delegation") in DELEGATION else \
        DEFAULT_DELEGATION
    facts["spawn_agents"] = answers.get("spawn_agents") if answers.get("spawn_agents") in SPAWN_AGENTS else \
        DEFAULT_SPAWN_AGENTS
    # hooks: the user wants tool hooks (agent-safety enforcement, touched-files log) where an enabled agent has them;
    # generate.build narrows this to False when no enabled agent supports hooks
    facts["hooks"] = answers.get("hooks") is not False
    # hooks_wanted: the owner's setting as project.json holds it. It stays as it is when generate.build narrows
    # "hooks", so a text can tell "hooks are off in project.json" from "on, but no agent of this project has them"
    facts["hooks_wanted"] = facts["hooks"]
    # 6.3 overlay: the window that shows what the agents are doing (uak overlay). On: the session-start hook opens
    # it, Claude Code gets the background "activity" hook lines, and the texts ask for the status line (`uak now`).
    # status_who: what a specialist's footer adds to that command (adapters set it per role).
    facts["overlay"] = answers.get("overlay") is True
    facts.setdefault("status_who", "")
    facts.setdefault("housekeeper", False)
    # generate.build sets these: hooks_write (hook lines are written), and the text facts that say which agents
    # have hooks when not every enabled agent does (generate.hook_text_facts); hooks_missing: local mode, the agents
    # whose hook file is in version control and is left alone (localmode.LocalRun.local_facts)
    facts["hooks_write"] = False
    facts["hooks_hosts"] = ""
    facts["hooks_some"] = False
    facts["hooks_announce"] = False
    facts["hooks_scope"] = ""
    facts["hooks_none_label"] = ""
    facts["hooks_none_names"] = []
    facts["hooks_missing"] = []
    # hooks_missing_label: the enabled agents this kit has hook lines for that get none in this project (the names
    # behind hooks_missing; "" when there is none). hooks_runs: the hooks of some enabled agent see a specialist
    # start, so `uak touched --summary` can count the runs (Claude Code, Cursor, Copilot; not Gemini CLI or
    # Antigravity, which have no such event); hooks_runs_scope: "" when that holds for every enabled agent, else
    # " in <those agents>" (generate.hook_text_facts sets all three)
    facts["hooks_missing_label"] = ""
    # hooks_support_label: the enabled agents this kit has hook lines for, whether hooks are on or off ("" when none)
    facts["hooks_support_label"] = ""
    facts["hooks_runs"] = False
    facts["hooks_runs_scope"] = ""
    # who made an edit: hooks_who_partial (an agent with hooks does not tell them who made a call, next to one that
    # does), hooks_who_label (the agents that tell), hooks_who_careful (the sentence "with who made it" needs its
    # condition); generate.build sets them
    facts["hooks_who_partial"] = False
    facts["hooks_no_line_label"] = ""
    facts["hooks_line"] = False
    facts["hooks_who_label"] = ""
    facts["hooks_who_careful"] = False
    # the agents whose hook lines setup writes but cannot leave working in their settings file: the file cannot be
    # changed (not JSON, comments) or switches the hooks off (generate.unready_hooks; cli.Session sets these before
    # the texts are built, so such an agent counts as one without hooks everywhere). hooks_unready_label: their
    # names ("Gemini CLI and Antigravity"), "" when there is none
    facts["hooks_unready"] = []
    facts["hooks_unready_label"] = ""
    # Claude Code's hooks switched off in the user's own settings file on this computer: for the notes a run prints
    # only, never for a text setup writes (generate.unready_facts)
    facts["hooks_user_off"] = []
    # the Python setup runs with (the engine's when it has one, as AgentKit/.local/python.txt records): with local files
    # on Windows, Claude Code's hook lines start it directly (adapters.claude_hook_python)
    facts["hook_python"] = (engine.python() if engine is not None and engine.python() else "") or sys.executable or ""
    # vcs_files: "local" (AgentKit's files stay on this computer, see VCS_FILES), "shared" or "none"
    facts["vcs_files"] = vcs_files(det, answers)
    facts["vcs_local"] = facts["vcs_files"] == "local"
    # the root guide: the root AGENTS.md, or in local mode with the team's AGENTS.md in version control AgentKit's
    # own copy AgentKit/AGENTS.local.md (cli.Session sets these from what version control answered; generate.build
    # writes it, CLAUDE.md imports it, and claude_rule puts it in a .claude/rules/ file when CLAUDE.md is versioned)
    facts["root_guide"] = "AGENTS.md"
    facts["root_guide_local"] = False
    facts["claude_rule"] = False
    facts["claude_rule_guide"] = False
    # the root instruction files AgentKit itself writes, as the local-files line names them ("" when both are the team's)
    facts["kit_root_files"] = "`AGENTS.md`, `CLAUDE.md`, "
    # local mode: the list that names AgentKit's files one by one (its files in .claude/, .github/, ...: never the
    # folders, which may hold the team's own files), as the local-files line names it
    facts["kit_list"] = {"perforce": "`.agentkit.p4ignore`", "git": "`.git/info/exclude`",
                         "plastic": "`ignore.conf`"}.get(det.vcs, "AgentKit's ignore list")
    # where Claude Code's permission entries and hooks go: local mode keeps them in the personal settings.local.json
    facts["claude_settings"] = ".claude/settings.local.json" if facts["vcs_local"] else ".claude/settings.json"
    # with the .uproject in a subfolder of the folder agents are opened in: the copy of that file in the project
    # folder (Claude Code reads its settings only from the folder it is started in), else ""
    facts["claude_settings_project"] = prefix + facts["claude_settings"] if prefix else ""
    # local mode, that settings.local.json is in version control: AgentKit's deny list and hooks are not written there
    facts["claude_hooks_missing"] = False
    # why (CLAUDE.md says it), and claude_hooks_off: "" or the setting that switches Claude Code's hooks off
    facts["claude_hooks_why"] = "your `%s` is in version control, so setup left it as it is" % facts["claude_settings"]
    facts["claude_hooks_off"] = ""
    # the name of Epic's MCP proxy entry (or another entry at the editor's port) when .mcp.json already has one and
    # setup therefore writes no unreal-mcp entry there (generate.build sets it)
    facts["mcp_proxy"] = ""
    # what keeps a read-only role from the editor's MCP server under a name AgentKit did not write, per enabled agent
    # (generate.readonly_mcp_facts sets them)
    facts["mcp_walls_full"] = facts["mcp_walls_list"] = facts["mcp_walls_none"] = ""
    facts["mcp_walls_hooked"] = False
    # local mode: {the team's folder AGENTS.md in version control: AgentKit's local file for that folder's rules}
    facts["nested_local"] = OrderedDict()
    facts["bridge_activation"] = answers.get("bridge_activation") if answers.get("bridge_activation") in \
        BRIDGE_ACTIVATION else "uproject"
    if facts["vcs_local"]:
        facts["bridge_activation"] = "uplugin"      # local files never change the shared .uproject
    # graph_plugin: the AgentKitGraph C++ editor plugin is installed, so agents can read and write Blueprint graphs
    # (export/import of the editor's copy-paste text, positions, comment boxes, RPC flags) on any engine version
    facts["graph_plugin"] = live_graph_plugin(det, answers)
    facts["platforms"] = list(answers.get("platforms") or [])
    facts["agents"] = [a["id"] for a in (agents_meta or [])]
    facts["agent_list"] = list(agents_meta or [])

    # Derived booleans (bare condition words)
    facts["multiplayer"] = mode == "multi"
    facts["singleplayer"] = mode in ("single", "single_online", "local_coop", "undecided")
    facts["local_coop"] = mode == "local_coop"
    facts["sp_online"] = mode == "single_online"
    facts["undecided"] = mode == "undecided"
    facts["dedicated"] = topology in ("dedicated", "both")
    facts["listen"] = topology in ("listen", "both")
    facts["cpp"] = lang in ("cpp", "hybrid")
    facts["blueprints"] = lang in ("bp", "hybrid")
    facts["bp_only"] = lang == "bp"
    facts["native_mcp"] = link == "native"
    facts["bridge"] = link == "bridge"
    facts["editor_link"] = link != "none"
    facts["git"] = det.vcs == "git"
    facts["perforce"] = det.vcs == "perforce"
    facts["plastic"] = det.vcs == "plastic"
    facts["plugin_project"] = project.kind == "plugin"
    facts["source_engine"] = bool(engine and engine.kind == "source")
    # an installed build made with server targets is kind "source" (it builds Server targets) without being a source
    # build, and it may have no Client targets: the templates word those apart
    facts["installed_engine"] = bool(engine and engine.is_installed_build)
    facts["client_targets"] = bool(engine and engine.can_build("Client"))
    # the engine is newer than the newest one this kit was checked against (CHECKED_ENGINE): setup and doctor say so,
    # and templates may word version-specific lines with it
    facts["engine_newer"] = bool(engine) and (major, minor) > CHECKED_ENGINE
    # the engine is newer than DOCS_ENGINE too, the newest engine whose editor link the text describes (from Epic's
    # preview documentation): the agents are told that the "UE 5.9" lines they read may be wrong on their engine
    facts["engine_beyond"] = bool(engine) and (major, minor) > DOCS_ENGINE
    # Epic's MCP changed in UE 5.9 (Epic's 5.9 preview documentation): its server starts with the editor by default
    # (5.8: only when asked to), and its settings moved in Editor Preferences. mcp_autostart is about this project's
    # editor link, so it is on only when that link is Epic's MCP: a 5.9 project on the bridge or with no link must not
    # get the steps for Epic's server as if they were about its own link.
    facts["mcp_autostart"] = link == "native" and (major, minor) >= (5, 9)
    facts["mcp_prefs"] = "Editor Preferences > %s > Model Context Protocol" % (
        "Agentic Workflows" if (major, minor) >= (5, 9) else "General")
    # 7.1: Epic's MCP is the link, and setup did not turn it on: the owner gave no yes to editor changes (--yes
    # without --allow-editor-config, "No" in the questions), the project is a plugin, or no engine was found. The
    # texts then say that the plugins are not enabled yet and name the human's step (native_step, the words of
    # setup's own note), instead of "Unreal MCP is on" and "the editor serves on port N".
    # native_unsupported: Epic's MCP was chosen for an engine that does not have it (before 5.8).
    has_native = engine is not None and engine.has_native_mcp
    facts["native_unsupported"] = link == "native" and engine is not None and not engine.has_native_mcp
    facts["native_pending"] = (link == "native" and not facts["native_unsupported"] and
                               not (has_native and bool(answers.get("editor_consent")) and project.kind == "game"))
    facts["native_step"] = editorlink.native_step(facts) if facts["native_pending"] else ""
    facts["native_why_off"] = ("setup found no engine" if engine is None else
                               "a plugin project has no .uproject for setup to enable them in"
                               if project.kind != "game" else "setup was not allowed to change editor settings")
    # the tool that describes a toolset's tools: describe_toolset on 5.8, describe_toolsets (and describe_tools) on 5.9
    facts["mcp_describe"] = "describe_toolsets" if (major, minor) >= (5, 9) else "describe_toolset"
    facts["ue4"] = major == 4
    facts["ue5"] = major >= 5 or major == 0     # engine not found and no version named (a source build's GUID): UE5
    facts["autonomy_ask"] = facts["autonomy"] == "ask"
    facts["delegation_strict"] = facts["delegation"] == "strict"
    facts["spawn_agents_never"] = facts["spawn_agents"] == "never"
    facts["spawn_agents_ask"] = facts["spawn_agents"] == "ask"
    facts["spawn_agents_always"] = facts["spawn_agents"] == "always"
    facts["autonomy_autonomous"] = facts["autonomy"] == "autonomous"
    # other Unreal projects below a workspace that is this project's own folder (a plugin at its repository's root, a
    # host project under it): the root AGENTS.md then states whom it is for (see AGENTS.root.md)
    facts["other_projects_below"] = bool(prefix == "" and detect.projects_below(det, ws))

    # Centralized dynamic prose facts (computed once by generate.prompt_facts() before rendering)
    for key in ("hook_enforce_line", "hook_session_sign", "hook_unhooked_line", "hook_edit_log_line",
                "hook_unhooked_log_note", "hook_handoff_line", "vcs_check_cmd", "vcs_diff_cmd",
                "vcs_handover_line", "editor_link_status_line", "kit_doctor_readonly_mcp_line",
                "kit_doctor_touched_line"):
        facts[key] = ""

    # Filled by roster.select()
    facts["roles"] = []
    facts["skills"] = []
    facts["rules"] = []
    return facts
