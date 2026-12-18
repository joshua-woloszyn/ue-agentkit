"""Interactive questions (plain numbered prompts: works in cmd.exe, PowerShell, Terminal, Git Bash)."""

import os
import sys
from collections import OrderedDict

from agentkit import detect, editorlink, profile, state, util


class Prompter(object):
    """Reads answers from stdin; with interactive=False every question returns its default."""

    def __init__(self, console, interactive=True, stdin=None, terminal=None):
        self.console = console
        self.interactive = interactive
        self.stdin = stdin or sys.stdin
        # 7.1: whether a person can be asked at all (setup was started in a terminal). `interactive` is also false
        # with --yes; without a terminal setup says that it skips its questions, and an uninstall needs --yes
        self.terminal = bool(interactive) if terminal is None else bool(terminal)

    def _input(self, prompt):
        self.console.stream.write(prompt)
        self.console.stream.flush()
        line = self.stdin.readline()
        if not line:
            raise EOFError()
        return line.strip()

    def yesno(self, question, default=True):
        if not self.interactive:
            return default
        suffix = " [Y/n] " if default else " [y/N] "
        while True:
            ans = self._input(question + suffix).lower()
            if not ans:
                return default
            if ans in ("y", "yes"):
                return True
            if ans in ("n", "no"):
                return False

    def choice(self, question, options, default):
        """options: OrderedDict value -> label. Returns a value."""
        if not self.interactive:
            return default
        keys = list(options)
        self.console.say("")
        self.console.say(question)
        for i, k in enumerate(keys, 1):
            mark = "*" if k == default else " "
            self.console.say("  %s %d) %s" % (mark, i, options[k]))
        while True:
            ans = self._input("Choose 1-%d (Enter = *): " % len(keys))
            if not ans:
                return default
            if ans.isdigit() and 1 <= int(ans) <= len(keys):
                return keys[int(ans) - 1]
            if ans in options:
                return ans

    def multi(self, question, options, defaults):
        """Checklist, answered once. Returns list of values. Input: the numbers (or ids) wanted, separated by
        spaces/commas; 'a' all; 'n' none; Enter keeps the ticked defaults. Unreadable input is asked again."""
        if not self.interactive:
            return list(defaults)
        keys = list(options)
        self.console.say("")
        self.console.say(question)
        for i, k in enumerate(keys, 1):
            self.console.say("  [%s] %2d) %s" % ("x" if k in defaults else " ", i, options[k]))
        while True:
            ans = self._input("Type the numbers you want (e.g. 1 3 5), 'a' all, 'n' none, Enter = keep [x]: ")
            if not ans:
                return [k for k in keys if k in defaults]
            if ans.lower() in ("a", "all"):
                return list(keys)
            if ans.lower() in ("n", "none"):
                return []
            tokens = ans.replace(",", " ").split()
            picked, bad = set(), [] if tokens else [ans]
            for tok in tokens:
                if tok.isdigit() and 1 <= int(tok) <= len(keys):
                    picked.add(keys[int(tok) - 1])
                elif tok in options:
                    picked.add(tok)
                else:
                    bad.append(tok)
            if bad:
                self.console.say("  Not understood: %s. Use numbers from 1 to %d." % (", ".join(bad), len(keys)))
                continue
            return [k for k in keys if k in picked]

    def text(self, question, default=""):
        if not self.interactive:
            return default
        ans = self._input("%s [%s]: " % (question, default))
        return ans or default

    def number(self, question, default, low, high):
        """7.1: a whole number from `low` to `high`, asked again until it is one (Enter keeps `default`). A typo
        used to end setup with a Python error listing, and every answer given before was lost."""
        if not self.interactive:
            return default
        while True:
            ans = self._input("%s [%s]: " % (question, default))
            if not ans:
                return default
            if ans.isdigit() and len(ans) <= 9 and low <= int(ans) <= high:
                return int(ans)
            self.console.say("  Not understood: %s. Type a whole number from %d to %d, or press Enter to keep %s."
                             % (ans, low, high, default))


# --------------------------------------------------------------------------- question flows

def agent_options(registry, show_all=True):
    opts = OrderedDict()
    for a in registry.values():
        tag = {"A": "", "B": " (best effort)", "custom": " (custom)"}.get(a.get("tier", "B"), "")
        opts[a.id] = "%s%s  -  %s%s" % (a.name, tag, ", ".join(a.capabilities()),
                                        "  (%s)" % a.get("list_note") if a.get("list_note") else "")
    return opts


def ask_agents(prompter, registry, current):
    return prompter.multi("Which coding agents should this project support? (re-run setup any time to change)",
                          agent_options(registry), current)


def ask_game(prompter, answers, det):
    hint = ""
    if det.net.get("mode") == "multi" and det.net.get("reason"):
        hint = " (detected %s: suggesting multiplayer)" % det.net["reason"]
    mode = prompter.choice("What kind of game is this?%s" % hint, profile.GAME_MODES, answers.get("game_mode") or "single")
    answers["game_mode"] = mode
    if mode == "multi":
        answers["net_topology"] = prompter.choice("Server model?", profile.TOPOLOGIES,
                                                  answers.get("net_topology") or "listen")
        if answers["net_topology"] in ("dedicated", "both") and det.engine is not None and det.engine.kind != "source":
            prompter.console.warn("Dedicated server targets need a source-built engine; %s is an installed build. "
                                  "Agents will be told to build the server from source." % det.engine.version)
    if mode in ("multi", "single_online"):
        answers["net_backend"] = prompter.choice("Online backend?", profile.BACKENDS, answers.get("net_backend") or "none")
    return answers


VCS_NAMES = {"perforce": "Perforce", "git": "git", "plastic": "Plastic"}


def ask_vcs_files(prompter, answers, det):
    """Where AgentKit's files live, asked only under team version control (Perforce, git, Plastic)."""
    if det.vcs not in profile.TEAM_VCS:
        return answers
    name = VCS_NAMES.get(det.vcs, det.vcs)
    opts = OrderedDict([("local", profile.VCS_FILES["local"]),
                        ("shared", "Shared through %s (you %s them, so teammates get the same setup)" % (
                            name, "submit" if det.vcs == "perforce" else "check in" if det.vcs == "plastic"
                            else "commit"))])
    # 7.92, the owner: "even though during setup it says that local is recommended rather than shared agentkit
    # files, the default is still on shared". The suggested answer is the recommended one, local, also when the
    # project shares its files now (until 7.91 the project's own answer was suggested); the question says which
    # one it uses now
    now = answers.get("vcs_files") if answers.get("vcs_files") in opts else ""
    mixing = {"git": "a teammate's shared commit replaces local AgentKit files on the next pull",
              "perforce": "local and shared cannot be mixed in one depot"}.get(
                  det.vcs, "local and shared cannot be mixed in one repository")
    answers["vcs_files"] = prompter.choice(
        "Keep the AgentKit files on this computer only (recommended for teams: nothing to check out, submit or clash "
        "over), or share them through %s? Agree on one choice as a team: %s.%s" % (
            name, mixing, " (This project shares them now.)" if now == "shared" else ""), opts,
        "local" if prompter.interactive else (now or "local"))     # not asked (--yes): the project keeps its own
    return answers


def ask_editor(prompter, answers, det, port_follows_link=False):
    """port_follows_link (first run, no port given): the default port is re-derived for the chosen link before the
    consent question names it (see profile.link_port)."""
    engine = det.engine
    if engine is None:
        answers["editor_link"] = "none"
        return answers
    opts = OrderedDict()
    if engine.has_native_mcp:
        python = ("editor Python through its own tool, per Epic's 5.9 documentation"
                  if (engine.major, engine.minor) >= (5, 9) else "no editor Python or console tool known on 5.8")
        opts["native"] = ("Epic's native Unreal MCP (UE %d.%d): rich toolsets (actors, Blueprints, UMG, GAS, tests); "
                          "%s - recommended" % (engine.major, engine.minor, python))
    if engine.has_python_plugin and det.project.kind == "game":
        opts["bridge"] = "AgentKitBridge (small Python-only plugin in Plugins/, no compile): live Python + console" + (
            "" if engine.has_native_mcp else " - recommended")
    opts["none"] = "No live editor access (build/test/headless Python only)"
    default = answers.get("editor_link") if answers.get("editor_link") in opts else list(opts)[0]
    link = prompter.choice("How should agents talk to the running Unreal Editor?", opts, default)
    answers["editor_link"] = link
    if port_follows_link:
        answers["editor_port"] = profile.link_port(det, link)
    local = profile.vcs_files(det, answers) == "local"
    if link == "bridge" and not local:          # local mode always uses the plugin's own .uplugin
        answers["bridge_activation"] = prompter.choice(
            "How should the AgentKitBridge plugin be turned on?", profile.BRIDGE_ACTIVATION,
            answers.get("bridge_activation") if answers.get("bridge_activation") in profile.BRIDGE_ACTIVATION
            else "uproject")
    if det.project.kind == "game":
        lang = answers.get("lang") or det.code.get("lang") or "hybrid"
        current = answers.get("graph_plugin")
        default = (lang != "bp") if current is None else bool(current)
        answers["graph_plugin"] = prompter.yesno(
            "Install the AgentKitGraph C++ editor plugin so agents can read and write Blueprint graphs (layout, "
            "comment boxes, pins, RPC flags) on this engine? It is compiled with your project by `uak build`, so a "
            "C++ toolchain is needed%s" % ("; this project is Blueprint-only, so that is new for it" if lang == "bp"
                                            else ""), default)
    question = consent_question(answers, det)
    if question is None:
        return answers
    answers["editor_consent"] = prompter.yesno(question, consent_default(answers, prompter.interactive))
    return answers


def consent_question(answers, det):
    """The editor-config consent question for answers["editor_link"], or None when that link edits nothing."""
    link = answers.get("editor_link")
    local = profile.vcs_files(det, answers) == "local"
    if link == "native" and local:
        question = ("Turn on the 'Unreal MCP' plugin and matching toolsets (editor only) on this computer through "
                    "AgentKit's own local plugin, Plugins/AgentKitMCP, and set MCP port %d in %s? (%s and the Default "
                    "ini files are not changed; undone by uninstall. No = you enable them yourself in Edit > Plugins)"
                    % (answers["editor_port"], editorlink.NATIVE_LOCAL_INI, det.project.filename))
    elif link == "native":
        # the plugin entries and the port are committed (teammates' servers use the port the committed client configs
        # name); auto-start stays each user's own Editor Preference, which setup never writes
        question = ("Enable the 'Unreal MCP' plugin and matching toolsets (editor only) in %s and set MCP port %d in "
                    "%s, both committed for the whole team? (backed up first; undone by uninstall. No = you enable "
                    "them yourself in Edit > Plugins)" % (det.project.filename, answers["editor_port"],
                                                          editorlink.NATIVE_INI))
    elif link == "bridge" and (local or (answers.get("bridge_activation") or "uproject") == "uplugin"):
        question = ("Install the AgentKitBridge plugin into Plugins/AgentKitBridge, turned on by its own .uplugin "
                    "(EnabledByDefault; %s is not changed)? (undone by uninstall. No = the plugin is not installed "
                    "and agents get no live editor link)" % det.project.filename)
    elif link == "bridge":
        question = ("Install the AgentKitBridge plugin into Plugins/AgentKitBridge and enable it for the editor only "
                    "in %s? (backed up first; undone by uninstall. No = the plugin is not installed and agents get no "
                    "live editor link)" % det.project.filename)
    else:
        question = None
    if answers.get("graph_plugin") and det.project.kind == "game":
        if local:
            graph = ("install the AgentKitGraph C++ plugin into Plugins/AgentKitGraph, turned on by its own .uplugin "
                     "(compiled by uak build; undone by uninstall)")
        else:
            graph = ("install the AgentKitGraph C++ plugin into Plugins/AgentKitGraph and enable it for the editor "
                     "only in %s (compiled by uak build; undone by uninstall)" % det.project.filename)
        if question is None:
            question = "Also %s? (No = the plugin is not installed)" % graph
        else:
            question = question.rstrip(")") + ", and also %s)" % graph
    return question


def offer_link_switch(prompter, answers, det, new):
    """Re-run whose engine now suggests editor link `new` while the saved, consented link was kept (see
    profile.redetect): offer the switch, then ask consent for the new link. No to either keeps the old link."""
    old = answers.get("editor_link")
    if not prompter.yesno("The engine now supports a different editor link: switch from %s to %s? (No = keep %s, which "
                          "keeps working)" % (old, new, old), True):
        return answers
    trial = OrderedDict(answers)
    trial["editor_link"] = new
    trial["editor_consent"] = None          # given for the old link, never implied for the new one
    question = consent_question(trial, det)
    if question is not None and not prompter.yesno(question, consent_default(trial, prompter.interactive)):
        prompter.console.say("  Keeping %s: %s is only switched on together with its setup." % (old, new))
        return answers
    trial["editor_consent"] = True if question is not None else answers.get("editor_consent")
    answers.clear()
    answers.update(trial)
    return answers


def offer_antigravity(prompter, answers):
    """Re-run of a project whose agent list has Gemini CLI on a computer with Antigravity and no `gemini` command
    (adapters.gemini_not_here): offer to add Antigravity, then to take Gemini CLI out. No to both keeps the list."""
    if not prompter.yesno("Gemini CLI is in this project's agent list, but this computer has no `gemini` command and "
                          "has Antigravity. Add Antigravity to the agents? (It gets nothing from Gemini CLI's files.)",
                          True):
        return answers
    agents = list(answers.get("agents") or [])
    agents.append("antigravity")
    if prompter.yesno("Take Gemini CLI out of the agents? (Answer no if a teammate uses Gemini CLI with this "
                      "project.)", False):
        agents.remove("gemini")
    answers["agents"] = agents
    return answers


def consent_default(answers, interactive):
    """Default for the editor-config question. Interactive and not decided before (None/missing): Yes, since every
    change is backed up and undone by uninstall. A saved decision is kept. Non-interactive runs (--yes) never edit
    engine/project files without an explicit --allow-editor-config, which sets True before we get here."""
    consent = answers.get("editor_consent")
    if consent is None:
        return bool(interactive)
    return bool(consent)


def ask_readonly_mcp(prompter, answers, det):
    """6.1: asked only when the project's MCP files hold servers other than the editor's: which of them the read-only
    roles (code reviewer, Kit Doctor) may use to read. Default: the saved list, else none. Never the editor's server
    (setup refuses it whatever is typed)."""
    try:
        servers = editorlink.readonly_mcp_candidates(det, answers)
    except Exception:           # never let this question stop a setup run
        servers = []
    if not prompter.interactive or not servers:
        return
    current = [n for n in (answers.get("readonly_mcp") or []) if isinstance(n, str)]
    prompter.console.say("")
    prompter.console.say("The code reviewer and the Kit Doctor only read. Your project's MCP files also list these "
                         "servers: %s." % ", ".join(servers))
    picked = editorlink.parse_readonly_mcp(prompter.text(
        "Which of them may they use to read? Names separated by commas, or none", ", ".join(current) or "none"))
    if picked:
        answers["readonly_mcp"] = picked
    else:
        answers.pop("readonly_mcp", None)


def ask_workspace(prompter, answers, det, set_up_in=None):
    """Ask where agents are opened when a shared root (repo / engine tree) differs from the project folder.
    Sets answers["workspace"] relative to the project folder. Non-interactive: keeps the default. set_up_in: the
    workspace this project's AgentKit/manifest.json was written for (None before the first setup)."""
    pdir = os.path.normpath(det.project.dir)
    root = getattr(det, "root_candidate", "") or (det.workspace if det.workspace != pdir else "")
    root = os.path.normpath(root) if root else ""
    if not root or os.path.normcase(root) == os.path.normcase(pdir):
        return answers
    others = list(getattr(det, "other_projects", []) or [])
    taken = list(getattr(det, "root_setups", []) or [])
    in_engine = det.engine is not None and os.path.normcase(root) == os.path.normcase(os.path.normpath(det.engine.root))
    if taken:
        # known before asking: choosing it would stop at apply (exit 4) and the answers would be lost
        risk = "; %s already open%s agents there, so choosing it stops setup unless you pass --force" % (
            ", ".join(names[0] for _d, names in taken), " their" if len(taken) > 1 else "s its")
    elif others:
        plugins = [os.path.basename(o) for o in others if o.lower().endswith(".uplugin")]     # a plugin at the root
        risk = ("; %d other Unreal project(s) live there%s: agents opened in their folders would also load this "
                "project's guide, and they could not open their agents there too" % (
                    len(others), " (%s, a plugin project in that folder)" % ", ".join(plugins) if plugins else ""))
    elif not getattr(det, "others_complete", True):
        risk = ("; too large to check for other Unreal projects, which could not open their agents there too (needs "
                "--force)")
    else:
        risk = ""
    opts = OrderedDict()
    opts[root] = "%s %s - agents also see code outside the project%s" % (
        "Engine tree root" if in_engine else "Repository root", root, risk)
    above = detect.ancestor_setups(det, pdir)
    if taken and set_up_in and os.path.normcase(os.path.normpath(set_up_in)) == os.path.normcase(root):
        # shared through an earlier --force: the blocks there are this project's as much as the other one's
        others_named = ", ".join(names[0].rsplit(".", 1)[0] for _d, names in taken)
        opts[pdir] = ("Project folder %s - moves this project's agent files out of %s, which removes the AGENTS.md/"
                      "CLAUDE.md blocks %s's agents also read there: re-run %s setup afterwards" % (
                          pdir, root, others_named, "their" if len(taken) > 1 else "its"))
    elif above:
        # opening agents here does not hide the other project's guide in a parent folder: say what will happen
        opts[pdir] = ("Project folder %s - agents work on this project only, but still also load %s's guide (%s) from "
                      "%s until that project's setup is re-run with its own project folder as the workspace" % (
                          pdir, above[0][1][0].rsplit(".", 1)[0], ", ".join(detect.root_instruction_files(above[0][2]))
                          or "AGENTS.md", above[0][2]))
    else:
        opts[pdir] = ("Project folder %s - agents see only this project; the choice when the repo holds several "
                      "projects" % pdir)
    keys = dict((os.path.normcase(k), k) for k in opts)
    current = None
    if profile.workspace_problem(det, answers) is None:       # an invalid saved value falls back to the detected one
        saved = os.path.normpath(profile.workspace_dir(det, answers))
        current = keys.get(os.path.normcase(saved))
        if current is None:
            opts[saved] = "Keep the current workspace %s" % saved      # a custom folder from the advanced settings
            current = saved
    if current is None:
        current = keys.get(os.path.normcase(os.path.normpath(det.workspace)), pdir)
    pick = prompter.choice("Where will you open your coding agents? (repo root: wider context, one setup per repo; "
                           "project folder: this project only)", opts, current)
    answers["workspace"] = util.relposix(pick, pdir)
    return answers


def ask_advanced(prompter, answers, det, registry):
    answers["lang"] = prompter.choice("How is gameplay written?", profile.LANGS, answers.get("lang") or "hybrid")
    answers["features"] = prompter.multi("Which feature areas does the project use? (adds specialists/rules)",
                                         profile.FEATURES, answers.get("features") or [])
    answers["autonomy"] = prompter.choice("How autonomous should agents be?", profile.AUTONOMY,
                                          answers.get("autonomy") or "balanced")
    # 7.92, the owner: "it should always default to strict": the suggested answer is strict, also for a project that
    # is flexible now (until 7.91 its own answer was suggested); the question says when it is flexible now
    answers["delegation"] = prompter.choice(
        "How strictly must the Director delegate?%s" % (" (This project is flexible now.)" if
                                                        answers.get("delegation") == "flexible" else ""),
        profile.DELEGATION, profile.DEFAULT_DELEGATION if prompter.interactive or
        answers.get("delegation") not in profile.DELEGATION else answers["delegation"])
    answers["spawn_agents"] = prompter.choice(
        "May the Director create or spawn extra (ad-hoc) agents beyond the installed specialists?",
        profile.SPAWN_AGENTS, answers.get("spawn_agents") if answers.get("spawn_agents") in profile.SPAWN_AGENTS
        else profile.DEFAULT_SPAWN_AGENTS)
    answers["hooks"] = prompter.yesno(
        "Install tool hooks where the agent supports them? (they deny edits to binary assets, build products and "
        "AgentKit's generated files, ask before VCS submit/push/revert, and log every touched file for the "
        "report)", answers.get("hooks") is not False)
    answers["overlay"] = prompter.yesno(
        "Show the overlay window while agents work? (a small window that stays on top and says in plain words what "
        "the agents are doing and why; it opens with each session)", answers.get("overlay") is True)
    port = answers.get("editor_port")
    if not state.valid_port(port):
        port = profile.link_port(det, answers.get("editor_link"))
    answers["editor_port"] = prompter.number("Editor MCP port", int(port), 1, 65535)
    answers["exclude_platform_folders"] = prompter.yesno(
        "Hide console Platforms/ folders (NDA) from agents?", bool(answers.get("exclude_platform_folders")))
    ws = prompter.text("Workspace root agents are opened in (relative to the project folder)",
                       answers.get("workspace") or ".")
    problem = profile.workspace_problem(det, {"workspace": ws})
    if problem:
        prompter.console.warn(problem)
        ws = "."
    answers["workspace"] = ws
    scope = OrderedDict(answers.get("agent_scope") or {})
    if profile.vcs_files(det, answers) == "local":
        return answers          # every AgentKit file is already local: nothing to keep personal per agent
    for aid in answers.get("agents") or []:
        personal = prompter.yesno("Keep %s files personal (not committed)?" % registry[aid].name if aid in registry else aid,
                                  scope.get(aid) == "personal")
        scope[aid] = "personal" if personal else "shared"
    answers["agent_scope"] = scope
    return answers
