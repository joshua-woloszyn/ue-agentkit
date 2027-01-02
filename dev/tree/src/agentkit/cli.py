"""Entry point: first-run wizard, re-run menu, non-interactive flags."""

import argparse
import difflib
import json
import os
import shutil
import sys
import time
from collections import OrderedDict

from agentkit import VERSION, _content, adapters as adapters_mod, detect, doctor, generate, localmode, profile, util
from agentkit import editorlink, gui, roster as roster_mod, templating, vcs as vcs_mod, wizard
from agentkit import hookrules, projects
from agentkit.state import (ANSWER_TYPES, State, StateError, answers_file_problem, answers_file_unknown,
                            union_entries, valid_entry, valid_port, version_tuple)
from agentkit.vcs import RECONCILE_HOW, Perforce, git_exclude_file
from agentkit.writer import Action, Writer, entry_key, text_hook_lines, versioned_path

# exit codes: 0 ok, 1 declined/doctor failed, 2 no project, 3 state problem (7.1: also a file in AgentKit/custom/ or an
# answer that setup cannot use, and a run that needs the owner at a terminal), 4 workspace conflict, 5 apply failed

# 7.1: what the owner can repair in AgentKit/custom/ or in the answers; setup says it in plain words (content_problem)
CONTENT_ERRORS = (templating.TemplateError, roster_mod.ContentError)


def content_problem(exc):
    """A mistake in a file of AgentKit/custom/ (or in an answer) as a plain message: which file, which line when it
    is known, and what to do."""
    if isinstance(exc, templating.TemplateError):
        return ("A template mistake stops setup. %s. Correct that file (the template tags are explained at the end "
                "of AgentKit/custom/README.md), or move it out of AgentKit/custom/, then run setup again."
                % exc.plain())
    return str(exc)

TIER_A_DEFAULT = ["claude", "codex", "copilot", "cursor", "gemini", "antigravity"]

# editor_link "bridge" without its plugin (profile.live_link): agents get no editor link, and these notes say why
BRIDGE_NOT_GAME = ("AgentKitBridge needs a game project (.uproject); it was not installed, so agents were set up "
                   "without a live editor link.")
BRIDGE_NO_CONSENT = ("AgentKitBridge was NOT installed because editor changes were not allowed, so agents were set up "
                     "without a live editor link (build, test and headless Python only). To enable it later, re-run "
                     "AgentKit/agentkit.cmd (or AgentKit/agentkit), choose \"Change project settings\" and allow the "
                     "editor change, or run it with --editor-link bridge --allow-editor-config.")


# 7.1: the content paths whose override (AgentKit/custom/overrides/<path>) replaces a part of the kit that the safety
# hooks run from, or that starts setup: named on every run, and accepted by a person before setup uses a new or
# changed one (Session.check_safety_overrides)
PROTECTED_CONTENT = OrderedDict([
    ("runtime/uak.py", "the kit's program (written as AgentKit/tools/uak_main.py): every `uak` command and every "
                       "safety hook then runs from YOUR file, not the kit's"),
    ("runtime/uak_start.py", "the start file (written as AgentKit/tools/uak.py), which every `uak` call and every "
                             "safety hook goes through"),
    ("runtime/uak", "the launcher AgentKit/tools/uak, which every hook line runs"),
    ("runtime/uak.cmd", "the Windows launcher AgentKit/tools/uak.cmd, which the hook lines run on Windows"),
    ("runtime/overlay.py", "the overlay window (AgentKit/tools/overlay.py)"),
    ("instructions/agentkit.sh", "the setup launcher AgentKit/agentkit"),
    ("instructions/agentkit.cmd", "the setup launcher AgentKit/agentkit.cmd"),
])
ACCEPT_OPTION = "--accept-overrides"

NO_TERMINAL = ("No terminal: the questions are skipped and the saved or detected answers are used (give answers "
               "with options or --answers FILE).")
NO_TERMINAL_UNINSTALL = ("No terminal: setup cannot ask before it removes AgentKit, so nothing was changed. To "
                         "uninstall without the question, run it again with --yes added.")


def port_number(text):
    """--editor-port: a port number from 1 to 65535 (7.1)."""
    if not valid_port(str(text)):
        raise argparse.ArgumentTypeError("%r is not a port number from 1 to 65535" % text)
    return int(str(text).strip())


def parse_args(argv):
    p = argparse.ArgumentParser(prog="ue_agentkit_setup",
                                description="UE AgentKit %s: agent-agnostic agent scaffolding for Unreal projects." % VERSION)
    p.add_argument("--project", help="path to the .uproject/.uplugin or its folder (default: this file's folder)")
    p.add_argument("--engine", help="engine root to use instead of auto-detection")
    p.add_argument("--yes", "-y", action="store_true", help="accept detected/saved answers, no questions")
    p.add_argument("--agents", help="comma-separated agent ids to support (replaces the current list)")
    p.add_argument("--add-agent", action="append", default=[], help="add an agent id (repeatable)")
    p.add_argument("--remove-agent", action="append", default=[], help="remove an agent id (repeatable)")
    p.add_argument("--list-agents", action="store_true", help="list supported agents and exit")
    p.add_argument("--game-mode", choices=list(profile.GAME_MODES), help="single|multi|single_online|local_coop|undecided")
    p.add_argument("--editor-link", choices=["native", "bridge", "none"])
    p.add_argument("--editor-port", type=port_number, metavar="N",
                   help="the port the editor's MCP server uses (1-65535); kept for later runs, like the answer to "
                        "the setup question \"Editor MCP port\"")
    p.add_argument("--allow-editor-config", action="store_true",
                   help="allow enabling plugins in the .uproject / editing ini files without asking")
    p.add_argument("--bridge-activation", choices=list(profile.BRIDGE_ACTIVATION),
                   help="how the AgentKitBridge plugin is turned on: an editor-only .uproject entry (default) or "
                        "EnabledByDefault in its own .uplugin (no .uproject change)")
    p.add_argument("--delegation", choices=list(profile.DELEGATION),
                   help="strict (the default for a new setup): only specialists change project files; flexible: "
                        "the Director may do small work itself. A project keeps the one it has")
    p.add_argument("--spawn-agents", dest="spawn_agents", choices=list(profile.SPAWN_AGENTS),
                   help="whether the Director may create or spawn extra ad-hoc agents beyond the installed "
                        "specialists: never (not allowed), ask (at user's request, default), or always")
    graph = p.add_mutually_exclusive_group()
    graph.add_argument("--graph-plugin", dest="graph_plugin", action="store_true", default=None,
                       help="install the AgentKitGraph C++ editor plugin (Blueprint graph read/write for agents; "
                            "needs --allow-editor-config and a C++ toolchain)")
    graph.add_argument("--no-graph-plugin", dest="graph_plugin", action="store_false", help="do not install it")
    hooks = p.add_mutually_exclusive_group()
    hooks.add_argument("--hooks", dest="hooks", action="store_true", default=None,
                       help="install tool hooks for agents that support them (default)")
    hooks.add_argument("--no-hooks", dest="hooks", action="store_false", help="do not install tool hooks")
    overlay = p.add_mutually_exclusive_group()
    overlay.add_argument("--overlay", dest="overlay", action="store_true", default=None,
                         help="show the overlay window while agents work: what they do and why, in plain words "
                              "(default; kept for later runs)")
    overlay.add_argument("--no-overlay", dest="overlay", action="store_false", help="no overlay window")
    ro_mcp = p.add_mutually_exclusive_group()
    ro_mcp.add_argument("--readonly-mcp", dest="readonly_mcp", metavar="NAME[,NAME]",
                        help="MCP servers (their names in your project's MCP files, comma-separated) whose tools the "
                             "read-only roles (code reviewer, Kit Doctor) may use to read; never the editor's server; "
                             "kept for later runs")
    ro_mcp.add_argument("--no-readonly-mcp", dest="readonly_mcp", action="store_const", const="",
                        help="the read-only roles use no MCP server of their own again (the default)")
    ro_ed = p.add_mutually_exclusive_group()
    ro_ed.add_argument("--readonly-editor-mcp", dest="readonly_editor_mcp", action="store_true", default=None,
                       help="opt-in: let read-only roles (code reviewer, Kit Doctor) use the editor MCP server's "
                            "statically read-only tools only (meta discovery tools on native UE MCP, never call_tool; "
                            "read-only ue_* tools on AgentKitBridge) on agents with per-tool allowlists "
                            "(Claude Code, Copilot, Gemini CLI, Devin, Kiro); kept for later runs")
    ro_ed.add_argument("--no-readonly-editor-mcp", dest="readonly_editor_mcp", action="store_false",
                       help="turn off --readonly-editor-mcp (the default)")
    p.add_argument(ACCEPT_OPTION, action="store_true",
                   help="you looked at the files in AgentKit/custom/ that replace the kit's program, its hooks or a "
                        "read-only role (setup names them) and want them used. Without this option a run without "
                        "questions stops when it finds a new or changed one. For a person only: an AI agent must "
                        "not add it")
    p.add_argument("--answers", help="JSON file with answers to merge (for CI/teams)")
    p.add_argument("--dry-run", action="store_true", help="show what would change, write nothing")
    p.add_argument("--diff", action="store_true", help="show unified diffs of what would change, write nothing")
    p.add_argument("--doctor", action="store_true", help="check the setup's health")
    p.add_argument("--uninstall", action="store_true", help="remove everything AgentKit generated")
    p.add_argument("--overwrite", action="store_true",
                   help="overwrite generated files you modified (backed up), and put back AgentKit's ini values and "
                        "plugin entries you changed or turned off")
    p.add_argument("--force", action="store_true", help="allow running an older AgentKit over a newer setup")
    p.add_argument("--offline", action="store_true",
                   help="never call version-control tools (p4): write the files anyway and say how to reconcile them "
                        "later (also: UAK_OFFLINE=1)")
    p.add_argument("--vcs", choices=["perforce", "git", "plastic", "none"],
                   help="the version control in use, when it cannot be detected (offline runs without a .p4config)")
    p.add_argument("--vcs-files", choices=list(profile.VCS_FILES),
                   help="with Perforce, git or Plastic: keep AgentKit's files on this computer only (local, the default "
                        "for a new setup: never added, checked out or submitted) or share them through version "
                        "control (shared, the behaviour before 5.6)")
    p.add_argument("--removal-checked-in", action="store_true",
                   help="Plastic, switching to local files: you checked in the removal of AgentKit's files that step 1 "
                        "printed (the yes for a run without questions; an interactive run asks)")
    p.add_argument("--detect", action="store_true", help="print what was detected and exit")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("--gui", action="store_true",
                   help="ask the questions in a setup window (the default when the setup file is double-clicked on "
                        "Windows)")
    p.add_argument("--console", action="store_true",
                   help="ask the questions in the command window, not in a setup window")
    # 9.0: the UE AgentKit app (your Unreal projects, setup, and each project's overlay as a tab of one window)
    p.add_argument("--app", action="store_true", help="open the UE AgentKit app (projects, setup, overlay tabs)")
    p.add_argument("--open", dest="open_project", metavar="PROJECT_FOLDER", default=None,
                   help="with --app: open this project's overlay tab")
    p.add_argument("--minimized", action="store_true",
                   help="with --app: start the window minimized to the taskbar")
    p.add_argument("--launcher", default=None, help=argparse.SUPPRESS)     # the installed app's UE AgentKit.exe
    p.add_argument("--pipe-ui", dest="pipe_ui", action="store_true", help=argparse.SUPPRESS)    # setup for the app
    p.add_argument("--version", action="version", version="UE AgentKit " + VERSION)
    return p.parse_args(argv)


# --------------------------------------------------------------------------- locating the project

def start_dir(args, script_path):
    if args.project:
        path = os.path.abspath(args.project)
        return path if os.path.isdir(path) else os.path.dirname(path)
    if script_path:
        d = os.path.dirname(os.path.abspath(script_path))
        if os.path.basename(d).lower() == "setup" and os.path.basename(os.path.dirname(d)).lower() == "agentkit":
            return os.path.dirname(os.path.dirname(d))
        return d
    return os.getcwd()


def pick_project(args, script_path, prompter, console):
    base = start_dir(args, script_path)
    projects, problem = detect.find_projects(base)
    if problem == "uefn":
        console.say("This is a UEFN (Fortnite) project. UEFN uses Verse and its own tooling; AgentKit targets "
                    "Unreal Engine C++/Blueprint projects, so nothing was changed.")
        return None
    if not projects:
        console.say("No .uproject or .uplugin found in:\n  %s\nPut this file next to YourGame.uproject (or a plugin's "
                    ".uplugin) and run it again, or pass --project <path>." % base)
        return None
    if args.project and os.path.isfile(args.project):
        for p in projects:
            if os.path.normcase(p.path) == os.path.normcase(os.path.abspath(args.project)):
                return p
    if len(projects) == 1:
        return projects[0]
    # 7.1: the project an earlier setup in this folder was for (AgentKit/project.json names it) needs no question
    for p in projects:
        try:
            saved = util.load_json(os.path.join(p.dir, "AgentKit", "project.json"), None)
        except ValueError:
            saved = None
        name = (saved.get("project") or {}).get("name") if isinstance(saved, dict) and \
            isinstance(saved.get("project"), dict) else None
        if name == p.name and [q.name for q in projects if q.dir == p.dir].count(name) == 1:
            return p
    if not prompter.interactive:
        # 7.1: a run without questions took the first one by the alphabet without a word, and could set up the
        # wrong project
        console.say("Several projects were found in %s, and setup cannot ask which one (no terminal, or --yes):"
                    % base)
        for p in projects:
            console.say("  %s" % p.path)
        console.say("Run setup again with --project <one of these files>. Nothing was changed.")
        return None
    opts = OrderedDict((str(i), "%s (%s)" % (p.name, p.path)) for i, p in enumerate(projects))
    pick = prompter.choice("Several projects were found. Which one?", opts, "0")
    return projects[int(pick)]


# --------------------------------------------------------------------------- output

SYMBOL = {"create": "+", "update": "~", "delete": "-", "conflict": "!", "skip": "?", "unchanged": "="}


def show_plan(plan, console, verbose=False):
    counts = OrderedDict()
    for a in plan.actions:
        counts[a.op] = counts.get(a.op, 0) + 1
        if a.op == "unchanged" and not verbose:
            continue
        console.say("  %s %-60s %s" % (SYMBOL.get(a.op, " "), a.path, a.detail))
        if a.hint:
            for line in a.hint.splitlines():
                console.say("        " + line)
    console.say("")
    console.say("  " + ", ".join("%d %s" % (n, op) for op, n in counts.items()) if counts else "  nothing to do")
    for note in plan.notes:
        console.warn(note)


def show_diff(plan, writer, console):
    for a in plan.actions:
        if a.op not in ("create", "update", "delete"):
            continue
        old = util.decode(writer._read_bytes(a.path) or b"")[0]
        new = util.decode(a.data)[0] if a.data is not None else ""
        diff = difflib.unified_diff(util.norm_text(old).splitlines(), util.norm_text(new).splitlines(),
                                    "a/" + a.path, "b/" + a.path, lineterm="", n=2)
        for line in diff:
            console.say(line)


def git_exclude_paths(vcs_root):
    """The info/exclude file git reads for this repo (resolving .git files of worktrees/submodules), as a list.
    This is the only path outside the workspace AgentKit may edit."""
    path = git_exclude_file(vcs_root)
    return [path] if path else []


def machine_engine_root(text):
    """machine.json's engine_root, also in the other forms uak accepts there (uak.normalize_engine_root): quoted,
    with ~, or the root's Engine/ folder itself."""
    path = os.path.normpath(os.path.expanduser(text.strip().strip('"')))
    if (os.path.basename(path).lower() == "engine" and not os.path.isdir(os.path.join(path, "Engine"))
            and os.path.isdir(os.path.join(path, "Build"))):
        return os.path.dirname(path)
    return path


def describe(det, console):
    console.head("Detected")
    for k, v in det.summary().items():
        if isinstance(v, list):
            v = ", ".join(v) or "-"
        console.say("  %-20s %s" % (k, v))


# --------------------------------------------------------------------------- main flow

class Session(object):
    def __init__(self, args, console, prompter, script_path):
        self.args = args
        self.console = console
        self.prompter = prompter
        self.script_path = script_path
        self.project = None
        self.det = None
        self.state = None
        self.registry = None
        self._vcs = None
        self.port_follows_link = False
        self.detected = None            # profile.detected_snapshot(), saved with the answers
        self.redetected = []            # notes on answers that followed (or ignored) a changed detection
        self.pending_link = None        # editor link detection now suggests while a consented one was kept
        self.keep_saved_engine = False  # no engine found: machine.json keeps the one saved before (saved_engine)
        self.saved_vcs_files = None     # answers["vcs_files"] saved by the last setup (None: new, or before 5.6)
        self.request = ""               # a pending switch to local files (machine.json, saved by step 1)
        self.local_run = None           # localmode.LocalRun of a local-mode run
        self.local_facts = {}           # facts set from what version control answered (where the guide goes)
        self.local_notes = []           # local -> shared: what setup opened, and what to submit
        self.share_ans = None           # local -> shared: localmode.Answer for the files the local setup wrote
        self.share_writer = None        # local -> shared: the Writer, whose unversioned set is what local mode wrote
        self.hooks_missed = []          # [(agent id, path)] whose hook file local mode left alone
        # the agents whose hook lines this run cannot leave working in their settings file (generate.unready_hooks)
        self.hooks_unready = []
        self.enabled_ids = []           # the enabled agents of the last build()
        self.opened_now = set()         # project-relative paths this run opened in Perforce for an earlier run
        self.leftovers = []             # local mode's own entries this shared run removes (came_shared)
        self.first_run = False          # no AgentKit/project.json yet (initial_answers)
        self._ran_setup = None          # ran_setup(), worked out once
        self.texts_missing = False      # 7.1: an uninstall whose texts could not be built (build_for)
        self.guide_outside = ""         # 7.1: why the root AGENTS.md cannot be written (a link out of the workspace)
        self.stopped_before = False     # 7.1: the last setup run here was stopped part way (after_stopped_run)
        self.accepted_now = {}          # 7.1: {key: mark} of the safety overrides this run may use (project.json)

    def ran_setup(self):
        """The setup file this run was started from, when the texts that say to run setup again (or to hand it to
        teammates) must name it: it is not the project's own copy, AgentKit/setup/ue_agentkit_setup.cmd (which
        AgentKit/agentkit.cmd runs), and that copy differs from it. A run that changes nothing leaves that copy as it
        was: an older version right after an upgrade. "<file> next to <project file>" for one in the project folder,
        else its full path; "" when the project's copy is the same setup, or the file is not known."""
        if self._ran_setup is None:
            self._ran_setup = self._find_ran_setup()
        return self._ran_setup

    def _find_ran_setup(self):
        if not self.script_path or self.state is None or self.project is None:
            return ""
        path = os.path.abspath(self.script_path)
        own = os.path.abspath(os.path.join(self.state.dir, "setup", "ue_agentkit_setup.cmd"))
        if not os.path.isfile(path) or os.path.normcase(path) == os.path.normcase(own):
            return ""
        theirs = util.read_text(own) if os.path.isfile(own) else None
        if theirs is not None and util.norm_text(theirs) == util.norm_text(util.read_text(path) or ""):
            return ""
        if os.path.normcase(os.path.dirname(path)) == os.path.normcase(os.path.abspath(self.project.dir)):
            return "%s next to %s" % (os.path.basename(path), self.project.filename)
        return path

    def setup_name(self):
        """How a text that says to run setup again names it: "setup", or the setup file this run was started from
        when the project's own copy is another version (ran_setup)."""
        ran = self.ran_setup()
        return "the setup file you just ran (%s)" % ran if ran else "setup"

    def delegation_note(self, answers):
        """6.4, the new default: one note when this run's strict delegation is the default and nobody chose it (a
        new setup, or a project from before the setting existed), and one, once, when a project set up by 6.3 or
        older keeps its saved flexible delegation."""
        mode = answers.get("delegation")
        if getattr(self, "delegation_default", False) and mode == "strict":
            return ("Delegation: strict, the default for a new setup since 6.4. The Director plans, briefs and "
                    "checks, and changes no project file itself: every change, however small, goes to a specialist. "
                    "To let the Director do small work itself, run setup with --delegation flexible (or answer "
                    "\"Customize more\" in the questions).")
        if getattr(self, "delegation_saved", None) == "flexible" and mode == "flexible":
            try:
                before = (self.state.load_manifest() or {}).get("generator_version")
            except StateError:
                before = None
            if before and version_tuple(before) < version_tuple("6.4"):
                return ("Delegation stays flexible, as this project has it saved. New setups use strict since 6.4 "
                        "(the Director changes no project file itself). To switch this project, run setup with "
                        "--delegation strict.")
        return ""

    # -- answers ---------------------------------------------------------------------------------------------
    def answers_file(self):
        """The --answers file's object, or None without one."""
        if not self.args.answers:
            return None
        if not os.path.isfile(self.args.answers):
            # a wrong path must not run setup with the default answers as if the owner's answers were used
            raise StateError("--answers file %s was not found (no such file). Nothing was changed: check the path "
                             "and run setup again." % self.args.answers)
        try:
            extra = util.load_json(self.args.answers, None)
        except ValueError as exc:
            raise StateError("--answers file %s is not valid JSON: %s" % (self.args.answers, exc))
        if extra is None:
            raise StateError("--answers file %s could not be read. Nothing was changed." % self.args.answers)
        if not isinstance(extra, dict):
            raise StateError("--answers file %s must contain a JSON object" % self.args.answers)
        why = answers_file_problem(extra)
        if why:
            raise StateError("--answers file %s: %s. Nothing was changed." % (self.args.answers, why))
        unknown = answers_file_unknown(extra)
        if unknown:
            self.console.warn("--answers file %s: setup does not know the key(s) %s, so they change nothing. Check "
                              "the spelling. The keys are: %s."
                              % (self.args.answers, ", ".join("\"%s\"" % k for k in unknown), ", ".join(ANSWER_TYPES)))
        return extra

    def redetect(self, answers, saved, extra):
        """Re-run: answers that were only the detected default follow what changed in the project since (see
        profile.redetect); --answers and flags still win. Prints the changes (finish() repeats them under Notes)."""
        snapshot = self.state.load_detected()
        self.detected = profile.detected_snapshot(self.det, snapshot)
        self.state_warnings()
        fixed = set(k for k, v in (extra or {}).items() if v is not None)
        if self.args.editor_link:
            fixed.add("editor_link")
        if self.args.allow_editor_config:
            fixed.add("editor_consent")
        pending = []
        answers, self.redetected = profile.redetect(answers, saved, snapshot, self.det, fixed, pending)
        self.pending_link = dict(pending).get("editor_link")
        if self.redetected:
            self.console.head("Detected changes since the last setup")
            for note in self.redetected:
                self.console.say("  - " + note)
        return answers

    def initial_answers(self):
        defaults = profile.default_answers(self.det)
        try:
            saved = self.state.load_answers(force=self.args.force)
        except StateError as exc:
            if not self.args.uninstall:
                raise
            saved = self.unreadable_answers(exc)
        extra = self.answers_file()
        answers = profile.merge_answers(defaults, saved or {})
        self.port_follows_link = saved is None      # first run: the default port depends on the link finally chosen
        answers = self.after_stopped_run(answers, defaults, saved)
        self.detected = profile.detected_snapshot(self.det)
        if saved is not None and not self.args.uninstall:
            answers = self.redetect(answers, saved, extra)
        explicit_agents = set()
        if extra is not None:
            answers = profile.merge_answers(answers, extra)
            if isinstance(extra.get("agents"), list):
                explicit_agents.update(a for a in extra["agents"] if isinstance(a, str))
            if extra.get("editor_port") is not None:
                self.port_follows_link = False
        if not answers.get("agents") and saved is None:
            installed = [aid for aid, a in self.registry.items() if a.installed(self.det.workspace)]
            answers["agents"] = installed or list(TIER_A_DEFAULT)
        if self.args.agents is not None:
            parsed = [a.strip() for a in self.args.agents.split(",") if a.strip()]
            answers["agents"] = parsed
            explicit_agents.update(parsed)
        for a in self.args.add_agent:
            explicit_agents.add(a)
            if a not in answers["agents"]:
                answers["agents"].append(a)
        for a in self.args.remove_agent:
            if a in answers["agents"]:
                answers["agents"].remove(a)
        if self.args.game_mode:
            answers["game_mode"] = self.args.game_mode
        if self.args.editor_link:
            answers["editor_link"] = self.args.editor_link
        if self.args.editor_port is not None:
            answers["editor_port"] = self.args.editor_port      # 7.1: saved like the wizard's answer
            self.port_follows_link = False
        if self.args.allow_editor_config:
            answers["editor_consent"] = True
        if self.args.bridge_activation:
            answers["bridge_activation"] = self.args.bridge_activation
        if self.args.delegation:
            answers["delegation"] = self.args.delegation
        if self.args.spawn_agents:
            answers["spawn_agents"] = self.args.spawn_agents
        if self.args.hooks is not None:
            answers["hooks"] = bool(self.args.hooks)
        if self.args.graph_plugin is not None:
            answers["graph_plugin"] = bool(self.args.graph_plugin)
        if self.args.overlay is not None:
            answers["overlay"] = bool(self.args.overlay)
        if self.args.vcs_files:
            answers["vcs_files"] = self.args.vcs_files
        if self.args.readonly_mcp is not None:
            answers["readonly_mcp"] = editorlink.parse_readonly_mcp(self.args.readonly_mcp)
        if not answers.get("readonly_mcp"):
            answers.pop("readonly_mcp", None)       # none: project.json is then as it was without the option
        if self.args.readonly_editor_mcp is not None:
            answers["readonly_editor_mcp"] = bool(self.args.readonly_editor_mcp)
        if not answers.get("readonly_editor_mcp"):
            answers.pop("readonly_editor_mcp", None)  # off by default: project.json stays unchanged without the option
        self.saved_vcs_files = (saved or {}).get("vcs_files")
        self.first_run = saved is None
        # 6.4: where this run's delegation came from, for the note (delegation_note)
        chosen = self.args.delegation is not None or (extra or {}).get("delegation") is not None
        self.delegation_default = not chosen and (saved or {}).get("delegation") is None
        self.delegation_saved = None if chosen else (saved or {}).get("delegation")
        self.request = self.state.machine_value(localmode.REQUEST_KEY) if saved is not None else ""
        if self.args.uninstall or self.args.doctor:
            # uninstall and doctor follow the last applied setup (project.json); a pending request is dropped
            if self.args.uninstall and self.args.vcs_files and self.args.vcs_files != (self.saved_vcs_files or "shared"):
                self.console.warn("--vcs-files is not used by --uninstall: it follows the last setup (AgentKit's files "
                                  "%s)." % ("local" if self.saved_vcs_files == "local" else "shared"))
            answers["vcs_files"] = self.followed_vcs_files()
        elif not self.args.vcs_files and not (extra or {}).get("vcs_files") and self.request == "local":
            answers["vcs_files"] = "local"          # step 1 of a switch to local files is waiting (localmode)
        if answers.get("vcs_files") is None and self.det.vcs in profile.TEAM_VCS:
            if saved is None:
                answers["vcs_files"] = "local"          # a new setup keeps AgentKit's files on this computer
            else:
                # set up before the choice existed: keep sharing them until the owner says otherwise (saved as
                # "shared" by this run, so this line is printed once)
                answers["vcs_files"] = "shared"
                if not (self.args.uninstall or self.args.doctor):
                    self.console.say("AgentKit can now keep its files on this computer only (nothing to check out, "
                                     "submit or clash over; each teammate runs setup). This project keeps sharing them "
                                     "through %s: to change that, re-run setup and choose \"Change project settings\", "
                                     "or pass --vcs-files local." % wizard.VCS_NAMES.get(self.det.vcs, self.det.vcs))
        if self.port_follows_link:
            answers["editor_port"] = profile.link_port(self.det, answers.get("editor_link"))
        unknown = [a for a in answers["agents"] if a not in self.registry]
        if unknown:
            explicit_unknown = [a for a in unknown if a in explicit_agents]
            if explicit_unknown:
                raise StateError("unknown agent id(s): %s (see --list-agents). Nothing was changed."
                                 % ", ".join(explicit_unknown))
            self.console.warn("unknown agent id(s): %s (see --list-agents)" % ", ".join(unknown))
            answers["agents"] = [a for a in answers["agents"] if a in self.registry]
        return answers, saved is None

    STARTED_KEY = "run_started"

    def after_stopped_run(self, answers, defaults, saved):
        """7.1: the last setup run on this computer did not finish (Ctrl+C, an error, a full disk): it left its
        answers in AgentKit/.local/machine.json (mark_started), which a finished run takes out again. A stopped
        FIRST run saved no AgentKit/project.json yet, so this run would start from the defaults for a new setup
        (local files, the agents found on this computer) and trip over what the stopped run wrote; it goes on with
        that run's answers instead (this run's options still win). After a stopped later run the saved answers
        are used as always, and one line says so."""
        started = self.state.machine_data().get(self.STARTED_KEY)
        if not isinstance(started, dict) or self.args.uninstall or self.args.doctor:
            return answers
        self.stopped_before = True
        theirs = started.get("answers")
        usable = isinstance(theirs, dict) and answers_file_problem(theirs) is None and \
            os.path.isfile(self.state.manifest_json)
        if saved is None and usable:
            answers = profile.merge_answers(defaults, theirs)
            self.port_follows_link = False
            files = theirs.get("vcs_files")
            self.console.head("The last setup run did not finish")
            self.console.say("  It was stopped part way (some files are written, AgentKit/project.json is not). This "
                             "run goes on with its answers%s and finishes the job; options you give now still win."
                             % (" (AgentKit's files: %s)" % ("on this computer only" if files == "local" else
                                                           "shared through version control")
                                if files in ("local", "shared") and self.det.vcs in profile.TEAM_VCS else ""))
        elif saved is not None:
            self.console.head("The last setup run did not finish")
            self.console.say("  It was stopped part way. This run uses the answers saved before it and puts every "
                             "file right; if you gave that run options (for example --add-agent), give them again.")
        return answers

    def mark_started(self, answers, files):
        """Before the files are written: this run's answers go into AgentKit/.local/machine.json, where the next run
        finds them if this one is stopped (after_stopped_run). save_machine() at the end of a run that finished
        writes the file anew, without them."""
        try:
            self.state.update_machine({self.STARTED_KEY: OrderedDict([
                ("version", VERSION), ("first", bool(self.first_run)), ("vcs_files", files), ("answers", answers)])})
        except (IOError, OSError, ValueError):
            pass

    def open_after_stop(self, plan, workspace):
        """7.1, shared files in Perforce, the run after a stopped one: files the stopped run wrote are as this run
        wants them, so the Writer leaves them alone, and the one it was writing when it stopped was never opened.
        One `p4 fstat` (it opens nothing) names the files that are neither in the depot nor opened; each is
        opened for add, as the Writer does for a file it creates."""
        vcs = self._vcs
        if not self.stopped_before or vcs is None or vcs.offline or self.det.vcs != "perforce":
            return
        created = set(a.path for a in plan.actions if a.op == "create")
        rels = []
        for e in plan.entries:
            rel = e.get("path")
            if (e.get("kind") == "file" or e.get("created_file")) and rel not in rels and rel not in created and \
                    versioned_path(rel) and not os.path.isabs(rel) and \
                    os.path.isfile(os.path.join(workspace, *rel.split("/"))):
                rels.append(rel)
        for full in (self.state.project_json, self.state.manifest_json):
            try:
                rel = util.relposix(full, workspace)
            except ValueError:
                continue
            if rel not in rels and os.path.isfile(full):
                rels.append(rel)
        states, _why = vcs_mod.p4_states(workspace, rels, start=self.project.dir)
        if states is None:
            return
        opened = 0
        for rel in rels:
            if rel in states:
                continue
            full = os.path.join(workspace, *rel.split("/"))
            if not util.IS_WINDOWS and os.path.basename(full) in ("uak", "agentkit"):
                ok = vcs._p4(full, "add", "-t", "text+x")
            else:
                ok = vcs._p4(full, "add")
            opened += 1 if ok else 0
        if opened:
            self.console.say("Perforce: opened %d file(s) for add that the stopped setup run had written without "
                             "opening them." % opened)

    def unreadable_answers(self, exc):
        """7.1, --uninstall with an AgentKit/project.json that cannot be used (damaged, or an answer in it that is
        none of the choices): the uninstall goes on, by AgentKit/manifest.json (what AgentKit wrote, and for which
        folder) and this computer's record of where AgentKit's files are. Without that record under team version
        control it takes the careful way: local files, which never opens, deletes or changes a file that is in
        version control (such files are then named and left)."""
        self.console.warn("AgentKit/project.json cannot be used: %s" % str(exc).splitlines()[0])
        self.console.say("  The uninstall goes on without it: AgentKit/manifest.json lists what AgentKit wrote.")
        saved = OrderedDict()
        rel = self.state.manifest_workspace()       # a damaged manifest.json still stops here, with its own message
        if rel is not None:
            saved["workspace"] = rel
        files = self.state.machine_value("applied_vcs_files")
        if files not in ("local", "shared") and self.det.vcs in profile.TEAM_VCS:
            files = "local"
            self.console.say("  It cannot tell whether AgentKit's files were shared through version control, so it "
                             "changes no file that is in version control: it names those and leaves them to you.")
        if files in ("local", "shared"):
            saved["vcs_files"] = files
        return saved

    def quick_wizard(self, answers):
        p = self.prompter
        answers["agents"] = wizard.ask_agents(p, self.registry, answers["agents"])
        wizard.ask_game(p, answers, self.det)
        wizard.ask_vcs_files(p, answers, self.det)
        wizard.ask_editor(p, answers, self.det, self.port_follows_link)
        wizard.ask_workspace(p, answers, self.det, self.manifest_root())
        wizard.ask_readonly_mcp(p, answers, self.det)
        if p.yesno("Customize more (features, autonomy, workspace root, ports, personal vs shared)?", False):
            wizard.ask_advanced(p, answers, self.det, self.registry)
        return answers

    def rerun_menu(self, answers):
        c = self.console
        c.head("AgentKit is already set up for %s" % self.project.name)
        names = [self.registry[a].name for a in answers.get("agents", []) if a in self.registry]
        c.say("  agents: %s" % (", ".join(names) or "none"))
        link = answers.get("editor_link")
        if profile.live_link(self.det, answers) != (link or "none"):
            link = "%s (not installed)" % link
        c.say("  game: %s, editor link: %s" % (answers.get("game_mode"), link))
        c.say("  code: %s, features: %s" % (profile.LANGS.get(answers.get("lang"), answers.get("lang")),
                                             ", ".join(answers.get("features") or []) or "none"))
        c.say("  autonomy: %s, delegation: %s, spawn agents: %s, hooks: %s, graph plugin: %s, overlay window: %s" % (
            answers.get("autonomy") or "balanced", answers.get("delegation") or profile.DEFAULT_DELEGATION,
            answers.get("spawn_agents") or profile.DEFAULT_SPAWN_AGENTS,
            "on" if answers.get("hooks") is not False else "off", "yes" if answers.get("graph_plugin") else "no",
            "on" if answers.get("overlay") is True else "off"))
        if answers.get("readonly_mcp"):
            c.say("  MCP servers the read-only roles may use to read: %s" % ", ".join(answers["readonly_mcp"]))
        if answers.get("readonly_editor_mcp"):
            c.say("  read-only roles editor MCP: on (statically read-only tools only; native call_tool stays denied)")
        files = profile.vcs_files(self.det, answers)
        if files != "none":
            name = wizard.VCS_NAMES.get(self.det.vcs, self.det.vcs)
            if files == "local" and self.saved_vcs_files != "local" and self.request == "local":
                c.say("  AgentKit files: shared through %s; switching to this computer only is waiting for them to "
                      "leave %s (step 1)" % (name, name))
            else:
                c.say("  AgentKit files: %s" % ("on this computer only (local)" if files == "local" else
                                                "shared through %s" % name))
        opts = OrderedDict([
            ("agents", "Change which agents are supported"),
            ("settings", "Change project settings (game type, local or shared files, features, editor link, autonomy, "
                         "delegation, hooks, ...)"),
            ("regen", "Regenerate (apply AgentKit updates and your AgentKit/custom edits)"),
            ("doctor", "Doctor (health check)"),
            ("uninstall", "Uninstall (remove everything AgentKit generated)"),
            ("quit", "Quit"),
        ])
        pick = self.prompter.choice("What would you like to do?", opts, "regen")
        if pick in ("agents", "regen") and self.pending_link:
            old = answers.get("editor_link")
            wizard.offer_link_switch(self.prompter, answers, self.det, self.pending_link)
            if answers.get("editor_link") != old:
                self.redetected = [n for n in self.redetected if not n.startswith("Editor link:")] + [
                    "Editor link: %s -> %s; switched with your consent." % (old, answers["editor_link"])]
        if pick in ("agents", "regen", "settings") and self.gemini_note(answers):
            wizard.offer_antigravity(self.prompter, answers)
        if pick == "agents":
            answers["agents"] = wizard.ask_agents(self.prompter, self.registry, answers["agents"])
        elif pick == "settings":
            wizard.ask_game(self.prompter, answers, self.det)
            wizard.ask_vcs_files(self.prompter, answers, self.det)
            wizard.ask_editor(self.prompter, answers, self.det)
            wizard.ask_workspace(self.prompter, answers, self.det, self.manifest_root())
            wizard.ask_readonly_mcp(self.prompter, answers, self.det)
            wizard.ask_advanced(self.prompter, answers, self.det, self.registry)
        return pick, answers

    # -- generation ------------------------------------------------------------------------------------------
    def setup_source(self):
        path = self.script_path
        if path and os.path.isfile(path) and path.lower().endswith((".cmd", ".py")):
            text = util.read_text(path)
            if text and "agentkit" in text and "_AK_MODULES" in text:
                return text
        return None

    def build(self, answers, custom=True):
        """custom False (7.1, an uninstall whose AgentKit/custom/ cannot be used): the kit's own texts only."""
        enabled = OrderedDict((aid, self.registry[aid]) for aid in answers.get("agents", []) if aid in self.registry)
        self.enabled_ids = list(enabled)
        meta = [OrderedDict([("id", a.id), ("name", a.name)]) for a in enabled.values()]
        facts = profile.build_facts(self.det, answers, meta)
        if facts.get("vcs_local"):
            facts.update(self.local_facts)      # where AgentKit's guide goes (localmode.LocalRun.local_facts)
        if self.guide_outside:
            # 7.1: the root AGENTS.md is a link to a file outside the workspace, where AgentKit never writes: the
            # guide goes to AgentKit's own file, as in local mode with a team AGENTS.md in version control
            facts["root_guide"] = facts["paths"]["agentkit"] + generate.LOCAL_GUIDE
            facts["root_guide_local"] = True
            facts["root_guide_outside"] = True
        # hook files setup cannot change, or that switch the hooks off: those agents count as agents without hooks
        facts.update(generate.unready_facts(self.hooks_unready, facts))
        overrides = os.path.join(self.state.custom_dir, "overrides")
        _content.OVERRIDE_ROOTS[:] = [overrides] if custom and os.path.isdir(overrides) else []
        result = generate.build(self.det, answers, facts, enabled, self.state.custom_dir if custom else None,
                                self.setup_source())
        if answers.get("editor_link") == "bridge" and facts["editor"]["link"] == "none":
            # profile.live_link: the plugin is not written, so agents were told there is no editor link
            result.notes.append(BRIDGE_NOT_GAME if self.det.project.kind != "game" else BRIDGE_NO_CONSENT)
        return enabled, result

    def build_for(self, answers, uninstall=False):
        """build(); 7.1: an uninstall never needs the texts. When they cannot be built (a mistake in a file of
        AgentKit/custom/, no Director role, anything else), it goes on with the facts alone and no outputs:
        everything AgentKit wrote is in the manifest."""
        if not uninstall:
            return self.build(answers)
        try:
            return self.build(answers)
        except Exception as exc:  # noqa: BLE001 - whatever is in AgentKit/custom/ or the answers: the uninstall goes on
            why = content_problem(exc) if isinstance(exc, CONTENT_ERRORS) else "%s: %s" % (type(exc).__name__, exc)
            self.console.warn("The texts could not be built (%s) The uninstall does not need them and goes on."
                              % (why.split(" Correct that file")[0].rstrip(".") + "."))
            try:
                # the kit's own texts, without AgentKit/custom/ and the role switches: only a project whose manifest
                # is lost needs them (to find the files that are exactly what AgentKit writes)
                plain = OrderedDict((k, v) for k, v in answers.items() if k not in ("roles_enable", "roles_disable"))
                return self.build(plain, custom=False)
            except Exception:  # noqa: BLE001
                pass
            enabled = OrderedDict((aid, self.registry[aid]) for aid in answers.get("agents", [])
                                  if aid in self.registry)
            self.enabled_ids = list(enabled)
            meta = [OrderedDict([("id", a.id), ("name", a.name)]) for a in enabled.values()]
            facts = profile.build_facts(self.det, answers, meta)
            if facts.get("vcs_local"):
                facts.update(self.local_facts)
            self.texts_missing = True
            return enabled, generate.Result([], [], [], roster_mod.Roster(OrderedDict(), OrderedDict(), OrderedDict()),
                                            facts)

    def safety_overrides(self):
        """7.1: the files in AgentKit/custom/ that replace a part of the kit the safety hooks depend on, or loosen a
        wall: [OrderedDict(key, mark, text, gate)]. key and mark are what project.json keeps once a person accepted
        the file (mark: a checksum of the file, or the state it sets); gate: a new or changed one stops a run
        without questions. Three kinds: an override of the program, the start file, a launcher or the window
        (PROTECTED_CONTENT); a role file that changes a built-in role's read-only setting, tier or skills; a custom
        adapter file that stands in for one of the kit's own agents and changes its hooks, tool lists or settings."""
        import hashlib
        items = []
        custom = self.state.custom_dir
        overrides = os.path.join(custom, "overrides")
        _content.OVERRIDE_ROOTS[:] = [overrides] if os.path.isdir(overrides) else []

        def mark(path):
            try:
                with open(path, "rb") as f:
                    return hashlib.sha256(f.read()).hexdigest()[:32]
            except (IOError, OSError):
                return "unreadable"

        def rel(path):
            try:
                return util.relposix(path, self.project.dir)
            except ValueError:
                return path

        for content_path, part in PROTECTED_CONTENT.items():
            full = os.path.join(overrides, *content_path.split("/"))
            if os.path.isfile(full):
                items.append(OrderedDict([
                    ("key", "override:" + content_path), ("mark", mark(full)), ("gate", True),
                    ("text", "%s replaces %s. If you did not put that file there, or no longer want it: delete it "
                             "and run setup again." % (rel(full), part))]))
        for change in roster_mod.role_wall_changes(custom):
            path = rel(change["file"]) if os.path.isabs(str(change["file"])) else change["file"]
            if change["what"] == "writable":
                text = ("%s makes the kit's read-only role %s (uak-%s) writable: it may then change files, and the "
                        "hooks no longer hold it to reading. If you did not write that file, or do not want this: "
                        "delete it (or set `readonly: true` in it) and run setup again."
                        % (path, change["name"], change["id"]))
            elif change["what"] == "tier":
                text = ("%s changes the tier of the kit's role %s (uak-%s) from %s to %s. If you did not write that "
                        "file: delete it and run setup again." % (path, change["name"], change["id"], change["was"],
                                                                  change["now"]))
            else:
                text = ("%s changes what the kit's read-only role %s (uak-%s) is given: its skills were %s, now "
                        "%s. If you did not write that file: delete it and run setup again."
                        % (path, change["name"], change["id"], change["was"], change["now"]))
            items.append(OrderedDict([("key", "role:%s:%s" % (change["id"], change["what"])),
                                      ("mark", change["now"]), ("gate", change["what"] == "writable"),
                                      ("text", text)]))
        for aid, name, path, changed in adapters_mod.replaced_builtins(self.registry or {}):
            items.append(OrderedDict([
                ("key", "adapter:" + aid), ("mark", mark(path)), ("gate", True),
                ("text", "%s stands in for the kit's own setup of %s and changes %s. If you did not write that "
                         "file: delete it and run setup again." % (rel(path), name, generate.join_names(changed)))]))
        return items

    def check_safety_overrides(self):
        """7.1: names the files of safety_overrides() on every run, and lets a new or changed one through only when a
        person accepted it: with the option --accept-overrides, or by answering the question of a run with
        questions. A run without questions (no terminal, or --yes) stops before it changes anything: that is
        how an AI agent's re-run of setup goes, and an agent must not be able to switch the hooks off by dropping
        a file into AgentKit/custom/. Returns (notes for the end of the run, exit code or None to go on)."""
        c, args = self.console, self.args
        self.accepted_now = {}
        items = self.safety_overrides()
        if not items:
            return [], None
        accepted = self.state.accepted_overrides()
        fresh = [i for i in items if i["gate"] and accepted.get(i["key"]) != i["mark"]]
        c.head("CHECK THIS: files in AgentKit/custom/ replace parts of the kit")
        for item in items:
            c.warn(item["text"] + ("" if item not in fresh else "  [NEW or CHANGED since a person last accepted it]"))
        preview = args.dry_run or args.diff
        if fresh and not args.accept_overrides and not preview:
            if self.prompter.interactive:
                if not self.prompter.yesno("Did you put %s there, and should setup use %s? (No = stop; nothing is "
                                           "changed)" % ("this file" if len(fresh) == 1 else "these files",
                                                         "it" if len(fresh) == 1 else "them"), False):
                    c.say("Nothing was changed. Delete the file%s named above and run setup again."
                          % ("" if len(fresh) == 1 else "s"))
                    return [], 1
            else:
                c.say("")
                c.say("Setup stopped before changing anything. The file%s marked NEW or CHANGED above decide%s what "
                      "the safety hooks run or which role may write, and no person has accepted %s yet. A person "
                      "must look first:" % ("" if len(fresh) == 1 else "s", "s" if len(fresh) == 1 else "",
                                             "it" if len(fresh) == 1 else "them"))
                c.say("  - You want %s: run setup yourself in a terminal without --yes and answer its question "
                      "(%s), or add %s to this command."
                      % ("it" if len(fresh) == 1 else "them",
                         os.path.join("AgentKit", "agentkit.cmd" if util.IS_WINDOWS else "agentkit"), ACCEPT_OPTION))
                c.say("  - You did not put %s there: delete %s and run setup again."
                      % ("it" if len(fresh) == 1 else "them", "it" if len(fresh) == 1 else "them"))
                c.say("  An AI agent must do neither by itself: it stops here and tells its human.")
                return [], 3
        elif fresh and preview:
            c.say("  (A real run stops here until a person accepts %s.)" % ("it" if len(fresh) == 1 else "them"))
        self.accepted_now = dict((i["key"], i["mark"]) for i in items if i["gate"])
        return ["CHECK THIS: " + i["text"] for i in items], None

    def doctor_safety_notes(self):
        """--doctor: the files of safety_overrides() as findings, each with whether a person accepted it."""
        accepted = self.state.accepted_overrides()
        out = []
        for item in self.safety_overrides():
            if not item["gate"]:
                state = ""
            elif accepted.get(item["key"]) == item["mark"]:
                state = " (accepted by a person at an earlier setup run)"
            else:
                state = (" NOT accepted yet (it is new or was changed): the next setup run asks about it, or "
                         "stops when it runs without questions")
            out.append("CHECK THIS: " + item["text"] + state)
        return out

    def find_guide_outside(self, workspace):
        """7.1: sets guide_outside when the root AGENTS.md of the workspace is a link (or lies behind one) to a file
        outside the workspace. The Writer refuses such a path, and every agent was then left without AgentKit's
        guide, with one `?` line among eighty to say so."""
        why = Writer(workspace).unsafe("AGENTS.md")
        self.guide_outside = why if why and "outside" in why else ""

    def guide_outside_note(self, workspace, result, enabled, written):
        """The note for guide_outside: where the guide went, who reads it there, who does not, and the way out."""
        guide = result.facts["root_guide"]
        target = util.resolve_path(os.path.join(workspace, "AGENTS.md"))
        pointed = [a.name for aid, a in enabled.items() if aid in generate.GUIDE_POINTERS and
                   any(f in written for f in generate.GUIDE_POINTERS[aid])]
        alone = [a.name for aid, a in enabled.items() if a.name not in pointed]
        text = ("AGENTS.md in %s is a link to a file outside that folder (%s), and AgentKit only writes inside the "
                "folder agents are opened in. So AgentKit's root guide went to %s, and AGENTS.md was left as it is."
                % (workspace, target, guide))
        if pointed:
            text += " %s read%s it through %s own instruction file%s." % (
                ", ".join(pointed), "s" if len(pointed) == 1 else "", "its" if len(pointed) == 1 else "their",
                "" if len(pointed) == 1 else "s")
        if alone:
            text += (" %s read%s only AGENTS.md and get%s NONE of AgentKit's rules from it: have %s read %s first "
                     "(for example, start each session with \"Read %s first\")." % (
                         ", ".join(alone), "s" if len(alone) == 1 else "", "s" if len(alone) == 1 else "",
                         "it" if len(alone) == 1 else "them", guide, guide))
        return text + (" To get the usual setup instead, make AGENTS.md a real file in that folder (a copy, or a "
                       "file that only names the shared one) and run setup again.")

    def gemini_note(self, answers):
        """"" or the note that Gemini CLI is set up on a computer that has Antigravity and no `gemini` command."""
        if not adapters_mod.gemini_not_here(self.registry, answers.get("agents") or []):
            return ""
        cmd = util.shell_word(detect.rerun_command(self.project.dir))
        return adapters_mod.GEMINI_NOT_HERE % (cmd, cmd)

    def unready_hooks(self, w, result, old, skip=()):
        """generate.unready_hooks for this run's outputs: the agents whose hook lines will not work after it."""
        try:
            return generate.unready_hooks(w, result.outputs, old, result.hook_files,
                                          result.facts["paths"].get("project") or "", skip)
        except Exception:               # never let this look ahead stop a setup run; the notes then say "installed"
            return []

    def fix_vcs(self):
        """--vcs wins over detection; an offline run that found no marker keeps the kind saved with the answers
        (detection then cannot ask p4 for the workspace root, and losing Perforce would drop its rule and ignore
        block from the project)."""
        if self.args.vcs:
            self.det.vcs = self.args.vcs
            self.det.vcs_root = self.det.vcs_root or (self.project.dir if self.args.vcs != "none" else "")
            return
        if self.offline() and self.det.vcs == "none":
            saved = self.state.saved_vcs_kind()
            if saved and saved != "none":
                self.det.vcs = saved
                self.det.vcs_root = self.det.vcs_root or self.project.dir
                self.console.warn("Version control was not probed (offline); keeping %s from AgentKit/project.json "
                                  "(pass --vcs to change it)." % saved)
            else:
                self.console.warn("Version control could not be detected and was not probed (offline); pass --vcs "
                                  "perforce|git|plastic|none if the project is under version control.")

    def offline(self):
        """--offline, or UAK_OFFLINE set to anything but 0/false/no: version-control tools are never called."""
        env = os.environ.get("UAK_OFFLINE", "").strip().lower()
        return bool(self.args.offline) or env not in ("", "0", "false", "no", "off")

    def vcs(self):
        """One VCS hook object shared by the Writer and the state files (None unless Perforce)."""
        if self._vcs is None and self.det.vcs == "perforce":
            if not self.offline():
                vcs_mod.p4_ensure_client(self.det.project.dir)     # 7.92: p4 named no workspace that exists
            self._vcs = Perforce(self.console, offline=self.offline())
        return self._vcs

    def manifest_root(self):
        """The folder AgentKit/manifest.json's entries were written for, or None before the first setup."""
        rel = self.state.manifest_workspace()
        return os.path.normpath(os.path.join(self.det.project.dir, rel)) if rel is not None else None

    def old_workspace_roots(self, workspace):
        """[the workspace the manifest's entries were recorded in] when the workspace setting changed since and that
        folder is still one profile accepts as a workspace, else []. Old entries there are still cleaned up; entries
        anywhere else outside the current workspace are refused (state.manifest_entries drops entries outside the
        folder they were recorded for)."""
        rel = self.state.manifest_workspace()
        if rel is None:
            return []
        pdir = os.path.normpath(self.det.project.dir)
        old = os.path.normpath(os.path.join(pdir, rel))
        if os.path.normcase(old) == os.path.normcase(os.path.normpath(workspace)):
            return []
        if os.path.normcase(os.path.normpath(profile.workspace_dir(self.det, {"workspace": rel}))) != \
                os.path.normcase(old):
            return []           # rejected (above the repository root, home folder, ...): see workspace_problem()
        return [old]

    def outside_paths(self):
        """Paths outside the workspace AgentKit may edit (the git exclude file)."""
        return git_exclude_paths(self.det.vcs_root) if self.det.vcs == "git" else []

    def files_local(self, answers):
        """True when AgentKit's files stay on this computer (answers["vcs_files"] local under team version control):
        setup then makes no version-control call that opens, adds or deletes anything."""
        return profile.vcs_files(self.det, answers) == "local"

    def writer(self, workspace, local=False):
        return Writer(workspace, self.console, policy="overwrite" if self.args.overwrite else "keep",
                      vcs=None if local else self.vcs(),
                      backup_dir=self.state.backup_dir, allow_outside=self.outside_paths(),
                      readopt=self.state.manifest_missing(),
                      old_roots=self.old_workspace_roots(workspace))

    def state_warnings(self):
        for text in self.state.warnings:
            self.console.warn(text)
        self.state.warnings[:] = []

    def saved_engine(self):
        """This run finds no engine. The one an earlier run saved for this machine in AgentKit/.local/machine.json
        (given with --engine or at the engine prompt, or set there by hand as uak advises) is used again: detection
        cannot find a source build registered under its GUID on another machine. Without --engine it is used for this
        run (its root is returned, else ""), and either way it stays saved for uak (keep_saved_engine). Not when the
        project now names another X.Y version than that engine (an upgraded EngineAssociation this machine lacks): it
        is neither used nor kept, so uak stops with a clear error instead of building and opening the project with
        the old engine."""
        saved = self.state.machine_value("engine_root")
        if not saved:
            return ""
        root = machine_engine_root(saved)
        engine = detect.resolve_engine(self.project, root)[0]
        version = engine.version if engine is not None else self.state.machine_value("engine_version")
        named = profile.named_version(self.project)
        have = profile.version_pair(version)     # (0, 0): a root setup cannot read, saved without a version
        if (0, 0) not in (named, have) and named != have:
            self.console.warn("The engine saved for this machine in AgentKit/.local/machine.json (%s, %s) is not "
                              "used: %s names engine %d.%d." % ((version, saved, self.project.filename) + named))
            return ""
        self.keep_saved_engine = True
        if engine is None or self.args.engine:
            return ""
        self.console.say("Using the engine saved for this machine in AgentKit/.local/machine.json: %s" % engine.root)
        return root

    def python_path(self):
        if self.det.engine is not None and self.det.engine.python():
            return self.det.engine.python()
        return sys.executable

    def apply(self, answers, uninstall=False):
        args, c = self.args, self.console
        try:
            with open(os.path.join(self.state.dir, "tools", "overlay.py"), "rb") as f:
                overlay_before = f.read()
        except (OSError, IOError):
            overlay_before = None
        if uninstall and not args.dry_run and not args.diff:
            # 6.3: an open overlay window holds a file in AgentKit/.local (Windows cannot delete it then): ask it
            # to close and give it a moment
            local = os.path.join(self.det.project.dir, "AgentKit", ".local")
            if os.path.isfile(os.path.join(local, "overlay.lock")):
                try:
                    with open(os.path.join(local, "overlay.stop"), "w") as f:
                        f.write("stop\n")
                    import time as _time
                    _time.sleep(1.2)
                except OSError:
                    pass
        workspace = profile.workspace_dir(self.det, answers)
        problem = profile.workspace_problem(self.det, answers)
        if problem:
            c.warn(problem)
        nested = []
        if not uninstall:
            conflicts = detect.workspace_conflicts(self.det, workspace)
            if conflicts and not args.force:
                code = self.workspace_conflict(conflicts, workspace, answers)
                if code is not None:
                    return code
                workspace = profile.workspace_dir(self.det, answers)
            # nested workspaces overwrite nothing, so they only warn (here and again under Notes): see README.md
            nested = detect.nested_workspace_warnings(self.det, workspace)
            for text in nested:
                c.warn(text)
        self.hooks_unready = []
        safety_notes = []
        if not uninstall:
            self.find_guide_outside(workspace)
            safety_notes, stop = self.check_safety_overrides()
            if stop is not None:
                return stop
        enabled, result = self.build_for(answers, uninstall)
        if args.dry_run or args.diff:      # a real run lists these under Notes after applying
            for text in result.roster.warnings:
                c.warn(text)
        outputs = [] if uninstall else result.outputs
        local = self.files_local(answers)
        if local:
            self.state.vcs = None           # project.json / manifest.json are never opened in version control either
        w = self.writer(workspace, local)
        old = self.state.manifest_entries(workspace, self.outside_paths())
        self.state_warnings()
        if self.state.manifest_missing():
            c.warn("AgentKit/project.json exists but AgentKit/manifest.json is missing (or lists nothing), so AgentKit "
                   "no longer knows "
                   "what it wrote. Files and settings that match exactly what it would write are taken back over; "
                   "anything else is treated as yours (conflicts get %s copies). Restore manifest.json from version "
                   "control if you can." % ".agentkit-new")
            if uninstall:
                # rebuild what we own from what we would write (exact matches only), then remove that
                if self.texts_missing:
                    c.say("AgentKit/manifest.json is missing and the texts could not be built, so setup cannot "
                          "tell which files are AgentKit's. Nothing was changed. Get AgentKit/manifest.json back "
                          "from version control or a backup, then run --uninstall again.")
                    return 3
                old = w.plan(result.outputs, []).entries
        # entries pointing outside the workspace (and its old roots) are refused by the Writer; drop them so they are
        # not carried forward
        safe, dropped = [], 0
        for e in old:
            why = w.unsafe(e.get("path"), old=True)
            if not why:
                safe.append(e)
            elif problem:       # the rejected workspace was already explained above, with its leftovers
                dropped += 1
            else:
                c.warn("ignored AgentKit/manifest.json entry for %r (%s); AgentKit never writes or deletes there"
                       % (e.get("path"), why))
        if dropped:
            c.warn("%d AgentKit/manifest.json entr%s from the earlier workspace %s no longer managed (see above)"
                   % (dropped, "y" if dropped == 1 else "ies", "is" if dropped == 1 else "are"))
        old = safe
        workspace_rel = util.relposix(workspace, self.project.dir)
        self.leftovers = []
        if self.came_shared():
            # this computer kept AgentKit's files local and a teammate's shared setup replaced them (git pull, p4 sync
            # -f): say so, and a shared run removes what local mode added on this computer only
            if not local:
                have = set(entry_key(e) for e in old)
                self.leftovers = [e for e in self.local_leftovers(workspace_rel, result.facts)
                                  if entry_key(e) not in have and not w.unsafe(e["path"], old=True)]
                old = old + self.leftovers
            self.came_shared_notice(local)
        run = None
        if not local and not uninstall:
            # "installed" is decided from what the hook files will really hold: an agent whose file setup cannot
            # change, or whose file switches the hooks off, is an agent without hooks in the texts and the notes
            self.hooks_unready = self.unready_hooks(w, result, old)
            if self.hooks_unready:
                enabled, result = self.build(answers)
                outputs = result.outputs
        if local:
            # ask version control which files are in it (localmode): go on, or stop with step 1 of a switch from shared
            # files, mixed modes, or "could not check"; then set aside the files in version control
            run = self.local_run = localmode.LocalRun(self, workspace, result.facts, uninstall)
            stop = run.decide(outputs, old)
            if stop is not None:
                return stop
            self.local_facts = run.local_facts(enabled)
            if not uninstall:
                self.hooks_unready = self.unready_hooks(w, result, old, skip=run.versioned)
            if (self.local_facts or self.hooks_unready) and not uninstall:
                enabled, result = self.build(answers)
                outputs = result.outputs
            outputs, old = run.filter(outputs, old, result)
        elif self.sharing_local_files(uninstall):
            stop = self.prepare_share(w, workspace, result.facts, old, outputs)
            if stop is not None:
                return stop
        elif uninstall and self.cancelling():
            # a shared uninstall while a switch to local files waits: files the removal of step 1 already took out of
            # the depot (or opened for delete) are removed here without p4
            ans = localmode.share_answer(self, workspace, result.facts, old, [])
            if ans.known:
                w.unversioned = set(e["path"] for e in old if e["path"] not in ans.states or
                                    ans.action(e["path"]) in vcs_mod.P4_DELETING)
                kept = [p for p in (self.state.project_json, self.state.manifest_json)
                        if util.relposix(p, workspace) in ans.states]
                if not kept:
                    self.state.vcs = None
        w.unversioned |= set(e["path"] for e in self.leftovers)     # local mode's own files: never in version control
        if not uninstall:
            if self.gemini_note(answers):
                result.notes.append(self.gemini_note(answers))
            if self.det.vcs == "svn":
                # 7.1: found, and until now passed over without a word
                result.notes.append("Subversion (.svn) was found. AgentKit has no rules and no ignore lines for "
                                    "Subversion, so the agents get no version-control rule and setup treats the "
                                    "project as one without version control. Keep AgentKit/.local/, "
                                    "AgentKit/.backup/ and *.agentkit-new files out of Subversion yourself "
                                    "(svn:ignore).")
            notes, self.hooks_missed = generate.hooks_notes(
                result.hook_files, set(o.path for o in outputs), result.facts,
                wizard.VCS_NAMES.get(self.det.vcs, self.det.vcs), bool(run and run.guessed))
            result.notes.extend(notes)
            if result.facts.get("overlay"):
                result.notes.append(generate.overlay_note(result.facts, enabled))
            note = self.delegation_note(answers)
            if note:
                result.notes.append(note)
        plan = w.plan(outputs, old)
        for path, why in (run.skips if run else []):
            plan.actions.append(Action(path, "skip", why))
        if not uninstall:
            result.notes[0:0] = safety_notes        # first under Notes, on every run
            if self.guide_outside and result.facts.get("root_guide_outside"):
                result.notes.append(self.guide_outside_note(workspace, result, enabled, set(o.path for o in outputs)))
            refused = [a.path for a in plan.actions if a.op == "skip" and a.detail.startswith("refused:")]
            if refused:
                # 7.1: said again at the end; one `?` line among the changes is easy to miss
                result.notes.append("NOT written: %s. %s outside the folder agents are opened in (%s), through a "
                                    "link, and AgentKit only writes inside it. What AgentKit puts there is missing "
                                    "until the path is a real file or folder in that folder: then run setup again."
                                    % (", ".join(refused), "It resolves" if len(refused) == 1 else "They resolve",
                                       workspace))
        ro_plan = result.facts.get("readonly_mcp") or {}
        kept = editorlink.readonly_mcp_kept(ro_plan, enabled, plan.actions, workspace=workspace) if ro_plan and not uninstall else {}
        if kept:
            # 6.1: a read-only role file setup kept as the owner's own copy gives none of the allowed servers; the
            # notes say so instead of naming it among the files that got them
            stale = set(ro_plan.get("notes") or [])
            at = next((i for i, n in enumerate(result.notes) if n in stale), len(result.notes))
            result.notes[:] = [n for n in result.notes if n not in stale]
            result.notes[at:at] = editorlink.readonly_mcp_notes(ro_plan, enabled, kept)
        c.head("Changes" + (" (dry run)" if args.dry_run or args.diff else ""))
        show_plan(plan, c, verbose=args.dry_run)
        if args.diff:
            show_diff(plan, w, c)
        if args.dry_run or args.diff:
            return 0
        changes = plan.changed()
        touches_engine_files = any(a.path.endswith((".uproject", ".ini")) for a in changes)
        if touches_engine_files and detect.editor_running(self.project):
            c.warn("The Unreal Editor seems to have this project open. Close it before applying changes to the "
                   ".uproject / ini files, or the editor may overwrite them.")
        if changes and self.prompter.interactive and not args.yes:
            if not self.prompter.yesno("Apply %d change(s)?" % len(changes), True):
                c.say("Nothing was changed.")
                return 1
        # crash safety: first record everything we may touch (old + new), so an interrupted run never leaves
        # files we wrote untracked; the next run reconciles against this. Also for an uninstall: the old entries
        # carry the marks the Writer set on what it takes back ("pending"), so after an interrupted run AgentKit's
        # own removals are not taken for the user's changes (an uninstall with no entries has none to keep, and must
        # not create AgentKit/ in a project that was never set up)
        tracked = union_entries(old, plan.entries, entry_key)
        # a local run never changes a manifest.json that is in version control (a local uninstall can meet one)
        try:
            manifest_versioned = run is not None and util.relposix(self.state.manifest_json, workspace) in run.versioned
        except ValueError:
            manifest_versioned = False
        try:
            if (tracked or not uninstall) and not manifest_versioned:
                self.state.save_manifest(tracked, workspace_rel)
        except (IOError, OSError) as exc:
            c.warn("Could not update AgentKit/manifest.json (%s). Nothing was changed." % exc)
            return 5
        # an uninstall removes AgentKit/tools/uak.py, which holds the rule for what is still waiting for `uak problems`
        lost = self.kit_report_counts()[0] if uninstall else 0
        try:
            if not uninstall:
                self.mark_started(answers, result.facts["vcs_files"])
            w.apply(plan)
            if not uninstall:
                self.seal_new_rules(plan)
            if not local:
                self.reopen_unopened()
            if run is not None and not uninstall:
                count = run.unlock()
                if count:
                    run.notes.append("Made %d of AgentKit's own files writable: they were still read-only from the "
                                     "shared setup (%s), and they are not in %s any more." % (
                                         count, "Perforce makes the files it syncs read-only" if run.kind == "perforce"
                                         else "version control had left them so", run.name))
            if uninstall:
                return self.finish_uninstall(plan, workspace_rel, lost, local, run)
            self.state.save_answers(answers, self.project.name, self.detected, result.facts["editor"]["link"],
                                    vcs_kind=self.det.vcs, vcs_files=result.facts["vcs_files"],
                                    readonly_roles=[r.id for r in result.roster.roles.values()
                                                    if r.meta.get("readonly")],
                                    specialist_roles=[r.id for r in result.roster.roles.values()
                                                      if r.meta.get("tier") != "director"],
                                    accepted=self.accepted_now)
            self.state.save_manifest(plan.entries, workspace_rel)
            if not local:
                self.open_after_stop(plan, workspace)
            if self.sharing_local_files(uninstall):
                # project.json says shared from here on: so does this computer's record, even if the run stops
                self.state.update_machine({"applied_vcs_files": result.facts["vcs_files"]})
                self.share_local_files(plan, workspace)
            elif self.first_run and not local and self.det.vcs in profile.TEAM_VCS:
                self.local_notes.append(self.shared_first_note())
            if run is not None and run.step2:
                for name in ("untrack.txt", "revert.txt", "sync.txt", "sync-keep.txt", "pending.txt"):  # step 1's lists
                    try:
                        os.remove(os.path.join(self.state.local_dir, name))
                    except OSError:
                        pass
            if local:
                self.keep_last_local(plan.entries, workspace_rel)
            # saving machine.json also clears a pending request to switch to local files: this run applied its mode,
            # which is remembered here (never in version control), so a teammate's shared setup arriving by a pull or
            # sync is noticed (came_shared)
            self.state.save_machine(self.det.engine, self.python_path(), self.keep_saved_engine,
                                    offline=bool(self._vcs is not None and self._vcs.offline),
                                    unopened=[] if local else self.unopened_rel(),
                                    extra=OrderedDict([("hooks_not_installed",
                                                        ["%s (%s)" % m for m in self.hooks_missed]),
                                                       ("mcp_not_written",
                                                        list(result.facts.get("mcp_versioned") or [])),
                                                       ("applied_vcs_files", result.facts["vcs_files"])]))
        except KeyboardInterrupt:
            # 7.1: Ctrl+C while the files are written; "nothing further was changed" alone left the owner guessing
            c.say("")
            if uninstall:
                c.say("Stopped part way: some of AgentKit's files are removed, others are still there. "
                      "AgentKit/manifest.json still lists them. Run setup with --uninstall again to remove the "
                      "rest (or run setup without it to put everything back).")
            else:
                c.say("Stopped part way: some of AgentKit's files are written, others are not yet. "
                      "AgentKit/manifest.json lists everything this run may have written. Run setup again to "
                      "finish the job (it goes on with the same answers), or run it with --uninstall to remove "
                      "what was written.")
            return 130
        except Exception as exc:  # anything at all: report it, the manifest already covers what may have been written
            c.say("")
            c.warn("Applying the changes failed: %s: %s" % (type(exc).__name__, exc))
            c.say("  Some files may already have been changed. AgentKit/manifest.json %s, so running setup again "
                  "will reconcile the project%s." % (
                      "still lists everything AgentKit wrote" if uninstall else
                      "lists everything AgentKit may have written",
                      "" if uninstall else " (or run it with --uninstall to remove everything)"))
            return 5
        note = self.restart_overlay(overlay_before)
        if note:
            result.notes.append(note)
        self.finish(result, enabled, workspace, nested)
        return 0

    def restart_overlay(self, before):
        """6.9: an overlay window that is open while setup brings a new overlay.py would go on running the old one
        (a second window for the project is not started, so the next session did not help either). It is closed
        and started again on the new file. Returns a note, or "" when there was nothing to do."""
        try:
            with open(os.path.join(self.state.dir, "tools", "overlay.py"), "rb") as f:
                now = f.read()
        except (OSError, IOError):
            return ""
        if before is None or before == now:
            return ""
        project_dir = self.det.project.dir

        def running():
            return bool(_project_uak_call(self.state.dir, lambda u: u.overlay_running(u.Project(project_dir))))
        if not running():
            return ""
        try:
            with open(os.path.join(self.state.dir, ".local", "overlay.stop"), "w") as f:
                f.write("stop\n")
        except (OSError, IOError):
            return ""
        import time as _time
        for _ in range(40):
            _time.sleep(0.1)
            if not running():
                break
        else:
            return ("The overlay window is still open and runs the old version: close it (its cross, or `uak overlay "
                    "--stop`) and start it again with `uak overlay`.")
        got = _project_uak_call(self.state.dir, lambda u: u.overlay_launch(u.Project(project_dir))
                                if u.overlay_on(u.Project(project_dir)) else (False, "off"))
        if isinstance(got, tuple) and got and got[0]:
            return "The overlay window was open: it was closed and opened again, so it runs the new version."
        return ("The overlay window was open: it was closed so that the new version is used. It opens again with "
                "the next session, or with `uak overlay`.")

    # -- local mode: AgentKit's files stay on this computer (localmode.LocalRun); switching back to shared ------------
    def sharing_local_files(self, uninstall=False):
        """local -> shared: the last setup kept AgentKit's files on this computer and this one shares them; or a run
        with shared files while a switch to local files waits (a cancel: step 1's removal may already be submitted)."""
        return (not uninstall and (self.saved_vcs_files == "local" or self.cancelling()) and
                self.det.vcs in profile.TEAM_VCS and self.local_run is None)

    def cancelling(self):
        """A switch to local files waits (step 1 ran) and this run keeps the files shared."""
        return self.request == "local" and self.saved_vcs_files != "local" and self.det.vcs in profile.TEAM_VCS

    def followed_vcs_files(self):
        """The mode an uninstall or doctor follows: the last applied setup's (project.json; shared for a setup made
        before 5.6 under team version control), never a waiting request to switch to local files."""
        if self.saved_vcs_files:
            return self.saved_vcs_files
        return "shared" if self.det.vcs in profile.TEAM_VCS and self.state.exists() else None

    def came_shared(self):
        """This computer's last applied setup kept AgentKit's files local (AgentKit/.local/machine.json, which never
        leaves it) but project.json now says shared: a teammate's shared setup arrived by a pull or a sync."""
        return (self.saved_vcs_files == "shared" and self.det.vcs in profile.TEAM_VCS and
                self.state.machine_value("applied_vcs_files") == "local")

    LEFTOVER_NAMES = (vcs_mod.LOCAL_P4IGNORE, generate.CLAUDE_GUIDE_RULE)

    def local_leftovers(self, workspace_rel, facts):
        """Entries of the last local setup (AgentKit/.local/last-local/manifest.json) for what local mode adds on this
        computer only: its block in .git/info/exclude or the private ignore.conf, .agentkit.p4ignore, its entries in
        .claude/settings.local.json (and subfolder copy), the Claude guide rule, GEMINI.md pointer, local
        Plugins/AgentKitMCP, Config/UserEditorPerProjectUserSettings.ini, AgentKit/AGENTS.local.md and
        AgentKit/folders/."""
        try:
            data = util.load_json(os.path.join(self.state.local_dir, "last-local", "manifest.json"), {})
        except ValueError:
            return []
        if not isinstance(data, dict) or (data.get("workspace") or ".") != workspace_rel:
            return []
        proj_prefix = facts["paths"]["project"]
        guide = facts["paths"]["agentkit"] + generate.LOCAL_GUIDE
        folders = facts["paths"]["agentkit"] + generate.LOCAL_FOLDERS
        mcp_plugin = proj_prefix + editorlink.MCP_PLUGIN_DIR
        local_ini = proj_prefix + editorlink.NATIVE_LOCAL_INI
        claude_sub = (proj_prefix + generate.CLAUDE_LOCAL_SETTINGS) if proj_prefix else ""
        out = []
        for e in data.get("entries") if isinstance(data.get("entries"), list) else []:
            if not valid_entry(e):
                continue
            path = e["path"]
            if ((e["kind"] == "block" and e.get("id") == "agentkit-local") or
                    (e["kind"] == "block" and path == generate.GEMINI_POINTER and e.get("id") == "agentkit") or
                    (e["kind"] == "file" and (path in self.LEFTOVER_NAMES + (guide,) or
                                              path.startswith(folders) or path.startswith(mcp_plugin))) or
                    (e["kind"] == "ini" and path == local_ini) or
                    (path in (generate.CLAUDE_LOCAL_SETTINGS, claude_sub) and e["kind"] in ("json", "jsonlist"))):
                out.append(OrderedDict(e))
        return out

    def came_shared_notice(self, local=False):
        """Say that a teammate's shared setup replaced this computer's local AgentKit files (until a shared run here
        records shared in machine.json). local: this run asks for local files again (a switch, step 1)."""
        c = self.console
        name = wizard.VCS_NAMES.get(self.det.vcs, self.det.vcs)
        how = {"git": "your last pull replaced your local copies with theirs without asking (git overwrites files "
                      "listed in .git/info/exclude)",
               "perforce": "syncing them (`p4 sync -f`) replaced your local copies with theirs",
               "plastic": "updating replaced your local copies with theirs"}.get(self.det.vcs, "they replaced yours")
        c.head("AgentKit's files came from a teammate's shared setup")
        c.say("  This computer kept AgentKit's files local, but AgentKit/project.json now says shared: a teammate "
              "shared AgentKit's files through %s, and %s, AgentKit/custom/ included.%s" % (
                  name, how, "" if local else " This computer now uses the shared files."))
        copy = os.path.join(self.state.local_dir, "last-local")
        if os.path.isdir(copy):
            c.say("  A copy of your files from the last local setup run here is in %s (custom/, and AGENTS.md and "
                  "CLAUDE.md if AgentKit had created them): copy back what you need (notes, roles, rules and skills go "
                  "in AgentKit/custom/), then %s it so the team gets it too." % (
                      copy, {"git": "commit", "perforce": "submit"}.get(self.det.vcs, "check in")))
        else:
            c.say("  Setup has no copy of your earlier local AgentKit/custom/ (it keeps one from 5.6 on).")
        if self.leftovers:
            names = []
            for e in self.leftovers:
                if e["kind"] == "block":
                    what = "AgentKit's block in %s" % (".git/info/exclude" if e["path"].endswith("exclude")
                                                         else e["path"])
                elif e["kind"] in ("json", "jsonlist"):
                    what = "AgentKit's entries in %s" % e["path"]
                else:
                    what = e["path"]
                if what not in names:
                    names.append(what)
            c.say("  This run removes what local mode had added on this computer only: %s." % ", ".join(names))

    def keep_last_local(self, entries, workspace_rel):
        """A local run keeps, in AgentKit/.local/last-local/ (never in version control, and never replaced by a pull
        or sync), its manifest (what local mode added, for came_shared's clean-up) and a copy of AgentKit/custom/ and
        of AGENTS.md / CLAUDE.md when AgentKit created them here: a teammate's shared setup can replace those without
        asking (git pull)."""
        dest = os.path.join(self.state.local_dir, "last-local")
        try:
            util.rmtree_force(dest)
            util.ensure_dir(dest)
            util.write_text(os.path.join(dest, "manifest.json"), util.dump_json(OrderedDict([
                ("generator_version", VERSION), ("workspace", workspace_rel), ("entries", entries)])))
            if os.path.isdir(self.state.custom_dir):
                shutil.copytree(self.state.custom_dir, os.path.join(dest, "custom"),
                                ignore=shutil.ignore_patterns("*.agentkit-new"))
            root = profile.workspace_dir(self.det, {"workspace": workspace_rel})
            created = set(e["path"] for e in entries if e.get("kind") == "file" or e.get("created_file"))
            for name in ("AGENTS.md", "CLAUDE.md"):
                full = os.path.join(root, name)
                if name in created and os.path.isfile(full):
                    shutil.copyfile(full, os.path.join(dest, name))
        except (IOError, OSError, shutil.Error):
            pass

    def prepare_share(self, w, workspace, facts, old, outputs):
        """local -> shared: ask version control about the files the local setup wrote. Only the ones neither in the
        depot nor opened are written and removed without version control (the Writer's unversioned set); the rest
        go through the normal p4 edit / delete path, and a depot file whose local copy is writable is checked out
        first. Returns an exit code when nothing may change (files a teammate submitted are not synced here, or a
        teammate already pushed them to git). A cancel of a waiting switch to local files asks too: what step 1's
        removal already took out of version control is added again."""
        c = self.console
        cancel = self.cancelling()
        ans = self.share_ans = localmode.share_answer(self, workspace, facts, old, outputs)
        self.share_writer = w
        if not ans.known:
            # nothing local mode wrote was in version control when it wrote it: no p4 call for those files now (a
            # cancel keeps the normal shared path: the files may well still be in version control)
            if not cancel:
                w.unversioned = set(e["path"] for e in old)
            return None
        if self.det.vcs == "git" and not cancel:
            upstream, there = vcs_mod.git_upstream_files(workspace, [facts["paths"]["agentkit"]])
            if there:
                c.head("AgentKit's files are already shared in git")
                c.say("  %s already holds AgentKit's files (for example %s), probably from a teammate's shared setup, "
                      "while this computer kept its own local copies. This run changed nothing. Do not add or commit "
                      "your copies: copy what you need from AgentKit/custom/ (and your notes in AGENTS.md) somewhere "
                      "else, then pull (git replaces your local AgentKit files with the shared ones without asking) "
                      "and run %s again." % (upstream, ", ".join(there[:3]), self.setup_name()))
                return 0
        unsynced = sorted(r for r, st in ans.states.items() if st["depot"] and not st["have"] and not st["action"]
                          and os.path.isfile(os.path.join(workspace, *r.split("/"))))
        if unsynced and self.det.vcs == "perforce" and not cancel:
            listing = os.path.join(self.state.local_dir, "sync.txt")
            folder = vcs_mod.p4_cwd(self.project.dir, workspace)
            if not (self.args.dry_run or self.args.diff):
                util.ensure_dir(self.state.local_dir)
                util.write_bytes(listing, vcs_mod.encode_p4_list(
                    [os.path.join(workspace, *r.split("/")) for r in unsynced],
                    vcs_mod.p4_encoding(folder, self.offline())))
            c.head("AgentKit's files are already in Perforce")
            c.say("  %d of AgentKit's files are already in the depot (for example %s), probably from a teammate's "
                  "shared setup, but not synced on this computer, which kept its own local copies. Sync them first, "
                  "replacing your local copies with the team's (AgentKit/custom/ included: copy what you need from it "
                  "somewhere else first). %s:" % (len(unsynced), ", ".join(unsynced[:3]),
                                                  localmode.p4_where(folder, "Run this")))
            c.say("    p4 -x \"%s\" sync -f" % listing)
            c.say("  Then run %s again with --vcs-files shared. This run changed nothing." % self.setup_name())
            return 0
        w.unversioned = set(e["path"] for e in old if e["path"] not in ans.states)
        w.checkout = set(r for r, st in ans.states.items() if st["depot"] and not st["action"])
        state_rels = []
        for full in (self.state.project_json, self.state.manifest_json):
            try:
                state_rels.append(util.relposix(full, workspace))
            except ValueError:
                pass
        if cancel and not any(r in ans.states for r in state_rels):
            self.state.vcs = None       # step 1's removal took them out too: written here, added back by share_local_files
        if cancel and self.det.vcs == "perforce":
            pending = sorted(r for r, st in ans.states.items() if st["action"] in vcs_mod.P4_DELETING)
            if pending:
                folder = vcs_mod.p4_cwd(self.project.dir, workspace)
                listing = os.path.join(self.state.local_dir, "revert.txt")
                if not (self.args.dry_run or self.args.diff):
                    util.ensure_dir(self.state.local_dir)
                    util.write_bytes(listing, vcs_mod.encode_p4_list(
                        [os.path.join(workspace, *r.split("/")) for r in pending],
                        vcs_mod.p4_encoding(folder, self.offline())))
                self.local_notes.append(
                    "%s still opened for delete by step 1's removal, which was not submitted: undo that, keeping your "
                    "copies (setup does not run it). %s: `p4 -x \"%s\" revert -k`." % (
                        localmode.kit_files_are(len(pending)), localmode.p4_where(folder, "Run this"), listing))
        return None

    def share_local_files(self, plan, workspace):
        """local -> shared: the files the last setup kept local are now meant for version control. Perforce: `p4 add`
        each one fstat reported as neither in the depot nor opened (the ones in the depot went through p4 edit / delete
        in the Writer, and files this run created were opened for add there); when Perforce is not reached they go in
        machine.json's unopened list, which the next run that reaches it opens. The list is written before the adds
        too, so an interrupted run leaves the rest to the next one. git and Plastic: the user adds them. A cancel of a
        waiting switch to local files adds back what step 1's removal took out of version control."""
        vcs = self._vcs
        ans = self.share_ans
        cancel = self.cancelling()
        name = wizard.VCS_NAMES.get(self.det.vcs, self.det.vcs)
        paths = []
        for e in plan.entries:
            rel = e.get("path")
            if (e.get("kind") == "file" or e.get("created_file")) and rel not in paths and versioned_path(rel) and \
                    not os.path.isabs(rel):
                paths.append(rel)
        state = set()
        for full in (self.state.project_json, self.state.manifest_json):
            try:
                rel = util.relposix(full, workspace)
            except ValueError:
                continue
            state.add(rel)
            if rel not in paths:
                paths.append(rel)
        # AgentKit/custom/ (team notes, custom roles, rules, skills): never in the manifest, and the Writer only opens a
        # starter file it creates in this run, so the ones already here are added like the state files. A cancel adds
        # them only when step 1's removal was submitted or committed (the state files left version control): before
        # that, a custom file not in version control was simply never added by the shared setup
        known = ans is not None and ans.known
        custom = set()
        if not cancel or (known and not any(r in ans.states for r in state)):
            created = set(a.path for a in plan.actions if a.op == "create")
            for root, _dirs, files in os.walk(self.state.custom_dir):
                for n in sorted(files):
                    if n in ("Thumbs.db", "desktop.ini", ".DS_Store"):
                        continue        # the file manager's own files
                    try:
                        rel = util.relposix(os.path.join(root, n), workspace)
                    except ValueError:
                        continue
                    if versioned_path(rel) and rel not in created and rel not in paths:
                        paths.append(rel)
                        custom.add(rel)
        # only what the local setup wrote (the Writer did not open those), the state files and AgentKit/custom/; a file
        # this run created was opened for add by the Writer itself
        local = self.share_writer.unversioned if self.share_writer is not None else set()
        todo = [os.path.join(workspace, *r.split("/")) for r in paths if (r in local or r in state or r in custom) and
                not (known and r in ans.states)]
        todo = [f for f in todo if os.path.isfile(f)]
        if cancel and not known:
            self.local_notes.append("The switch to local files was cancelled. Setup could not ask %s whether step 1's "
                                    "removal was submitted (%s): if it was, run setup again when it can, so that it "
                                    "adds AgentKit's files back." % (name, ans.why if ans else "no answer"))
            return
        if cancel and self.det.vcs == "plastic":
            self.local_notes.append("The switch to local files was cancelled. If you already checked in the removal of "
                                    "AgentKit's files (step 1), add them to Plastic again and check them in; otherwise "
                                    "there is nothing else to do.")
            return
        if cancel and not todo:
            self.local_notes.append("The switch to local files was cancelled; AgentKit's files stay shared through %s."
                                    % name)
            return
        if self.det.vcs == "perforce" and vcs is not None and not vcs.offline and known:
            # journal first: if this loop is interrupted, the next run that reaches Perforce opens the rest
            rels = [util.relposix(f, self.project.dir) for f in todo]
            try:
                self.state.update_machine({"unopened": sorted(set(self.state.machine_list("unopened")) | set(rels))})
            except (IOError, OSError):
                pass
            opened = 0
            for full, rel in zip(todo, rels):
                if not util.IS_WINDOWS and os.path.basename(full) in ("uak", "agentkit"):
                    ok = vcs._p4(full, "add", "-t", "text+x")     # the POSIX launchers, as Writer.apply types them
                else:
                    ok = vcs._p4(full, "add")
                if ok:
                    opened += 1
                    self.opened_now.add(rel)
            if cancel:
                text = ("The switch to local files was cancelled. %d of AgentKit's files were no longer in Perforce "
                        "(step 1's removal was submitted), so setup opened %s for add (your default changelist)"
                        % (len(todo), "them" if opened == len(todo) else "%d of them" % opened))
                if opened < len(todo):
                    text += "; %d could not be opened (see the Perforce note)" % (len(todo) - opened)
                self.local_notes.append(text + ". Submit them so teammates get them back.")
                return
            text = ("AgentKit's files are shared now: setup opened %d file(s) for add in Perforce (your default "
                    "changelist)" % opened)
            if opened < len(todo):
                text += ", and %d could not be opened (see the Perforce note)" % (len(todo) - opened)
            self.local_notes.append(text + ". Submit them so teammates get the same setup.")
        elif self.det.vcs == "perforce" and vcs is not None:
            for full in todo:
                if full not in vcs.unopened:
                    vcs.unopened.append(full)
            self.local_notes.append("%s, but Perforce was not reached (%s), so the %d "
                                    "file(s) were not opened for add: the next setup run that reaches Perforce opens "
                                    "them (they are listed in AgentKit/.local/machine.json). Then submit them so "
                                    "teammates get %s." % (
                                        "The switch to local files was cancelled" if cancel else
                                        "AgentKit's files are shared now",
                                        vcs.offline_reason or ans.why if ans else vcs.offline_reason, len(todo),
                                        "them back" if cancel else "the same setup"))
        elif cancel:
            self.local_notes.append("The switch to local files was cancelled. %d of AgentKit's files are no longer in "
                                    "git (step 1's removal was committed): add and commit them again so teammates get "
                                    "them back." % len(todo))
        else:
            self.local_notes.append("AgentKit's files are shared now and no longer ignored: add %s them (%d files) so "
                                    "teammates get the same setup." % (
                                        "and commit" if self.det.vcs == "git" else "and check in", len(todo)))

    def shared_first_note(self):
        """A first setup with shared files under team version control: setup never submits or commits, so say what
        gets AgentKit's files to the teammates."""
        if self.det.vcs == "perforce":
            vcs = self._vcs
            if vcs is not None and vcs.offline:
                return ("AgentKit's files are shared through Perforce, but Perforce was not reached, so they are not "
                        "opened yet: the next setup run that reaches Perforce opens them in your default changelist. "
                        "Submit them then, when teammates should get them.")
            return ("AgentKit's files are shared through Perforce: setup opened them in your default changelist (it "
                    "never submits). Submit them when teammates should get them.")
        if self.det.vcs == "git":
            return ("AgentKit's files are shared through git: setup does not add or commit them. Add and commit them "
                    "when teammates should get them.")
        return ("AgentKit's files are shared through Plastic: setup does not check them in. Add and check them in when "
                "teammates should get them.")

    def local_mode_notes(self, workspace, facts):
        """Local mode: what was left alone in version control, and how to keep AgentKit's files out of the version-
        control tool's own scans."""
        if not facts.get("vcs_local"):
            return []
        run = self.local_run
        out = []
        if run is not None and run.step2:
            out.append("AgentKit's files are local now (step 2 of 2 of the switch from shared files): none of them is "
                       "in %s any more." % wizard.VCS_NAMES.get(self.det.vcs, self.det.vcs))
        out += list(run.notes if run is not None else [])
        if self.det.vcs == "perforce":
            how = vcs_mod.p4ignore_advice(workspace, self.det.vcs_root, self.offline())
            text = ("Perforce: AgentKit's files stay on this computer; setup opened nothing in Perforce for them. "
                    "%s lists them, so `p4 reconcile` and P4V's Reconcile Offline Work skip them once P4IGNORE names "
                    "it" % vcs_mod.LOCAL_P4IGNORE)
            out.append(text + (". For that, %s." % how if how else " (it does)."))
        elif self.det.vcs == "git":
            out.append("git: AgentKit's files stay on this computer; they are listed in this repository's own "
                       ".git/info/exclude (never committed), so `git status` does not show them and .gitignore is not "
                       "changed.")
        return out

    def workspace_conflict(self, conflicts, workspace, answers):
        """Explain that another AgentKit project already opens its agents in workspace. An interactive run may switch
        to the project folder: returns None with answers["workspace"] = "." (go on). Otherwise returns exit code 4,
        printing the answers given so far so they are not lost."""
        c = self.console
        pdir = os.path.normpath(self.project.dir)
        c.head("Workspace conflict")
        for line in conflicts:
            c.say("  - " + line)
        c.say("")
        shared = any(line.endswith("already set up with agents opened in %s" % workspace) for line in conflicts)
        c.say("  %s share the agent files in %s, and each setup would overwrite the others'." % (
            "Several projects would" if shared else "Other projects may", workspace))
        moved = os.path.normcase(os.path.normpath(workspace)) != os.path.normcase(pdir)
        if shared and moved:
            c.say("  Agents opened in this project's folder still also load that project's guide from %s, until its "
                  "setup is re-run (AgentKit/agentkit.cmd in its folder) with its own project folder as the workspace."
                  % workspace)
        interactive = self.prompter.interactive and not self.args.yes
        if interactive and moved:
            # already set up in that shared workspace (an earlier --force): moving removes the blocks both projects
            # share there, so the other project's agents lose their root guide until its setup is re-run
            rel = self.state.manifest_workspace()
            here = shared and rel is not None and os.path.normcase(os.path.normpath(os.path.join(pdir, rel))) == \
                os.path.normcase(os.path.normpath(workspace))
            effect = (" This removes this project's agent files from %s, including the AGENTS.md/CLAUDE.md blocks the "
                      "other project's agents also read there, so re-run that project's setup afterwards." % workspace
                      if here else "")
            if self.prompter.yesno("Open your agents in this project's folder %s instead?%s (No = stop; nothing is "
                                   "changed)" % (pdir, effect), not here):
                answers["workspace"] = "."
                if not detect.workspace_conflicts(self.det, pdir):
                    return None
        if not moved:
            # the shared folder is this project's own folder (a plugin at its repository's root): only the other
            # project can move, so there is no workspace question to answer differently
            others = detect.setups_at(workspace, self.project)
            for qdir, names in others:
                c.say("  %s (%s) opens its agents in this project's own folder %s, so this project cannot move out of "
                      "its way. Re-run that project's setup (%s) and choose its own project folder as the workspace, "
                      "which moves its agent files out of %s; then run this setup again." % (
                          names[0], qdir, workspace, detect.rerun_command(qdir), workspace))
            names = ", ".join(n[0].rsplit(".", 1)[0] for _d, n in others) or "the other project"
            c.say("  Or pass --force to share the folder anyway: this setup then overwrites %s's root guide (%s) and "
                  "other agent files there with this project's." % (
                      names, ", ".join(detect.root_instruction_files(workspace)) or "AGENTS.md"))
            c.say("  To reuse your answers then, save this line as answers.json and run setup again with --answers "
                  "answers.json:")
            c.say("    " + json.dumps(answers))
            c.say("  Nothing was changed.")
            return 4
        c.say("  Open your agents in this project's folder instead: re-run setup and answer the workspace "
              "question with the project folder (or set \"workspace\": \".\" in an --answers file), or pass "
              "--force to share the workspace anyway.")
        if interactive:
            c.say("  To reuse your answers, save this line as answers.json and run setup again with --answers "
                  "answers.json (change \"workspace\" to \".\" for the project folder):")
            c.say("    " + json.dumps(answers))
        c.say("  Nothing was changed.")
        return 4

    def keep_kit_reports(self):
        """Uninstall: move the kit problems files (`uak problems`, already redacted; `uak report` until 7.7) and the
        Director's filed items out of AgentKit/.local/, which is about to be deleted (but for the snapshots), into
        AgentKit/.backup/kit-problems-<time>/, which uninstall
        keeps. The raw error logs are not kept. Returns that folder, project-relative, or "" when there was nothing."""
        local = self.state.local_dir
        try:
            files = []
            for folder in ("problems", "reports"):          # 7.8: problems/; reports/ until 7.7
                where = os.path.join(local, folder)
                files += [os.path.join(where, n) for n in sorted(os.listdir(where))
                          if n.endswith(".md")] if os.path.isdir(where) else []
            feedback = os.path.join(local, "kit-feedback.md")
            if os.path.isfile(feedback) and os.path.getsize(feedback):
                files.append(feedback)
            if not files:
                return ""
            dest = os.path.join(self.state.backup_dir, "kit-problems-" + time.strftime("%Y%m%d-%H%M%S"))
            util.ensure_dir(dest)
            for path in files:
                os.replace(path, os.path.join(dest, os.path.basename(path)))
        except OSError as exc:
            self.console.warn("Could not keep the kit problems files (%s); they are removed with AgentKit/.local/."
                              % exc)
            return ""
        return util.relposix(dest, self.project.dir)

    def leftover_hook_files(self, workspace_rel):
        """7.1, after an uninstall: [(file, how many lines)] for the hook and settings files of every agent the kit
        knows that still hold a line running this project's AgentKit/tools/uak, which is gone now. Setup left such
        a file alone for a reason (it is in version control and AgentKit's files were local, it has comments or is
        not valid JSON, or it is a whole file of AgentKit's that the owner changed), so it can only say so."""
        workspace = os.path.normpath(os.path.join(self.project.dir, workspace_rel))
        try:
            prefix = util.relposix(self.project.dir, workspace)
        except ValueError:
            prefix = "."
        prefix = "" if prefix == "." else prefix.rstrip("/") + "/"
        rels = []
        for adapter in (self.registry or {}).values():
            path = (adapter.get("hooks") or {}).get("path")
            for rel in ([path] if path else []) + ([generate.CLAUDE_LOCAL_SETTINGS] if adapter.id == "claude" else []):
                for where, launcher_prefix in ((rel, prefix), (prefix + rel, "")):
                    if (where, launcher_prefix) not in rels:
                        rels.append((where, launcher_prefix))
        found = []
        for rel, launcher_prefix in rels:
            text = util.read_text(os.path.join(workspace, *rel.split("/")))
            count = text_hook_lines(text, launcher_prefix) if text else 0
            if count and rel not in [f for f, _n in found]:
                found.append((rel, count))
        return found

    def warn_leftover_hooks(self, workspace_rel):
        left = self.leftover_hook_files(workspace_rel)
        if not left or os.path.isfile(os.path.join(self.state.dir, "tools", "uak")):
            return          # nothing left, or the program is still there (it is in version control and was left)
        c = self.console
        c.say("")
        c.say("IMPORTANT: hook lines that run AgentKit's program are still in %s:" % (
            "this file" if len(left) == 1 else "these files"))
        for rel, count in left:
            c.say("  %s (%d line%s)" % (rel, count, "" if count == 1 else "s"))
        c.say("  AgentKit/tools/uak is removed now, so these lines fail. Claude Code and Gemini CLI read a hook line "
              "that fails this way as \"block the call\": until you take the lines out, the agent may refuse "
              "every file edit and shell command. Setup left the file%s alone because it could not safely change "
              "%s (in version control while AgentKit's files were local, not plain JSON, or a file of AgentKit's "
              "that you changed). Open %s and delete every entry whose command runs `AgentKit/tools/uak ... hook` (a file named "
              "uak-agentkit.json holds nothing else: delete the whole file)."
              % ("" if len(left) == 1 else "s", "it" if len(left) == 1 else "them",
                 "it" if len(left) == 1 else "each one"))

    def finish_uninstall(self, plan, workspace_rel, lost=0, local=False, run=None):
        """lost: error groups not yet in a kit problems file (counted before the apply), which go with AgentKit/.local/.
        local: AgentKit's files were local (a local uninstall never deletes or changes a file in version control, the
        state files included); run: its localmode.LocalRun, which says which files it left and why."""
        c = self.console
        c.say("")
        for note in self.vcs_notes() + (run.notes if run is not None else []):
            c.warn(note)
        keep = [p for p in (self.state.project_json, self.state.manifest_json) if run is not None and
                util.relposix(p, os.path.join(self.project.dir, workspace_rel)) in run.versioned] if local else []
        kept = self.keep_kit_reports()
        notes = []
        if kept:
            names = os.listdir(os.path.join(self.project.dir, *kept.split("/")))
            text = "Kit problems files and filed kit problems were moved to %s/." % kept
            if any(n != "kit-feedback.md" for n in names):
                text += " The kit-problems-*.md files are redacted: give them to the kit maintainer, or delete them."
            if "kit-feedback.md" in names:
                text += (" kit-feedback.md is the Director's own list and is not redacted: read it and remove project, "
                         "path and user details before you pass it on, or delete it.")
            if self.det is not None and self.det.vcs in ("git", "perforce", "plastic"):
                text += (" AgentKit/.backup/ is no longer ignored by version control: delete what you do not need, "
                         "or leave it out when you add files.")
            notes.append(text)
        if lost:
            notes.append("%d kit error group(s) not yet in a kit problems file were removed with AgentKit/.local/."
                         % lost)
        snapshots, size = self.state.snapshots()
        if snapshots:
            text = ("Your `uak backup` snapshots were kept: %d file%s, %s, in AgentKit/.local/backups/. Each folder "
                    "there is named after its date and time and holds your files as they were. To get one back, copy "
                    "it from there, or set AgentKit up again and run `uak backup --restore <file>`. Delete the "
                    "folder when you no longer need it." % (snapshots, "" if snapshots == 1 else "s",
                                                            util.size_text(size)))
            if self.det is not None and self.det.vcs in ("git", "perforce", "plastic"):
                text += " It is no longer ignored by version control: leave it out when you add files."
            notes.append(text)
        if plan.entries:
            # things we could not remove (damaged markers, unparsable files): keep tracking them
            if self.state.manifest_json not in keep:
                self.state.save_manifest(plan.entries, workspace_rel)
            if os.path.lexists(self.state.project_json) and self.state.project_json not in keep:
                util.vcs_remove(self.state.project_json, None if local else self.vcs())
            self.state.remove_local()
            c.say("AgentKit was removed except for %d item(s) it could not safely remove (see the ? lines above). "
                  "AgentKit/manifest.json still lists them: fix them and run --uninstall again."
                  % len(plan.entries))
        else:
            self.state.remove_state_files(keep)
            c.say("AgentKit was removed. Your AgentKit/custom/ folder %s kept." % (
                "and setup's own copies of files it changed, in AgentKit/.backup/, were"
                if os.path.isdir(self.state.backup_dir) else "was"))
        if keep:
            c.say("%s %s in %s, so %s left as %s (a local uninstall never deletes or changes a file in version "
                  "control)." % (" and ".join(util.relposix(p, self.project.dir) for p in keep),
                                 "are" if len(keep) > 1 else "is", wizard.VCS_NAMES.get(self.det.vcs, self.det.vcs),
                                 "they were" if len(keep) > 1 else "it was", "they are" if len(keep) > 1 else "it is"))
        for note in notes:
            c.say(note)
        self.warn_leftover_hooks(workspace_rel)
        return 0

    def unopened_rel(self):
        """Project-relative paths of files written without being opened in Perforce: this run's, plus earlier
        runs' that are still not opened (AgentKit/.local/machine.json), for uak doctor and the next online run."""
        out = []
        vcs = self._vcs
        for path in (vcs.unopened if vcs is not None else []) + self.state.machine_list("unopened"):
            rel = util.relposix(path, self.project.dir) if os.path.isabs(path) else path
            if rel in self.opened_now:
                continue        # this run opened it (reopen_unopened, share_local_files): it leaves the list
            if rel not in out and os.path.exists(os.path.join(self.project.dir, *rel.split("/"))):
                out.append(rel)
        return out

    def reopen_unopened(self):
        """An online Perforce run opens the files an earlier offline run wrote (they are unchanged, so the Writer
        did not touch them): `p4 add` on each, and `p4 edit` on a file already in the depot that the offline run
        changed (it cleared the read-only bit to write it; a read-only copy is the synced one, unchanged, and there is
        nothing to open). What is opened, or needs nothing, leaves the list; the rest stays for `uak doctor`."""
        vcs = self._vcs
        pending = self.state.machine_list("unopened")
        if vcs is None or vcs.offline or not pending:
            return
        opened = 0
        for rel in pending:
            full = os.path.join(self.project.dir, *rel.split("/"))
            if not os.path.isfile(full):
                continue
            ok = vcs._p4(full, "add")
            if ok and "can't add existing" in (vcs.text or ""):
                # already in the depot (p4 add only warns): open it for edit only if the offline run changed it
                if not os.access(full, os.W_OK):
                    self.opened_now.add(rel)        # the synced copy, unchanged: nothing to open
                    continue
                ok = vcs._p4(full, "edit")
            elif not ok and os.path.isfile(full):
                ok = vcs._p4(full, "edit")
            if ok:
                opened += 1
                self.opened_now.add(rel)
        if vcs.unopened:
            self.console.warn("Perforce: %d file(s) from an earlier offline setup still could not be opened; see "
                              "Notes." % len(vcs.unopened))
        elif opened:
            self.console.say("Perforce: opened %d file(s) an earlier offline or interrupted setup had written."
                             % opened)

    def vcs_notes(self):
        """What the Perforce helper could not open this run (offline, connection or login failure), as notes."""
        vcs = self._vcs
        found = list(vcs_mod.P4_NOTES)          # 7.92: the workspace setup found for this folder
        if vcs is None or not vcs.unopened:
            return found
        shown = vcs.unopened[:8]
        more = len(vcs.unopened) - len(shown)
        return found + ["Perforce: %d file(s) were written or deleted without being opened in a changelist (%s): %s%s. %s."
                % (len(vcs.unopened), vcs.offline_reason or "p4 failed", ", ".join(
                    util.relposix(x, self.project.dir) if os.path.isabs(x) else x for x in shown),
                   " and %d more" % more if more > 0 else "", RECONCILE_HOW)]

    def seal_new_rules(self, plan):
        """10.3: a setup that has just made ALL of the project's rule files (the 15 switches, each on, and the empty
        lists) keeps them as the accepted copy in the app's folder when no copy exists for this project yet (creating
        the folder if needed so CLI-only Windows, macOS and Linux setups get the same wall). From then on a change to
        those files that the owner did not make in the app (or accept with `uak rules --accept`) cannot make the rules
        looser. Rule files that were there before are the owner's to look at first."""
        try:
            home = projects.app_home()
            if os.path.isfile(hookrules.seal_path(self.project.dir, home)):
                return
            made = set(a.path.replace("\\", "/").lower() for a in plan.actions if a.op == "create")
            want = ["agentkit/custom/%s/%s.json" % (hookrules.RULES_DIR, r) for r in hookrules.RULE_IDS] + \
                ["agentkit/custom/%s" % hookrules.CUSTOM_FILE]
            if all(any(m.endswith(w) for m in made) for w in want):
                hookrules.write_seal(self.project.dir, home, set(), {})
        except (OSError, ValueError):
            pass                    # (the app's folder is not writable: the page keeps the copy later)

    def rule_file_notes(self):
        """10.3: what is wrong with the project's rule files, said at every setup run (10.2 said it only in `uak
        doctor`, while a comma too many in hooks.json had switched every list of the owner's off)."""
        notes = []
        try:
            _lists, problem = hookrules.read_custom(self.project.dir)
            if problem:
                notes.append("Warning: " + problem + " Open it and put it right, or use the UE AgentKit app "
                                                     "(More, Project rules).")
            for row in hookrules.read_switches(self.project.dir) or []:
                if row["problem"]:
                    notes.append("Warning: AgentKit/custom/%s/%s.json: %s" % (hookrules.RULES_DIR, row["id"],
                                                                              row["problem"]))
        except (OSError, ValueError):
            pass
        return notes

    def finish(self, result, enabled, workspace, nested=()):
        c = self.console
        notes = ["Detected change since the last setup: " + text for text in self.redetected]
        notes += list(result.notes) + ["Warning: " + text for text in nested] + self.vcs_notes()
        notes += self.rule_file_notes()
        notes += self.local_mode_notes(workspace, result.facts) if result.facts.get("vcs_local") else self.local_notes
        if util.ENCODING_CHANGED:
            # 6.9: such a file used to stop setup with a Python error listing
            notes.append("Saved as UTF-8 now: %s. %s in an old text format (not UTF-8) that cannot hold some of "
                         "the characters in AgentKit's lines; your own text in %s is unchanged."
                         % (", ".join(util.ENCODING_CHANGED), "It was" if len(util.ENCODING_CHANGED) == 1 else
                            "They were", "it" if len(util.ENCODING_CHANGED) == 1 else "them"))
        if notes:
            c.head("Notes")
            for note in notes:
                c.say("  - " + note)
        if result.snippets:
            c.head("Add these by hand (these agents only read MCP servers from your user settings)")
            for title, snippet in result.snippets:
                c.say("  " + title)
                for line in snippet.splitlines():
                    c.say("    " + line)
        c.head("Done")
        f = result.facts
        c.say("  Agents: %s" % (", ".join(a.name for a in enabled.values()) or "none (AGENTS.md only)"))
        c.say("  Specialists: %s" % ", ".join("uak-" + r.id for r in result.roster.specialists))
        c.say("  Open your agent in: %s" % workspace)
        if f.get("bp_only"):        # nothing to compile in a Blueprint-only project
            c.say("  Try: \"Read %s, then list the project's maps and main Blueprints and summarize how the "
                  "game is put together.\"" % f.get("root_guide", "AGENTS.md"))
        else:
            c.say("  Try: \"Read %s, then build the project and summarize any errors.\"" % f.get("root_guide", "AGENTS.md"))
        c.say("  Re-run any time: %s" % os.path.join(self.state.dir, "agentkit.cmd" if util.IS_WINDOWS else "agentkit"))
        c.say("  Health check: %s doctor" % (f["paths"]["uak_cmd"] if util.IS_WINDOWS else f["paths"]["uak"]))
        if self.kit_report_waiting():
            c.say("  Kit problems recorded: run `%s problems` and give the file to the kit maintainer."
                  % (f["paths"]["uak_cmd"] if util.IS_WINDOWS else f["paths"]["uak"]))

    def kit_report_counts(self):
        """(error groups, filed items) not yet in a `uak problems` file, by the project's own uak.py, loaded the same way
        as for kit_report_waiting; (0, 0) when it cannot tell."""
        counts = _project_uak_call(self.state.dir, lambda uak: uak.unreported_counts(uak.Project(self.project.dir)))
        try:
            return int(counts[0]), int(counts[1])
        except (TypeError, ValueError, IndexError):
            return 0, 0

    def uninstall_question(self, prompter, question):
        """The uninstall yes/no, with the kit-problems reminder first while something is not yet reported (the
        uninstall removes AgentKit/.local/ with uak's error logs), and a line about the snapshots, which stay. That
        the task history goes is not said: the owner's choice."""
        if self.kit_report_waiting():
            self.console.say("Kit problems recorded: run `%s problems` first to keep them for the kit maintainer."
                             % os.path.join(self.state.dir, "tools", "uak.cmd" if util.IS_WINDOWS else "uak"))
        snapshots, size = self.state.snapshots()
        if snapshots:
            self.console.say("Your `uak backup` snapshots (%d file%s, %s) stay in AgentKit/.local/backups/."
                             % (snapshots, "" if snapshots == 1 else "s", util.size_text(size)))
        return prompter.yesno(question, False)

    def kit_report_waiting(self):
        """True when `uak start` and `uak doctor` would print the kit-problems reminder: error groups or filed items
        not yet in a `uak problems` file. The rule is the project's own AgentKit/tools/uak.py (just written), loaded here
        without running anything: importing it only defines things, and report_reminder only reads AgentKit/.local.
        No __pycache__ is written into the project. Any failure just leaves the reminder out."""
        return bool(_project_uak_call(self.state.dir, lambda uak: uak.report_reminder(uak.Project(self.project.dir))))

    def run_doctor(self, answers):
        workspace = profile.workspace_dir(self.det, answers)
        problem = profile.workspace_problem(self.det, answers)
        if problem:
            self.console.warn(problem)
        self.hooks_unready = []
        if self.files_local(answers) and self.state.machine_list("mcp_not_written"):
            # local files: the agents' MCP files the last run left alone because they are in version control
            self.local_facts = OrderedDict(self.local_facts or {})
            self.local_facts["mcp_versioned"] = self.state.machine_list("mcp_not_written")
        self.find_guide_outside(workspace)
        try:
            enabled, result = self.build(answers)
        except CONTENT_ERRORS as exc:
            # 7.1: a mistake in AgentKit/custom/ (or in an answer) is a finding, not the end of the check
            entries = self.state.manifest_entries(workspace, self.outside_paths())
            self.state_warnings()
            self.console.head("Doctor")
            doctor.run_without_texts(self.det, workspace, entries, self.console, content_problem(exc),
                                     vcs=self.vcs(), more_notes=self.doctor_safety_notes())
            return 1
        entries = self.state.manifest_entries(workspace, self.outside_paths())
        # local files: the hook files the last setup run on this computer left alone because they are in version
        # control (machine.json, the record `uak doctor` reads too; "agent (file)"); a run says so, and so does this
        # check. Such a file is not looked at below: whatever it holds, a run would not write AgentKit's lines to it.
        missed = self.state.machine_list("hooks_not_installed") if self.files_local(answers) and \
            result.facts.get("hooks_wanted", True) else []
        versioned = [m[m.index("(") + 1:-1] for m in missed if "(" in m and m.endswith(")")]
        # hook files a setup run could not change, or that switch the hooks off (as a run would find them)
        self.hooks_unready = self.unready_hooks(self.writer(workspace, self.files_local(answers)), result, entries,
                                                skip=versioned)
        if self.hooks_unready:
            enabled, result = self.build(answers)
        self.state_warnings()
        self.console.head("Doctor")
        for text in result.roster.warnings:
            self.console.warn(text)
        link_notes = [n for n in result.notes if n.startswith(("Editor MCP port mismatch", "Editor MCP port clash",
                                                               "Editor link:"))]
        # the agent by its name, as the run's own note has it ("Gemini CLI (.gemini/settings.json)")
        names = dict((i, n) for i, n, _p in result.hook_files)
        local_notes = ["Tool hooks NOT installed for %s: that settings file is in version control, and with "
                       "AgentKit's files local setup never changes a file in version control. That agent relies on "
                       "the rule text alone (or use shared files: --vcs-files shared)."
                       % (names.get(m.split(" ", 1)[0], m.split(" ", 1)[0]) + m[len(m.split(" ", 1)[0]):])
                       for m in missed]
        report = doctor.run(self.det, result.facts, enabled, result.roster, workspace, entries, self.console,
                            vcs=self.vcs(), link_notes=link_notes, fine_notes=result.fine_notes,
                            more_notes=self.doctor_safety_notes() +
                            generate.unready_notes(self.hooks_unready) + local_notes +
                            ([self.gemini_note(answers)] if self.gemini_note(answers) else []))
        return 1 if report.failed else 0


def _project_uak_call(state_dir, fn):
    """fn(module) for the project's own AgentKit/tools/uak.py, loaded without running anything (importing it only
    defines things) and without writing __pycache__ into the project; None when it is missing, old, edited or broken."""
    path = os.path.join(state_dir, "tools", "uak_main.py")     # 6.8: the program (uak.py only starts it)
    if not os.path.isfile(path):
        path = os.path.join(state_dir, "tools", "uak.py")       # a project of 6.7 or older
    if not os.path.isfile(path):
        return None
    no_bytecode = sys.dont_write_bytecode
    try:
        import importlib.util
        sys.dont_write_bytecode = True
        spec = importlib.util.spec_from_file_location("agentkit_project_uak", path)
        uak = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(uak)
        return fn(uak)
    except Exception:  # noqa: BLE001 - an old, edited or broken uak.py only costs what it would have said
        return None
    finally:
        sys.dont_write_bytecode = no_bytecode


def list_agents(registry, workspace, console):
    console.head("Supported agents (id: name - capabilities)")
    for a in registry.values():
        mark = "*" if a.installed(workspace) else " "
        console.say(" %s %-13s %s [tier %s] - %s" % (mark, a.id, a.name, a.get("tier", "?"), ", ".join(a.capabilities())))
        if a.get("list_note"):
            console.say("   %-13s note: %s" % ("", a.get("list_note")))
    console.say("\n  * = detected on this machine/project. Add more with AgentKit/custom/adapters/<id>.json")


def run(args, console, prompter, script_path):
    s = Session(args, console, prompter, script_path)
    console.say("UE AgentKit %s" % VERSION)
    if args.list_agents:
        # 7.1: the list needs no project: without one it shows the kit's own agents and what this computer has
        base = start_dir(args, script_path)
        found, problem = detect.find_projects(base)
        if not found or problem:
            list_agents(adapters_mod.load_registry(None, console), base, console)
            console.say("  No Unreal project in %s: the marks show what is installed on this computer only." % base)
            return 0
    s.project = pick_project(args, script_path, prompter, console)
    if s.project is None:
        return 2
    if s.project.problem:
        console.say("Cannot read %s: %s. Setup needs that file to know the project, so nothing was changed. Fix the "
                    "file (or get a good copy back from version control), then run setup again."
                    % (s.project.path, s.project.problem))
        return 2
    s.state = State(s.project.dir)
    if args.engine and detect.resolve_engine(s.project, args.engine)[0] is None:
        # 7.1: a typo in --engine used to make a re-run forget the engine without a word (every text then said
        # "engine unknown"). The option is ignored, with a plain line: the engine saved for this computer is used
        # again, or setup looks for one as it does without the option.
        problems = detect.engine_version_problems(s.project, args.engine)
        for path, why in problems:
            console.warn("Could not read the engine's version from %s: %s. Setup cannot use that engine folder until "
                         "the file is repaired (Epic Games Launcher: Verify; or get the file back from version "
                         "control)." % (path, why))
        console.warn("--engine %s is not used: %s. Setup goes on without the option: it uses the engine saved for "
                     "this computer, or looks for the project's engine itself. Check the path (it is the folder "
                     "that holds Engine/) and run setup again if the engine below is not the one you meant."
                     % (args.engine, "its version file cannot be read" if problems else
                        "that folder is not an Unreal Engine folder (setup looks for Engine/Build/Build.version "
                        "in it)"))
        args.engine = None
    engine_root = args.engine
    if detect.resolve_engine(s.project, args.engine)[0] is None:
        engine_root = s.saved_engine() or args.engine
    detect.OFFLINE = s.offline()        # never probe p4 for the workspace root when offline
    s.det = detect.detect(s.project, engine_root)
    s.fix_vcs()
    if s.det.engine is None:
        for path, why in detect.engine_version_problems(s.project, engine_root):
            console.warn("Could not read the engine's version from %s: %s. Setup cannot use that engine folder until "
                         "the file is repaired (Epic Games Launcher: Verify; or get the file back from version "
                         "control), so it goes on without an engine." % (path, why))
        console.warn("Could not find the engine for %s (EngineAssociation %r)." % (s.project.filename, s.project.association))
        if prompter.interactive and not args.yes:
            root = prompter.text("Engine root folder (contains Engine/), or Enter to continue without", "")
            if root:
                s.det = detect.detect(s.project, root)
    if s.det.engine is not None and s.det.engine.version_problem:
        console.warn("Could not read the engine's version from %s: %s. Setup goes on as if the version were unknown, "
                     "so the texts name no engine version and the editor link may be chosen wrongly. Repair that file "
                     "(Epic Games Launcher: Verify; or get the file back from version control), then run setup "
                     "again." % (s.det.engine.version_file, s.det.engine.version_problem))
    s.state.vcs = s.vcs()       # project.json / manifest.json get the same p4 edit/add/delete as generated files
    s.registry = adapters_mod.load_registry(s.state.custom_dir, console)
    if args.list_agents:
        list_agents(s.registry, s.det.workspace, console)
        return 0
    describe(s.det, console)
    if args.detect:
        return 0
    try:
        s.state.check_downgrade(args.force)
        answers, first_run = s.initial_answers()
        return dispatch(s, args, prompter, answers, first_run)
    except StateError as exc:       # damaged state files (also when apply/doctor read the manifest)
        console.say(str(exc))
        return 3
    except CONTENT_ERRORS as exc:
        # 7.1: a mistake in AgentKit/custom/ (or an answer) used to end setup with a Python error listing
        console.say("")
        console.say(content_problem(exc))
        console.say("Nothing was changed. (Removing AgentKit still works: run setup with --uninstall.)")
        return 3


def dispatch(s, args, prompter, answers, first_run):
    """Doctor, uninstall, wizard / re-run menu, then apply (run() turns a StateError from any of them into exit 3)."""
    if args.doctor:
        return s.run_doctor(answers)
    no_terminal = not getattr(prompter, "terminal", prompter.interactive) and not args.yes
    if args.uninstall:
        if no_terminal and not (args.dry_run or args.diff):
            # 7.1: `echo n | setup --uninstall` removed everything: without a terminal nobody was asked
            s.console.say(NO_TERMINAL_UNINSTALL)
            return 1
        if prompter.interactive and not args.yes and not s.uninstall_question(
                prompter, "Remove all AgentKit-generated files, blocks and settings from this project?"):
            return 1
        return s.apply(answers, uninstall=True)
    if no_terminal:
        s.console.say("")
        s.console.say(NO_TERMINAL)         # 7.1: said once, instead of skipping the questions without a word
    flags_only = bool(args.agents is not None or args.add_agent or args.remove_agent or args.delegation or
                      args.spawn_agents or args.hooks is not None or args.bridge_activation or
                      args.graph_plugin is not None or args.vcs_files or args.readonly_mcp is not None or
                      args.readonly_editor_mcp is not None or args.overlay is not None or args.editor_port is not None)
    if not args.yes and not flags_only and prompter.interactive:
        if first_run:
            answers = s.quick_wizard(answers)
        else:
            pick, answers = s.rerun_menu(answers)
            if pick == "quit":
                return 0
            if pick in ("doctor", "uninstall"):
                # as --doctor and --uninstall: the last applied setup's mode, never a waiting switch to local files
                answers["vcs_files"] = s.followed_vcs_files()
            if pick == "doctor":
                return s.run_doctor(answers)
            if pick == "uninstall":
                if not s.uninstall_question(prompter, "Remove all AgentKit-generated files, blocks and settings?"):
                    return 1
                return s.apply(answers, uninstall=True)
    return s.apply(answers)


def main(argv=None, script_path=None, stdin=None, stdout=None):
    argv = sys.argv[1:] if argv is None else argv
    args = parse_args(argv)
    if args.app:                    # 9.0: the app, a window of its own (agentkit/app.py)
        from agentkit import app
        return app.main(args, script_path)
    if args.pipe_ui:                # 9.0: setup run by the app, questions and answers as JSON lines
        return gui.run_pipe(args, script_path)
    console = util.Console(stdout, quiet=args.quiet)
    interactive = (stdin or sys.stdin).isatty() if stdin is None else True
    if stdin is None and stdout is None and gui.wanted(args, argv, interactive):
        # 7.92: the setup window (the same setup and questions; None: it could not open, so the console asks)
        code = gui.run(args, script_path, "UE AgentKit %s setup" % VERSION)
        if code is not None:
            return code
        console.say("(The setup window could not open: it needs a Python with tkinter, which python.org's Python has. "
                    "This time setup asks its questions here.)")
    prompter = wizard.Prompter(console, interactive=interactive and not args.yes, stdin=stdin, terminal=interactive)
    code = 1
    try:
        code = run(args, console, prompter, script_path)
    except (KeyboardInterrupt, EOFError):
        console.say("\nCancelled; nothing further was changed.")
        code = 130
    finally:
        if os.environ.get("UAK_PAUSE") == "1" and sys.stdin.isatty():
            try:
                input("\nPress Enter to close this window...")
            except (EOFError, KeyboardInterrupt):
                pass
    return code
