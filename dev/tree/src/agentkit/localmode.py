"""Local mode (answers["vcs_files"] local): AgentKit's files stay on this computer.

Setup never adds, checks out, deletes, reverts or submits anything then, and never changes a file that is in version
control. Which files are in version control is asked, read-only, of the tool itself (`git ls-files`, `p4 fstat`):
when it answers, its answer alone decides (never a file's read-only bit). When it cannot answer (Plastic always;
Perforce offline, unreachable or not logged in; git without a git CLI), only a run whose last applied setup was local
may guess: AgentKit's own files are local, every other existing file is left alone.

Switching from shared to local takes two steps. Step 1 (while any of AgentKit's own files is still in version control
or opened in it) changes nothing in the project: it saves the request in AgentKit/.local/machine.json, writes the
lists for the commands that take the files out of version control (keeping the local copies) and says what to do.
Step 2 (a later run, once none of them is in version control any more) sets up local mode; AgentKit's old entries in
team files that are still in version control are left there and no longer managed, and AgentKit's own files that
Perforce left read-only are made writable.

A file AgentKit created that holds only part of AgentKit's output (a block, JSON keys) and is in version control is
AgentKit's own only while the versioned copy holds AgentKit's part and nothing else: one the team added its own entries
to, or replaced with its own file, is the team's (left in version control, never in the removal lists).
"""

import os
import stat
from collections import OrderedDict

from agentkit import adapters as adapters_mod, editorlink, formats, generate, util, vcs as vcs_mod, wizard
from agentkit.outputs import FileOut
from agentkit.writer import Writer, versioned_path

# version-control config files: the team's even when AgentKit created them (the team may have added lines since), so
# they are never in the list of AgentKit's own files to take out of version control
VCS_CONFIG_NAMES = (".gitignore", ".gitattributes", ".p4ignore", "ignore.conf")
# Claude Code's personal files (it keeps them out of version control itself): a guess never counts them as versioned
PERSONAL_FILES = (generate.CLAUDE_LOCAL_SETTINGS, "CLAUDE.local.md")
REQUEST_KEY = "vcs_files_requested"
NEVER_GUESS = ("Setup never guesses that AgentKit's files left version control: it asks.")


GEMINI_SETTINGS = ".gemini/settings.json"
GEMINI_LINES = ".local/gemini-settings-lines.json"     # in the AgentKit folder: the entries setup could not add


def gemini_context_files(raw):
    """The file names a Gemini CLI settings file (its bytes) tells Gemini CLI to load as context:
    "context": {"fileName": "X" or ["X", ...]}; [] when it names none or cannot be read."""
    try:
        doc = formats.JsonDoc(util.decode(raw)[0]) if raw is not None else None
        names = doc.get(["context", "fileName"]) if doc is not None else None
    except (ValueError, TypeError, AttributeError, RecursionError):
        return []
    if isinstance(names, str):
        return [names]
    return [n for n in names if isinstance(n, str)] if isinstance(names, list) else []


def settings_fragment(outs):
    """The JSON object that holds what `outs` (the JSON outputs of one settings file) would add to it: the lines
    the owner adds by hand to a file setup does not change."""
    doc = OrderedDict()
    for o in outs:
        key = list(getattr(o, "json_key", None) or [])
        if not key:
            continue
        node = doc
        for part in key[:-1]:
            node = node.setdefault(part, OrderedDict())
            if not isinstance(node, dict):
                break
        else:
            if hasattr(o, "items"):
                node[key[-1]] = list(node.get(key[-1]) or []) + [i for i in o.items
                                                                 if i not in (node.get(key[-1]) or [])]
            elif hasattr(o, "value"):
                node[key[-1]] = o.value
    return doc


class Answer(object):
    """What version control said: states {rel: {"depot", "action", "have", "change", "behind"}} for the files in it or
    opened in it, or None when it could not be asked (`why`)."""

    def __init__(self, states, why=""):
        self.states = states
        self.why = why

    @property
    def known(self):
        return self.states is not None

    def depot(self, rel):
        return bool(self.known and (self.states.get(rel) or {}).get("depot"))

    def action(self, rel):
        return (self.states.get(rel) or {}).get("action", "") if self.known else ""

    def have(self, rel):
        return bool(self.known and (self.states.get(rel) or {}).get("have"))

    def behind(self, rel):
        """Perforce: synced here at an older revision than the depot's head (a teammate submitted a newer one)."""
        return bool(self.known and (self.states.get(rel) or {}).get("behind"))

    def change(self, rel):
        """The changelist a Perforce file is opened in ("default" or a number), or ""."""
        return (self.states.get(rel) or {}).get("change", "") if self.known else ""


def ask(session, workspace, files, dirs):
    """Answer for `files` and everything below `dirs` (workspace-relative), from the project's version control."""
    kind = session.det.vcs
    if kind == "git":
        states, why = vcs_mod.git_states(workspace, files, dirs)
    elif kind == "perforce":
        if session.offline():
            return Answer(None, "setup was run with --offline or UAK_OFFLINE")
        states, why = vcs_mod.p4_states(workspace, files, dirs, start=session.project.dir)
    elif kind == "plastic":
        return Answer(None, "setup does not ask Plastic (it never calls cm)")
    else:
        return Answer({})
    return Answer(states, why)


def p4_where(folder, lead="Run the p4 commands below"):
    """Where printed p4 commands run: only where p4 uses this workspace (its P4CONFIG file, or the P4V connection's
    settings), not from any new command prompt. No closing punctuation."""
    return ("%s in a command prompt in %s (for example in P4V: right-click the workspace folder > Open Command Window "
            "Here), so that p4 uses this workspace" % (lead, folder))


def owned_paths(old):
    """Paths of the files AgentKit created (manifest kind file, or an entry of a file it created)."""
    return set(e["path"] for e in old if e.get("kind") == "file" or e.get("created_file"))


def entry_present(e, raw):
    """True while AgentKit's part of manifest entry `e` is still in the file whose bytes are `raw`: the .uproject
    still enables the plugin, the ini key still holds AgentKit's value, the block markers are there, the JSON value
    or list items are there."""
    if raw is None:
        return False
    try:
        text = util.decode(raw)[0]
        kind = e.get("kind")
        if kind == "block":
            return formats.find_block(text, e.get("style", "md"), e["id"]) is not None
        if kind == "uplugin":
            return bool(formats.UprojectDoc(raw).plugin_state(e["name"]))
        if kind == "ini":
            return formats.IniDoc(raw).get(e["section"], e["key"]) == e.get("value")
        if kind == "json":
            value = formats.JsonDoc(text).get(e["key"])
            return value is not None and util.sha(value) in (e.get("sha"), e.get("pending_sha"))
        if kind == "jsonlist":
            value = formats.JsonDoc(text).get(e["key"])
            return isinstance(value, list) and any(i in value for i in e.get("added") or [])
        if kind == "file":
            return True
    except (ValueError, KeyError, TypeError, AttributeError):
        return True         # cannot tell: say it may still be there
    return False


def describe_entries(entries):
    """What AgentKit's entries in one file are, in plain words."""
    plugins = [e["name"] for e in entries if e.get("kind") == "uplugin"]
    keys = ["[%s] %s=%s" % (e["section"], e["key"], e.get("value")) for e in entries if e.get("kind") == "ini"]
    blocks = []
    for e in entries:
        if e.get("kind") == "block":
            begin, end = formats.marker_lines(e.get("style", "md"), e["id"])
            blocks.append("AgentKit's block, from `%s` to `%s`" % (begin.split(" (")[0].strip(), end.strip()))
    json_keys = ["/".join(e["key"]) for e in entries if e.get("kind") in ("json", "jsonlist")]
    out = []
    if plugins:
        out.append("plugin entr%s %s" % ("y" if len(plugins) == 1 else "ies", ", ".join(plugins)))
    if keys:
        out.append("ini key%s %s" % ("" if len(keys) == 1 else "s", ", ".join(keys)))
    out.extend(blocks)
    if json_keys:
        shown = json_keys[:6]
        out.append("AgentKit's entries under %s%s" % (", ".join(shown), " and %d more" % (len(json_keys) - 6)
                                                       if len(json_keys) > 6 else ""))
    return "; ".join(out) or "AgentKit's entries"


class _Probe(Writer):
    """A Writer that plans against given bytes instead of the file on disk (holds_more)."""

    def __init__(self, root, raw):
        Writer.__init__(self, root)
        self._raw = raw

    def _read_bytes(self, rel):
        return self._raw


def holds_more(workspace, rel, entries, raw):
    """True when the file whose bytes are `raw` still holds something once AgentKit's entries are taken out of it
    (the team's own notes, MCP servers, permissions, ignore lines, ...): what the Writer would do on an uninstall."""
    entries = [OrderedDict(e, created_file=True) for e in entries]
    try:
        plan = _Probe(workspace, raw).plan([], entries)
    except Exception:  # noqa: BLE001 - cannot tell: keep it (never take team content out of version control)
        return True
    return not any(a.path == rel and a.op == "delete" for a in plan.actions)


def plural(n, one, many):
    return one if n == 1 else many


def kit_files_are(n):
    """"1 of AgentKit's files is" / "N of AgentKit's files are"."""
    return "%d of AgentKit's files %s" % (n, plural(n, "is", "are"))


class LocalRun(object):
    """One local-mode run: asks version control, decides (go on, step 1, mixed modes, cannot check), then sets aside
    the files in version control and says why."""

    def __init__(self, session, workspace, facts, uninstall=False):
        self.s = session
        self.c = session.console
        self.args = session.args
        self.workspace = workspace
        self.uninstall = uninstall
        self.kind = session.det.vcs
        self.name = wizard.VCS_NAMES.get(self.kind, self.kind)
        self.ak = facts["paths"]["agentkit"]
        prefix = facts["paths"]["project"]
        self.kit_dirs = [self.ak] + [prefix + d for d in editorlink.KIT_PLUGIN_DIRS]
        self.state_rel = []
        for path in (session.state.project_json, session.state.manifest_json):
            try:
                self.state_rel.append(util.relposix(path, workspace))
            except ValueError:
                pass
        self.answer = Answer({})
        self.owned = set()
        self.versioned = set()          # existing files left alone (in version control, or guessed to be)
        self.guessed = False            # versioned is a guess (the tool could not be asked)
        self.step2 = False              # this run finishes a switch from shared files
        self.notes = []
        self.skips = []                 # (path, why) skip lines
        self.hooks_missed = []          # [(agent id, path)] whose hook file is in version control
        # files AgentKit created that version control holds as the team's file: "absent" (AgentKit's part is not in
        # the versioned copy: the team put its own file there) or "team" (the team added its own entries to it)
        self.team_files = OrderedDict()
        self.unreadable = []            # created files holding AgentKit's part whose versioned copy could not be read
        self._p4_dir = None

    # -- helpers ---------------------------------------------------------------------------------------------------
    def full(self, rel):
        return os.path.join(self.workspace, *rel.split("/"))

    def under_kit(self, rel):
        return any(rel.startswith(d) for d in self.kit_dirs)

    def mine(self, rel):
        """One of AgentKit's own files: created by it (never a version-control config file), in the AgentKit folder or
        its plugin folders, or its state files."""
        return ((rel in self.owned and rel.split("/")[-1] not in VCS_CONFIG_NAMES) or self.under_kit(rel) or
                rel in self.state_rel)

    def p4_folder(self):
        """The folder the printed p4 commands run in (and setup's own p4 queries): where p4 finds this workspace's
        settings (vcs.p4_cwd)."""
        if self._p4_dir is None:
            self._p4_dir = vcs_mod.p4_cwd(self.s.project.dir, self.workspace)
        return self._p4_dir

    def p4_where(self, lead="Run the p4 commands below"):
        return p4_where(self.p4_folder(), lead)

    def read_local(self, rel):
        try:
            with open(self.full(rel), "rb") as f:
                return f.read()
        except (IOError, OSError):
            return None

    def versioned_bytes(self, rel):
        """What version control holds for `rel`, read-only: git's index (what the last checkout or pull put there), the
        synced Perforce file, or the depot's head revision (`p4 print -q`) when it is not synced here or the synced
        copy is an older revision. None when it cannot be read."""
        ans = self.answer
        if self.kind == "git":
            return vcs_mod.git_index_bytes(self.workspace, rel)
        if self.kind == "perforce":
            if (ans.have(rel) and not ans.behind(rel)) or not ans.depot(rel):
                return self.read_local(rel)
            return vcs_mod.p4_print(self.full(rel), self.p4_folder())
        return None

    def sort_team_files(self, old, guessed=False):
        """A file AgentKit created, that holds only part of AgentKit's output (a block, JSON keys, ...) and is in
        version control, is the team's file when the versioned copy holds none of AgentKit's part (the team put its
        own file there after AgentKit created one on this computer) or holds more than AgentKit's part (the team added
        its own entries to the shared setup's file). Such a file is not one of AgentKit's own files: it stays in
        version control, out of the lists that take files out of it, and is left alone like any team file. guessed:
        Plastic during a switch, which cannot be asked: the copy here is the checked-out one."""
        ans = self.answer
        by_path = OrderedDict()
        for e in old:
            by_path.setdefault(e["path"], []).append(e)
        for rel in sorted(self.owned):
            entries = by_path.get(rel) or []
            versioned = os.path.isfile(self.full(rel)) if guessed else ans.depot(rel)
            if (not versioned or self.under_kit(rel) or rel in self.state_rel or not entries or
                    rel.split("/")[-1] in VCS_CONFIG_NAMES or any(e.get("kind") == "file" for e in entries)):
                continue
            # Plastic (a switch: it cannot be asked) has the checked-out copy here
            raw = self.read_local(rel) if guessed else self.versioned_bytes(rel)
            if raw is None:
                self.unreadable.append(rel)
                continue        # cannot tell: it stays one of AgentKit's files
            if not any(entry_present(e, raw) for e in entries):
                self.team_files[rel] = "absent"
            elif holds_more(self.workspace, rel, entries, raw):
                self.team_files[rel] = "team"
            else:
                continue
            self.owned.discard(rel)

    def team_file_notes(self):
        """The note for files AgentKit created whose versioned copy is now the team's own file (AgentKit's part is
        not in it)."""
        absent = [r for r, k in self.team_files.items() if k == "absent"]
        if not absent:
            return
        text = ("AgentKit had created %s on this computer, but %s now holds your team's own %s (AgentKit's part is not "
                "in %s), so AgentKit left %s as %s and no longer manages %s." % (
                    ", ".join(absent), self.name, plural(len(absent), "file there", "files there"),
                    plural(len(absent), "it", "them"), plural(len(absent), "it", "them"),
                    plural(len(absent), "it is", "they are"), plural(len(absent), "it", "them")))
        stale = [r for r in absent if self.kind == "perforce" and not self.answer.have(r) and
                 os.path.isfile(self.full(r))]
        if stale:
            text += (" Your cop%s of %s %s still AgentKit's old one, which stops `p4 sync` from getting the team's "
                     "(\"can't clobber writable file\"). %s: `p4 sync -f %s` (it replaces your cop%s with the team's), "
                     "then run setup again." % (
                         plural(len(stale), "y", "ies"), ", ".join(stale), plural(len(stale), "is", "are"),
                         self.p4_where("Run this"), " ".join('"%s"' % self.full(r) for r in stale),
                         plural(len(stale), "y", "ies")))
        self.notes.append(text)

    def unlock(self):
        """After version control answered (never after a guess): AgentKit's own files that are not in it stay on this
        computer, so a read-only bit Perforce left on them (synced read-only by the shared setup and kept by
        `p4 delete -k`) is cleared, as agents and people edit them (AgentKit/custom/ above all). Returns how many."""
        if not self.answer.known or self.uninstall:
            return 0
        rels = set(self.kit_dir_files()) | set(r for r in self.owned if self.mine(r)) | set(self.state_rel)
        count = 0
        for rel in sorted(rels):
            if rel in self.answer.states or rel in self.versioned:
                continue
            full = self.full(rel)
            try:
                if os.path.islink(full) or not os.path.isfile(full):
                    continue
                mode = os.stat(full).st_mode
                if mode & stat.S_IWRITE:
                    continue
                os.chmod(full, mode | stat.S_IWRITE)
                count += 1
            except OSError:
                continue
        return count

    @property
    def last_local(self):
        return self.s.saved_vcs_files == "local"

    @property
    def switching(self):
        """shared (or set up before 5.6) -> local: an earlier setup's files may be in version control."""
        return self.s.state.exists() and not self.last_local

    def candidates(self, outputs, old):
        paths = set(o.path for o in outputs) | set(e["path"] for e in old) | set(self.state_rel)
        paths |= set(PERSONAL_FILES) | {generate.CLAUDE_GUIDE_RULE}
        return sorted(r for r in paths if isinstance(r, str) and not os.path.isabs(r) and not r.startswith("../")
                      and versioned_path(r) and os.path.isfile(self.full(r)))

    # -- the decision ----------------------------------------------------------------------------------------------
    def decide(self, outputs, old):
        """None to go on (self.versioned set), or the exit code of a run that changes nothing in the project."""
        self.owned = owned_paths(old)
        cands = self.candidates(outputs, old)
        dirs = [d for d in self.kit_dirs]
        # also the files this run would create: one in version control but not synced here yet (or deleted here) is
        # left alone like any versioned file, never created over the team's (a guess only goes by what exists)
        missing = sorted(set(o.path for o in outputs if isinstance(o.path, str) and not os.path.isabs(o.path) and
                             not o.path.startswith("../") and versioned_path(o.path) and not self.under_kit(o.path)
                             and not os.path.lexists(self.full(o.path))) - set(cands))
        self.answer = ans = ask(self.s, self.workspace, cands + missing, dirs)
        if ans.known:
            self.sort_team_files(old)
            tracked = set(ans.states)
            mine = sorted(r for r in tracked if self.mine(r) or (r in self.owned and ans.action(r) and
                                                                 not ans.depot(r)))
            if not self.uninstall and self.switching:
                if mine:
                    return self.step1(mine, old)
                self.step2 = True
            elif not self.uninstall and mine:
                return self.mixed(mine, old)
            self.versioned = tracked
            self.team_file_notes()
            return None
        if not self.uninstall and self.switching:
            if self.kind != "plastic":
                return self.cannot_check()
            self.sort_team_files(old, guessed=True)
            mine = [r for r in cands if self.mine(r)] + self.kit_dir_files()
            mine = sorted(set(mine))
            if not (self.s.request == "local" and self.confirmed()):
                return self.step1(mine, old, guessed=True)
            self.step2 = True
        self.guessed = True
        if self.step2:
            # Plastic, removal confirmed: AgentKit's own files left it; the team files (the shared setup's ignore.conf
            # included) still count as versioned
            self.versioned = set(r for r in cands if not (self.mine(r) or r in PERSONAL_FILES))
        else:
            # the last setup here was local: what AgentKit created, its folders and its state files are local; any
            # other existing file may be in version control and is left alone
            self.versioned = set(r for r in cands if not (r in self.owned or self.under_kit(r) or r in self.state_rel or
                                                           r in PERSONAL_FILES))
        return None

    def kit_dir_files(self):
        """Existing files in the AgentKit folder and its plugin folders (Plastic: what step 1 has to name)."""
        out = []
        for d in self.kit_dirs:
            top = self.full(d.rstrip("/"))
            for root, dirs, files in os.walk(top):
                dirs[:] = [x for x in dirs if x not in (".local", ".backup")]
                for n in files:
                    rel = util.relposix(os.path.join(root, n), self.workspace)
                    if versioned_path(rel):
                        out.append(rel)
        return out

    def confirmed(self):
        """Plastic cannot be asked: the human confirms the removal was checked in. --removal-checked-in says so (the
        only yes for a run without questions: --vcs-files local alone also starts step 1, so repeating that command
        never counts); an interactive run asks (default No)."""
        if getattr(self.args, "removal_checked_in", False):
            return True
        if self.s.prompter.interactive and not self.args.yes:
            return self.s.prompter.yesno("Did you check in the removal of AgentKit's files from Plastic (step 1, printed "
                                         "by the last run)?", False)
        return False

    def local_facts(self, enabled):
        """Facts for where AgentKit's guide goes, from what is in version control (see profile.build_facts)."""
        agents_md = "AGENTS.md" in self.versioned
        claude_md = "CLAUDE.md" in self.versioned
        facts = OrderedDict()
        if agents_md:
            facts["root_guide"] = self.ak + generate.LOCAL_GUIDE
            facts["root_guide_local"] = True
        if claude_md and "claude" in enabled:
            # Claude Code's part goes to a rule file; with it the root guide, unless the team's CLAUDE.md already
            # imports the AGENTS.md that holds it
            raw = self.versioned_bytes("CLAUDE.md")
            team = util.decode(raw)[0] if raw is not None else (util.read_text(self.full("CLAUDE.md")) or "")
            imports = any(line.strip() == "@AGENTS.md" for line in team.splitlines())
            facts["claude_rule"] = True
            facts["claude_rule_guide"] = agents_md or not imports
        label = "".join("`%s`, " % n for n in ("AGENTS.md", "CLAUDE.md") if n not in self.versioned)
        if label != "`AGENTS.md`, `CLAUDE.md`, ":
            facts["kit_root_files"] = label
        if generate.CLAUDE_LOCAL_SETTINGS in self.versioned and "claude" in enabled:
            # Claude Code's deny list and hooks are not written (that file is left alone): its text must not claim them
            facts["claude_hooks_missing"] = True
        # every agent whose hook file is in version control: local mode leaves that file alone, so that agent gets no
        # hooks, and the shared text must not count it among the agents that have them (generate.build)
        missed = []
        for aid, adapter in enabled.items():
            path = (adapter.get("hooks") or {}).get("path")
            if aid == "claude" and path:
                path = generate.CLAUDE_LOCAL_SETTINGS
            if path and path in self.versioned:
                missed.append(aid)
        if missed:
            facts["hooks_missing"] = missed
        # the agents' MCP files that are in version control: local mode leaves them alone, so a note may not say
        # that setup wrote or removed an entry there (editorlink.kept_connections)
        frozen = sorted(rel for rel, _fmt, _key, _agents in editorlink.enabled_client_specs(enabled)
                        if rel in self.versioned)
        if frozen:
            facts["mcp_versioned"] = frozen
        if "gemini" in enabled and GEMINI_SETTINGS in self.versioned:
            # 7.1: Gemini CLI loads AGENTS.md only when its settings name it ("context": {"fileName": [...]}); with
            # the team's settings file left alone it reads GEMINI.md and nothing else, so AgentKit's pointer goes
            # into GEMINI.md (generate.build), unless the team's settings already name an AGENTS.md that is AgentKit's
            raw = self.versioned_bytes(GEMINI_SETTINGS)
            if raw is None:
                raw = self.read_local(GEMINI_SETTINGS)
            facts["gemini_settings_left"] = True
            facts["gemini_reads_agents"] = "AGENTS.md" in gemini_context_files(raw)
            facts["gemini_pointer"] = bool(agents_md or not facts["gemini_reads_agents"])
        nested = generate.local_folder_files(self.versioned, self.ak)
        if nested:
            # a team's own Source/, Config/ or module AGENTS.md in version control: AgentKit's folder rules go to a file
            # of their own in AgentKit/folders/, which the guide names instead
            facts["nested_local"] = nested
        return facts

    # -- going on: set aside what is in version control -------------------------------------------------------------
    def why_left(self):
        if self.guessed and self.kind == "plastic":
            return ("left as it is in case it is in Plastic (setup does not ask Plastic, and local mode changes no file "
                    "in version control)")
        if self.guessed:
            return ("could not ask %s (%s): left as it is in case it is in %s (local mode changes no file in version "
                    "control)" % (self.name, self.answer.why, self.name))
        return ("in %s: left as it is (AgentKit's files are local, and local mode changes no file in version control)"
                % self.name)

    def filter(self, outputs, old, result):
        """Drop the outputs and old manifest entries of files left alone, with skip lines and notes. Old entries in
        those files are no longer AgentKit's to manage: dropped from the manifest, and the ones still in their files
        named once. Returns (outputs, old)."""
        left = self.versioned
        dropped_outs = [o for o in outputs if o.path in left]
        outputs = [o for o in outputs if o.path not in left]
        result.written = set(o.path for o in outputs)
        gone = [e for e in old if e["path"] in left]
        old = [e for e in old if e["path"] not in left]
        paths = set(o.path for o in dropped_outs) | set(e["path"] for e in gone)
        if result.facts.get("root_guide_local"):
            paths.add("AGENTS.md")
        if result.facts.get("claude_rule"):
            paths.add("CLAUDE.md")
        for path in sorted(paths):
            why = self.why_left()
            if self.answer.depot(path) and not self.answer.have(path) and not os.path.lexists(self.full(path)):
                why += "; not synced on this computer yet"
            self.skips.append((path, why))
        # entries an earlier setup left in files that are (now) in version control: say once which are still there
        remaining = OrderedDict()
        for e in gone:
            if self.mine(e["path"]) or self.team_files.get(e["path"]) == "absent":
                continue        # an "absent" team file: the copy here may still be AgentKit's old one (not synced)
            raw = None
            try:
                with open(self.full(e["path"]), "rb") as f:
                    raw = f.read()
            except (IOError, OSError):
                pass
            if entry_present(e, raw):
                remaining.setdefault(e["path"], []).append(e)
        if remaining:
            what = "; ".join("%s (%s)" % (p, describe_entries(es)) for p, es in remaining.items())
            plugins = [e["name"] for es in remaining.values() for e in es if e.get("kind") == "uplugin"]
            others = any(e.get("kind") != "uplugin" for es in remaining.values() for e in es)
            text = ("AgentKit no longer manages its entries in these files, which %s %s, and they stay as they are: %s."
                    % ("may be in" if self.guessed else "are in", self.name, what))
            if self.step2 and plugins:
                # the plugin folders already left version control with step 1: a teammate's editor misses them now
                text += (" Remove the .uproject plugin entr%s (%s) now, in a change of its own: AgentKit's plugin "
                         "folders are no longer in %s, so every teammate who syncs gets a message about missing "
                         "plugins when the editor opens." % (plural(len(plugins), "y", "ies"), ", ".join(plugins),
                                                             self.name))
                if others:
                    text += " Remove the other entries by hand once nobody on the team uses the shared setup."
            elif self.step2:
                text += " Remove them by hand once nobody on the team uses the shared setup."
            else:
                text += " Remove them by hand if nobody needs them"
                if plugins:
                    text += (" (a .uproject plugin entry must go once the plugin folders leave %s, or teammates' "
                             "editors report missing plugins)" % self.name)
                text += "."
            self.notes.append(text)
        mine_gone = sorted(set(e["path"] for e in gone if self.mine(e["path"])))
        mine_gone = [p for p in mine_gone if p not in self.state_rel]      # the state files: finish_uninstall says so
        if mine_gone and self.uninstall:
            one = len(mine_gone) == 1
            self.notes.append("Left in %s and not removed, because a local uninstall never deletes or changes a file "
                              "in version control: %s. %s probably submitted by a teammate's shared setup; remove %s "
                              "through %s if the team no longer uses %s."
                              % (self.name, ", ".join(mine_gone[:8]) + (" and %d more" % (len(mine_gone) - 8)
                                                                         if len(mine_gone) > 8 else ""),
                                 "It was" if one else "They were", "it" if one else "them", self.name,
                                 "it" if one else "them"))
        if not self.uninstall:
            self.untouched_notes(dropped_outs, result)
        return outputs, old

    def untouched_notes(self, dropped, result):
        """Notes for files AgentKit would write that are left alone: where its guide went instead, hooks not
        installed, the Plastic ignore lines."""
        paths = set(o.path for o in dropped)
        facts = result.facts
        enabled = self.s.enabled_ids
        if "ignore.conf" in paths and any(getattr(o, "block_id", "") == "agentkit-local" for o in dropped):
            # the private ignore.conf could not be written: hand over its lines instead
            rel = self.ak + generate.LOCAL_PLASTIC_LINES
            content = next(o.content for o in dropped if o.path == "ignore.conf")
            if not (self.args.dry_run or self.args.diff):
                try:
                    util.write_text(self.full(rel), content)
                except (IOError, OSError):
                    pass
            paths.discard("ignore.conf")
            self.notes.append("Plastic: your ignore.conf already exists (and may be in Plastic), so setup did not add "
                              "AgentKit's lines to it. To hide AgentKit's files from Pending Changes, add the lines in %s "
                              "to it, or to your own plastic4 ignore.conf." % rel)
        if facts.get("root_guide_local"):
            paths.discard("AGENTS.md")
            pointed, hooked, alone = [], [], []
            # hosts whose session-start hook this run installs: uak's session-start answer names the local guide
            # (9.9: not a host that cannot show what its session-start hook answers: Goose)
            starts = set(i for i, _n, path in result.hook_files if path in result.written and
                         not (self.s.registry[i].get("hooks") or {}).get("no_session_line") and
                         any(ev.get("event") == "session-start" for ev in
                             ((self.s.registry[i].get("hooks") or {}).get("events") or [])))
            for aid, files in generate.GUIDE_POINTERS.items():
                if aid in enabled and any(f in result.written for f in files):
                    pointed.append(self.s.registry[aid].name)
            if "gemini" in enabled and generate.GEMINI_POINTER in result.written:
                pointed.append(self.s.registry["gemini"].name)      # 7.1: its pointer in GEMINI.md
            for aid in enabled:
                if aid == "gemini" and facts.get("gemini_settings_left"):
                    continue        # 7.1: it reads GEMINI.md, not AGENTS.md: the note on Gemini CLI below says which
                if aid not in generate.GUIDE_POINTERS or not any(f in result.written for f in
                                                                generate.GUIDE_POINTERS[aid]):
                    (hooked if aid in starts else alone).append(self.s.registry[aid].name)
            text = ("Your team's AGENTS.md %s %s, so AgentKit's root guide went to %s (on this computer only) and "
                    "AGENTS.md was left as it is." % ("may be in" if self.guessed else "is in", self.name,
                                                       facts["root_guide"]))
            if pointed:
                text += " %s read%s it through %s own instruction file%s." % (
                    ", ".join(pointed), "s" if len(pointed) == 1 else "", "its" if len(pointed) == 1 else "their",
                    "" if len(pointed) == 1 else "s")
            if hooked:
                text += " %s %s told to read it first by %s session-start hook%s." % (
                    ", ".join(hooked), "is" if len(hooked) == 1 else "are", "its" if len(hooked) == 1 else "their",
                    "" if len(hooked) == 1 else "s")
            if alone:
                text += (" These agents read only the team's AGENTS.md: %s. Have them read %s first (for example, "
                         "start each session with \"Read %s first\")." % (", ".join(alone), facts["root_guide"],
                                                                          facts["root_guide"]))
            self.notes.append(text)
        if "CLAUDE.md" in self.versioned and "claude" in enabled:
            paths.discard("CLAUDE.md")
            if facts.get("claude_rule_guide"):
                how = ("AgentKit's guide and its Claude Code notes through %s, a rule Claude Code loads in every "
                       "session (local, never shared)" % generate.CLAUDE_GUIDE_RULE)
            else:
                how = ("AgentKit's guide through the team CLAUDE.md's own `@AGENTS.md` line, and AgentKit's Claude Code "
                       "notes through %s, a rule Claude Code loads in every session (local, never shared)"
                       % generate.CLAUDE_GUIDE_RULE)
            self.notes.append("Your team's CLAUDE.md %s %s, so AgentKit left it as it is; Claude Code gets %s."
                              % ("may be in" if self.guessed else "is in", self.name, how))
        if facts.get("gemini_settings_left") and "gemini" in enabled:
            self.gemini_note(dropped, result, paths)
        # a host's hook file whose only outputs were its hooks: the "Tool hooks NOT installed" note covers it
        for _i, _n, hook_path in result.hook_files:
            outs = [o for o in dropped if o.path == hook_path]
            if outs and all(isinstance(o, FileOut) or (getattr(o, "json_key", None) or [""])[0] in
                            ("hooks", "version", adapters_mod.ANTIGRAVITY_HOOK_NAME) for o in outs):
                paths.discard(hook_path)
        nested = [(team, local) for team, local in (facts.get("nested_local") or {}).items() if team in paths]
        if nested:
            for team, _local in nested:
                paths.discard(team)
            one = len(nested) == 1
            self.notes.append("Your team's %s %s %s, so AgentKit's folder rules for %s went to %s (on this computer "
                              "only), and AgentKit's guide points there." % (
                                  " and ".join(t for t, _l in nested), ("may be in" if self.guessed else
                                                                        "is in" if one else "are in"), self.name,
                                  "it" if one else "them", " and ".join(l for _t, l in nested)))
        if paths:
            self.notes.append("Left alone because they %s %s and local mode changes no file in version control, so "
                              "AgentKit's part is not in them: %s." % ("may be in" if self.guessed else "are in",
                                                                       self.name, ", ".join(sorted(paths))))

    def gemini_note(self, dropped, result, paths):
        """7.1: Gemini CLI's settings file is the team's (in version control) and was left alone. Without AgentKit's
        "context": {"fileName": [...]} entry there Gemini CLI loads GEMINI.md only, so the note says whether it gets
        AgentKit's guide at all (through the pointer setup wrote into GEMINI.md, or not), and where the exact
        lines for the team's file are. The note on hooks ("Tool hooks NOT installed") alone said none of this."""
        facts = result.facts
        guide = facts.get("root_guide", "AGENTS.md")
        wrote = generate.GEMINI_POINTER in result.written
        lines = self.ak + GEMINI_LINES
        fragment = settings_fragment([o for o in dropped if o.path == GEMINI_SETTINGS])
        if fragment and not (self.args.dry_run or self.args.diff):
            try:
                util.write_text(self.full(lines), util.dump_json(fragment))
            except (IOError, OSError):
                pass
        paths.discard(GEMINI_SETTINGS)
        text = ("Gemini CLI: your team's %s %s %s, so setup left it as it is and AgentKit's entries are not in it: "
                "the line that makes Gemini CLI load AGENTS.md (\"context\": {\"fileName\": [\"AGENTS.md\", "
                "\"GEMINI.md\"]}), the editor's MCP server and the hooks. Without that line Gemini CLI loads "
                "GEMINI.md and no other guide file."
                % (GEMINI_SETTINGS, "may be in" if self.guessed else "is in", self.name))
        if wrote:
            text += (" So setup put a short pointer into %s (on this computer only): it tells Gemini CLI to read "
                     "%s first, and that is how it gets AgentKit's guide." % (generate.GEMINI_POINTER, guide))
        elif facts.get("gemini_pointer"):
            paths.discard(generate.GEMINI_POINTER)
            text += (" %s %s %s too, so setup could not put its pointer there either: Gemini CLI loads NONE of "
                     "AgentKit's guide. Start each Gemini session with \"Read %s first\", or add the lines below."
                     % (generate.GEMINI_POINTER, "may be in" if self.guessed else "is in", self.name, guide))
        else:
            text += " Your team's file already names AGENTS.md, so Gemini CLI does load AgentKit's guide."
        if fragment:
            what = ([] if facts.get("gemini_reads_agents") else ["the guide line"]) + \
                (["the editor link"] if "mcpServers" in fragment else []) + (["the hooks"] if "hooks" in fragment else [])
            text += (" To get %s in Gemini CLI, add the entries in %s to %s yourself (they are exactly what setup "
                     "would write); or share AgentKit's files (--vcs-files shared), and setup writes them."
                     % (generate.join_names(what) or "them", lines, GEMINI_SETTINGS))
        self.notes.append(text)

    # -- step 1, mixed modes, cannot check ---------------------------------------------------------------------------
    def lists(self, mine):
        """What the steps act on, workspace-relative: (revert, delete, pending, sync, sync_keep). revert: opened in
        Perforce by an earlier setup, never submitted; delete: in version control (an AgentKit folder collapsed unless
        something in it is already opened for delete); pending: already opened for delete (a removal waiting for its
        submit); sync / sync_keep: in the depot but not synced here, or synced at an older revision than the head (a
        delete -k of an older revision cannot be submitted): `p4 sync` gets the head where there is no copy here or
        the copy is the synced, read-only one; `p4 sync -k` only records the head as synced and keeps the copy here
        (one that is writable, which p4 refuses to overwrite: never synced here, changed here, or reverted -k by the
        revert step)."""
        ans = self.answer
        if self.kind != "perforce" or not ans.known:
            return [], self.collapse(mine), [], [], []
        pending = sorted(r for r in mine if ans.action(r) in vcs_mod.P4_DELETING)
        rest = [r for r in mine if r not in pending]
        revert = sorted(r for r in rest if ans.action(r))
        unsynced = [r for r in rest if ans.depot(r) and (ans.behind(r) or (not ans.have(r) and not ans.action(r)))]

        def plain(rel):
            full = self.full(rel)
            if not os.path.lexists(full):
                return True
            return ans.behind(rel) and not ans.action(rel) and not os.access(full, os.W_OK)
        sync = sorted(r for r in unsynced if plain(r))
        keep = sorted(r for r in unsynced if not plain(r))
        delete = self.collapse(sorted(r for r in rest if ans.depot(r)), avoid=pending)
        return revert, delete, pending, sync, keep

    def collapse(self, rels, avoid=()):
        out = []
        for rel in rels:
            hit = next((d for d in self.kit_dirs if rel.startswith(d) and not any(a.startswith(d) for a in avoid)),
                       None)
            item = hit or rel
            if item not in out:
                out.append(item)
        return out

    def write_list(self, name, items, p4_paths, prefix=""):
        """A list in AgentKit/.local/ for a printed command. Perforce: absolute paths (`<folder>/...` for a folder) in
        the encoding p4 reads them in (vcs.p4_encoding); git: paths relative to the folder the command runs in
        (`prefix` + the workspace-relative path)."""
        path = os.path.join(self.s.state.local_dir, name)
        if p4_paths:
            lines = [self.full(i.rstrip("/")) + (os.sep + "..." if i.endswith("/") else "") for i in items]
            data = vcs_mod.encode_p4_list(lines, vcs_mod.p4_encoding(self.p4_folder(), self.s.offline()))
        else:
            data = ("\n".join(prefix + i.rstrip("/") for i in items) + "\n").encode("utf-8")
        if not (self.args.dry_run or self.args.diff):
            try:
                util.ensure_dir(self.s.state.local_dir)
                util.write_bytes(path, data)
            except (IOError, OSError):
                pass
        return path

    def team_lines(self, old, skip_changes=(), target=None):
        """Team files (not AgentKit's own) that still hold entries of the shared setup: [text], plus the ones an
        earlier setup left opened for edit (not those opened in a changelist of the removal: `skip_changes`). target:
        the removal's changelist ("<number>" while it does not exist yet), None when there is none."""
        by_path = OrderedDict()
        for e in old:
            rel = e["path"]
            if self.mine(rel) or os.path.isabs(rel):
                continue
            if self.answer.known and not self.answer.depot(rel):
                continue        # not in version control, or only opened for add (the revert step reverts it)
            raw = self.read_local(rel) if os.path.isfile(self.full(rel)) else None
            if raw is None and rel in self.team_files:
                raw = self.versioned_bytes(rel)
            if raw is not None and entry_present(e, raw):
                by_path.setdefault(rel, []).append(e)
        lines, opened = [], []
        for rel, entries in by_path.items():
            text = "%s: %s" % (rel, describe_entries(entries))
            if any(e.get("kind") == "uplugin" for e in entries):
                text += " (these must go with the plugin folders, or teammates' editors report missing plugins)"
            if self.team_files.get(rel) == "team":
                text += ("; AgentKit created this file, and your team added its own entries to it: keep the file, "
                         "remove only AgentKit's entries")
            elif any(e.get("created_file") for e in entries):
                if self.kind == "perforce":
                    how = ("open it for delete instead (`p4 delete%s`, in P4V: Mark for Delete), not for edit: a file "
                           "opened for edit and deleted on disk cannot be submitted (if you already opened it for edit, `p4 revert` "
                           "it first)" % (" -c %s" % target if target else ""))
                else:
                    how = "delete it instead (%s)" % {"git": "`git rm`", "plastic": "`cm remove`"}.get(
                        self.kind, "in your version control")
                text += "; AgentKit created this file: if nothing else is in it, " + how
            lines.append(text)
            action = self.answer.action(rel)
            if action and action != "add" and (self.answer.change(rel) or "default") not in skip_changes:
                opened.append(rel)
        return lines, opened

    def team_changes(self, mine, old):
        """AgentKit's own files in the removal that hold the team's own changes: a generated file someone edited, and
        a created file whose versioned copy could not be read (it may hold the team's notes)."""
        shas = dict((e["path"], (e.get("sha"), e.get("pending_sha"))) for e in old
                    if e.get("kind") == "file" and e.get("sha"))
        out = []
        for rel in mine:
            if rel in shas:
                copies = [self.read_local(rel)]
                if self.answer.behind(rel):
                    copies.append(self.versioned_bytes(rel))        # the head a teammate submitted
                if any(raw is not None and util.sha(util.decode(raw)[0]) not in shas[rel] for raw in copies):
                    out.append(rel)
            elif rel in self.unreadable:
                out.append(rel)
            elif self.answer.behind(rel):
                # no sha (AgentKit/custom/, the team's notes): a teammate's newer head differs from the copy kept here
                head, local = self.versioned_bytes(rel), self.read_local(rel)
                if head is not None and (local is None or util.decode(head)[0] != util.decode(local)[0]):
                    out.append(rel)
        return out

    def commands(self, mine, old):
        """The steps that take AgentKit's files out of version control (setup never runs them), lettered in order
        with no gaps. Returns (lines, the next free letter)."""
        ans = self.answer
        p4 = self.kind == "perforce"
        revert, delete, pending, sync, keep = self.lists(mine)
        changes = sorted(set(ans.change(r) or "default" for r in pending))
        cl = changes[0] if len(changes) == 1 and changes[0] != "default" else None
        target = cl or "<number>"
        team, opened = self.team_lines(old, [c for c in changes if c != "default"],
                                       target if p4 and (delete or pending) else None)
        in_depot = [r for r in mine if ans.depot(r) and r not in pending] if p4 and ans.known else list(mine)
        keys = [k for k, wanted in (("revert", revert), ("sync", sync or keep), ("reopen", pending and not cl),
                                    ("delete", delete), ("pending", pending and cl and not delete), ("team", team),
                                    ("teammates", in_depot or pending)) if wanted]
        letters = "abcdefghijklmnopqrstuvwxyz"
        label = dict((k, letters[i]) for i, k in enumerate(keys))
        out = [self.p4_where() + "."] if p4 else []
        after = [label[k] + "." for k in ("revert", "sync") if k in label]
        after = " (after %s)" % " and ".join(after) if after else ""
        with_team = " (with the edits in %s.)" % label["team"] if "team" in label else ""
        submit = ("submit that changelist only%s, after checking that none of your other work is in it, never the "
                  "default changelist (it holds your other work)" % with_team)
        # `p4 change` puts every file of the default changelist in the new one unless its Files: lines are deleted
        new_cl = ("create a new, empty changelist (`p4 change`: type a description and delete the lines under Files: "
                  "before you save, or your other open files move into it; in P4V: New Pending Changelist with no "
                  "files ticked)")
        if "revert" in label:
            listing = self.write_list("revert.txt", revert, True)
            out.append("%s. %d file(s) an earlier setup left opened in Perforce (for add or edit), never submitted: run"
                       % (label["revert"], len(revert)))
            out.append("     p4 -x \"%s\" revert -k" % listing)
            out.append("   -k keeps your copies; files that were only opened for add need nothing else.")
        if "sync" in label:
            n = len(sync) + len(keep)
            out.append("%s. %s in the depot but not synced on this computer, or not at the latest revision (probably "
                       "added or changed by a teammate, for example in %scustom/): get the latest first, so that you "
                       "keep the team's copy and the removal can be submitted:" % (
                           label["sync"], kit_files_are(n), self.ak))
            if sync:
                out.append("     p4 -x \"%s\" sync" % self.write_list("sync.txt", sync, True))
            if keep:
                out.append("     p4 -x \"%s\" sync -k" % self.write_list("sync-keep.txt", keep, True))
                out.append("   (-k for the ones you already have your own copy of here: it keeps your copies, so a "
                           "teammate's newer version of those is not in them: the teammates step below names them)")
        if "reopen" in label:
            listing = self.write_list("pending.txt", pending, True)
            out.append("%s. %s already opened for delete %s: %s and move %s there:" % (
                           label["reopen"], kit_files_are(len(pending)), "in your default changelist"
                           if changes == ["default"] else "in changelists %s" % ", ".join(changes), new_cl,
                           plural(len(pending), "it", "them")))
            out.append("     p4 -x \"%s\" reopen -c <number>" % listing)
            if "delete" not in label:
                out.append("   Then %s." % submit)
        if "delete" in label and p4:
            listing = self.write_list("untrack.txt", delete, True)
            if cl:
                head = ("%d more file(s) in the depot%s: changelist %s already holds %d of AgentKit's files opened for "
                        "delete; add these to it:" % (len(in_depot), after, cl, len(pending)))
            elif pending:
                head = "%d more file(s) in the depot%s: open them for delete in that changelist too:" % (
                    len(in_depot), after)
            else:
                head = "%d file(s) in the depot%s: %s, then run" % (len(in_depot), after, new_cl)
            out.append("%s. %s" % (label["delete"], head))
            out.append("     p4 -x \"%s\" delete -k -c %s" % (listing, target))
            out.append("   and %s. -k keeps your copies." % submit)
        elif "delete" in label and self.kind == "git":
            # from the repository's top folder: below it, `git rm --pathspec-from-file` refuses to run
            top = vcs_mod.git_toplevel(self.workspace) or self.s.det.vcs_root or self.workspace
            try:
                prefix = util.relposix(self.workspace, top)
            except ValueError:
                top, prefix = self.workspace, "."
            if prefix.startswith(".."):
                top, prefix = self.workspace, "."
            listing = self.write_list("untrack.txt", delete, False, "" if prefix == "." else prefix + "/")
            out.append("%s. Pull first (so that you keep the team's latest copies), then run" % label["delete"])
            out.append("     git -C \"%s\" rm -r --cached --ignore-unmatch --pathspec-from-file=\"%s\"" % (top, listing))
            out.append("   then commit that change on its own (`git status` first: only these removals%s) and push it. "
                       "--cached keeps your copies." % (" and the edits in %s." % label["team"] if "team" in label
                                                        else ""))
        elif "delete" in label:
            self.write_list("untrack.txt", delete, False)
            out.append("%s. In %s run" % (label["delete"], self.workspace))
            out.append("     cm remove --nodisk %s" % " ".join('"%s"' % i.rstrip("/") for i in delete))
            out.append("   then check in that change on its own%s. --nodisk keeps your copies." % with_team)
        if "pending" in label:
            out.append("%s. %s already opened for delete in changelist %s, waiting for submit: %s." % (
                label["pending"], kit_files_are(len(pending)), cl,
                submit.replace("that changelist", "changelist %s" % cl)))
        if "team" in label:
            if p4 and not (delete or pending):
                where = "(check them out first) and submit that change on its own"
            else:
                where = ("in the same changelist (`p4 edit -c %s` them first)" % target if p4 else
                         "in the same commit" if self.kind == "git" else "in the same check-in")
            out.append("%s. Remove AgentKit's entries from these team files %s:" % (label["team"], where))
            for line in team:
                out.append("     - " + line)
            for rel in opened:
                out.append("   %s is opened for %s, probably by an earlier setup: remove the entries, or `p4 revert` "
                           "it if nothing else changed in it." % (rel, ans.action(rel)))
        if "teammates" in label:
            sync_word = {"perforce": "sync", "git": "pull", "plastic": "update"}.get(self.kind, "update")
            changed = self.team_changes(mine, old)
            shown = ", ".join(changed[:6]) + (" and %d more" % (len(changed) - 6) if len(changed) > 6 else "")
            ran = self.s.ran_setup()
            # the copy in the AgentKit folder is still the one the last applied setup wrote (an older version right
            # after an upgrade), and the sync deletes it: name the setup file this run was started from instead
            copy = ("keep a copy of the setup file you just ran (%s) for them" % ran if ran else
                    "keep a copy of %ssetup/%s for them, since the %s deletes it too" % (self.ak, generate.SETUP_FILE,
                                                                                        sync_word))
            out.append("%s. Teammates: when they %s that change, %s deletes their copies of these files, %scustom/ "
                       "included (team notes, custom roles, rules and skills). Save what the team needs from %scustom/%s "
                       "somewhere in %s first. Afterwards each teammate copies %s next to the .uproject and runs it once "
                       "(local is the default); %s." % (
                           label["teammates"], sync_word, self.name, self.ak, self.ak,
                           (" and from %s (your team changed %s)" % (shown, plural(len(changed), "it", "them")))
                           if changed else "", self.name, generate.SETUP_FILE, copy))
        return out, letters[len(keys)]

    def step1(self, mine, old, guessed=False):
        """Shared -> local while AgentKit's own files are in version control: change nothing in the project, save the
        request, print what to do. Exit code 0."""
        dry = self.args.dry_run or self.args.diff
        c = self.c
        c.head("Switching AgentKit's files to this computer only: step 1 of 2")
        where = ("may still be in %s" % self.name if guessed else "are still in %s (in the depot or opened there)"
                 % self.name if self.kind == "perforce" else "are still in %s" % self.name)
        c.say("  This run changed nothing in the project. %d of AgentKit's own files %s from the shared setup. Local "
              "mode never adds, checks out, deletes, reverts or submits anything, so take them out of %s yourself, "
              "keeping your copies (the lists are in %s.local/):" % (len(mine), where, self.name, self.ak))
        lines, nxt = self.commands(mine, old)
        for line in lines:
            c.say("  " + line)
        launcher = "%sagentkit.cmd" % self.ak if util.IS_WINDOWS else "%sagentkit" % self.ak
        ran = self.s.ran_setup()
        if ran:
            # AgentKit/agentkit runs the copy in AgentKit/setup/, which this run did not update
            again = ("Then run the setup file you just ran again (%s), not %s: that one still runs the older setup "
                     "copy in %ssetup/" % (ran, launcher, self.ak))
        else:
            again = "Then run setup again here (%s)" % launcher
        if self.kind == "plastic":
            c.say("  %s. %s. Setup cannot ask Plastic whether the files left it, so it asks you whether you checked in "
                  "the removal; a run without questions (--yes) needs `--vcs-files local --removal-checked-in` for "
                  "that yes." % (nxt, again))
        else:
            c.say("  %s. %s. It asks %s, sees the files are out of it and finishes the switch." % (nxt, again,
                                                                                               self.name))
        cancel = {"perforce": "this also works after you submitted the removal: setup then opens AgentKit's files for "
                              "add again",
                  "git": "this also works after you committed the removal: setup then tells you which files to add "
                         "and commit again",
                  "plastic": "if you already checked in the removal, add AgentKit's files again and check them in"}
        c.say("  Until you finish, nothing changes for the agents: %sproject.json still says shared, so they keep "
              "working with the shared files. The request is saved in %s.local/machine.json. To cancel it, run %s "
              "with --vcs-files shared (%s)." % (self.ak, self.ak, self.s.setup_name(),
                                                 cancel.get(self.kind, cancel["plastic"])))
        if dry:
            c.say("  (dry run: nothing was saved)")
        else:
            try:
                self.s.state.update_machine({REQUEST_KEY: "local"})
            except (IOError, OSError) as exc:
                c.warn("Could not save the request in AgentKit/.local/machine.json (%s)." % exc)
        return 0

    def mixed(self, mine, old):
        """The last setup here was local and AgentKit's own files are in version control now: change nothing."""
        c = self.c
        ans = self.answer
        sample = ", ".join(self.collapse(mine)[:4])
        if self.kind == "perforce" and not any(ans.depot(r) for r in mine):
            c.head("AgentKit's files are opened in Perforce")
            listing = self.write_list("revert.txt", mine, True)
            if getattr(self.s, "stopped_before", False):
                # 7.1: the cause is known: a setup run with shared files that was stopped part way opened them
                cause = ("a setup run with shared files (--vcs-files shared) was stopped part way and had opened "
                         "them. To share AgentKit's files after all, run setup again with --vcs-files shared, "
                         "which finishes that run. To keep them local")
                revert = "revert %s" % ("it" if len(mine) == 1 else "them")
            else:
                cause = "probably a `p4 reconcile` or `p4 add` while P4IGNORE did not name %s." % vcs_mod.LOCAL_P4IGNORE
                revert = "Revert %s" % ("it" if len(mine) == 1 else "them")
            c.say("  %d of AgentKit's files %s opened in Perforce on this computer (%s), although AgentKit's files stay "
                  "local: "
                  "%s %s, keeping your "
                  "cop%s. %s:" % (len(mine), "is" if len(mine) == 1 else "are", sample, cause, revert,
                                  "y" if len(mine) == 1 else "ies",
                                  self.p4_where("Run this")))
            c.say("    p4 -x \"%s\" revert -k" % listing)
            how = vcs_mod.p4ignore_advice(self.workspace, self.s.det.vcs_root)
            if how:
                c.say("  Then %s, so it does not happen again." % how)
            c.say("  Then run %s again. This run changed nothing." % self.s.setup_name())
            return 0
        where = {"perforce": "depot", "git": "repository", "plastic": "repository"}.get(self.kind, "repository")
        why = {"perforce": "Perforce cannot put the shared files on a computer that keeps its own local copies of them",
               "git": "when git pulls the shared files, it replaces the local copies on every computer that keeps "
                      "them local, without asking (%scustom/ included)" % self.ak}.get(
            self.kind, "%s cannot put the shared files on a computer that keeps its own local copies of them" % self.name)
        c.head("AgentKit's files are in %s now" % self.name)
        c.say("  %d of AgentKit's files %s in %s now (%s), probably from a teammate's shared setup, while this "
              "computer keeps them local. Local and shared cannot be mixed on one %s: %s. Agree as a team, then either:"
              % (len(mine), "is" if len(mine) == 1 else "are", self.name, sample, where, why))
        c.say("  - switch to shared here: run %s with --vcs-files shared, or" % self.s.setup_name())
        unsynced = [r for r in mine if ans.depot(r) and not ans.have(r)] if self.kind == "perforce" else []
        if unsynced:
            # not synced here: the commands only work in the workspace of whoever has them
            c.say("  - remove them from %s: whoever submitted them runs setup there with --vcs-files local and follows "
                  "the steps it prints (they are not synced on this computer, so the commands cannot run here)."
                  % self.name)
        else:
            c.say("  - remove them from %s (whoever uses the shared setup loses them too):" % self.name)
            for line in self.commands(mine, old)[0]:
                c.say("    " + line)
        c.say("  This run changed nothing.")
        return 0

    def cannot_check(self):
        """Shared -> local and Perforce or git cannot be asked: change nothing."""
        c = self.c
        c.head("Not switched to local files")
        c.say("  Setup could not check whether AgentKit's files are in %s (%s), so it changed nothing: switching from "
              "shared files to files on this computer only needs that answer. Run %s again with --vcs-files local "
              "when it can (%s)." % (self.name, self.answer.why, self.s.setup_name(),
                                     "p4 on PATH, set to the workspace that maps this folder, the server reachable "
                                     "and `p4 login -s` valid" if self.kind == "perforce" else "git on PATH"))
        return 0


def share_answer(session, workspace, facts, old, outputs):
    """local -> shared: which of the files the last (local) setup wrote are already in version control. Returns the
    Answer (states None when the tool could not be asked)."""
    run = LocalRun(session, workspace, facts)
    cands = run.candidates(outputs, old)
    return ask(session, workspace, cands, list(run.kit_dirs))
