"""Assemble every desired output for one project from facts + roster + enabled adapters."""

import copy
import json
import os
import re
from collections import OrderedDict

from agentkit import VERSION, _content, adapters as adapters_mod, editorlink, formats, frontmatter, \
    newer_engine_text, profile, templating, util
from agentkit import hookrules
from agentkit import roster as roster_mod
from agentkit import writer as writer_mod
from agentkit.outputs import BlockOut, FileOut, JsonListOut, dedupe
from agentkit.vcs import LOCAL_P4IGNORE, git_exclude_file

# Byte budgets for the managed blocks. Devin/Windsurf read at most ~12,000 characters of a rules file and Codex at
# most 32 KiB of AGENTS.md along the root-to-folder chain (root + Source/ + module). The root block plus its two
# marker lines and the comment setup writes below it (about 280 characters) stays under 12,000 characters; what the
# team writes below the block counts against that limit too. Root + Source/ + module blocks stay well under 32 KiB.
# _fit keeps a block within its budget, also when agents are opened above the project folder and every path carries
# the project prefix (see its shrink steps). Only oversized custom always-on rules or an extremely long project path
# (about 170 characters or more) can still go over: setup then warns, and validate_content.py (strict mode) fails.
ROOT_BUDGET = 11700
NESTED_BUDGET = 8 * 1024
# Local mode, Perforce: setup writes vcs.LOCAL_P4IGNORE at the workspace root for AgentKit's files. P4IGNORE must
# name it (`p4 set "P4IGNORE=.p4ignore;.agentkit.p4ignore"`, which setup prints, quoted, and never runs): p4 looks
# for every name in P4IGNORE in each file's folder and the folders above it, and a rule applies to its file's folder
# and below.
# Local mode, Plastic with its workspace root above the folder agents are opened in: the lines to add by hand
LOCAL_PLASTIC_LINES = ".local/plastic-ignore-lines.txt"
# The setup file, as it is named next to the .uproject (and in the AgentKit folder's setup/ copy)
SETUP_FILE = "ue_agentkit_setup.cmd"
# What a folder-level AGENTS.md is about (shown in the root block's folder pointers).
FOLDER_ABOUT = {"source": "C++ rules", "config": ".ini rules"}
# Local mode, a team's own folder AGENTS.md (Source/, Config/, a module's) in version control: it is never changed, so
# AgentKit's rules for that folder go to a file in this folder of the AgentKit folder, named after the team's file
# (Source/AGENTS.md: folders/Source.AGENTS.md), and the guide, OpenCode's instructions and the pointers name it instead
LOCAL_FOLDERS = "folders/"


def local_folder_files(versioned, ak):
    """{team folder AGENTS.md: AgentKit's local file for that folder's rules} for the folder AGENTS.md files below
    Source/ and Config/ among `versioned` (workspace-relative paths; local mode)."""
    prefix = ak[:-len("AgentKit/")] if ak.endswith("AgentKit/") else ""
    out = OrderedDict()
    for rel in sorted(versioned):
        rest = rel[len(prefix):] if rel.startswith(prefix) else ""
        if rest.endswith("/AGENTS.md") and rest.split("/")[0] in ("Source", "Config"):
            out[rel] = ak + LOCAL_FOLDERS + rest.replace("/", ".")
    return out


def _local_folder_header(path, ak):
    return ("<!-- UE AgentKit: AgentKit's rules for %s on this computer only. Your team's %s is in version control, "
            "so AgentKit does not change it; setup regenerates this file (notes go in %scustom/notes.md). -->\n\n"
            % (path[:-len("AGENTS.md")], path, ak))


class Result(object):
    def __init__(self, outputs, notes, snippets, roster, facts, hook_files=(), fine_notes=()):
        self.outputs = outputs
        self.notes = notes
        # the notes that only say what setup found and name no problem (Epic's proxy entry on the right port):
        # `setup --doctor` shows them as ok, not as a warning
        self.fine_notes = list(fine_notes)
        self.snippets = snippets
        self.roster = roster
        self.facts = facts
        # [(adapter id, adapter name, hook settings path)] of the enabled agents whose hooks this run writes: the
        # "Tool hooks installed" note is built from it once the caller knows which files are really written
        # (hooks_notes; local mode leaves a settings file that is in version control alone)
        self.hook_files = list(hook_files)


# Local mode, root AGENTS.md in version control: AgentKit's root guide goes to this file in the AgentKit folder (the
# team's AGENTS.md is never changed), and Claude Code gets it through CLAUDE.md's import or, when CLAUDE.md is in
# version control too, through this rule file (a .claude/rules/ file without a paths field loads in every session)
LOCAL_GUIDE = "AGENTS.local.md"
CLAUDE_GUIDE_RULE = ".claude/rules/agentkit-guide.md"     # never a uak-<rule>.md name, so no rule collides
# Agents whose own instruction file AgentKit writes and points at the root guide (the root AGENTS.md, or LOCAL_GUIDE
# in local mode when AGENTS.md is in version control): their outputs name the guide file
# 7.1, local mode with the team's .gemini/settings.json in version control: Gemini CLI then loads GEMINI.md only (its
# settings file is what names AGENTS.md), so AgentKit's pointer to the guide goes into GEMINI.md
GEMINI_POINTER = "GEMINI.md"
GUIDE_POINTERS = OrderedDict([("claude", ("CLAUDE.md", CLAUDE_GUIDE_RULE)),
                              ("copilot", (".github/copilot-instructions.md",)),
                              ("opencode", ("opencode.json",)),
                              ("continue", (".continue/rules/uak-agents.md",)),
                              ("aider", (".aider.conf.yml",)),
                              ("jetbrains-ai", (".aiassistant/rules/uak-agents.md",))])


def _render(path, facts, extra=None):
    context = [extra or {}, facts]
    return templating.render(_content.read(path), context, source=_content.where(path))


def _trigger(description):
    """When to read a linked rule, e.g. "Read before touching abilities, ..." (the part before the colon that
    starts the list of what the file covers), ending with a period."""
    text = " ".join(str(description).split())
    head = text.split(": ", 1)[0]
    if len(head) >= 20 and head != text:
        text = head
    return text if text.endswith((".", "!", "?")) else text + "."


def _rule_entries(rules, facts=None, strict=False):
    """Template entries for `rules`. With `facts`, the essentials are rendered again from each rule's template with
    those facts (the root block's project-relative paths, see _unprefixed) instead of taken from the rendered body."""
    out = []
    for r in rules:
        body = None if facts is None else templating.render(r.template, facts, strict=strict,
                                                            source=roster_mod.where(r),
                                                            line_offset=r.line_offset).strip() + "\n"
        out.append(OrderedDict([("id", r.id), ("title", r.meta.get("title", r.id)),
                                ("description", r.meta.get("description", "")),
                                ("trigger", _trigger(r.meta.get("description", "") or r.meta.get("title", r.id))),
                                ("always", roster_mod.is_always(r)),
                                ("essentials", roster_mod.rule_essentials(r, body).strip())]))
    return out


def _unprefixed(facts):
    """facts with every `paths` entry relative to the project folder instead of the workspace (no project prefix)."""
    prefix = facts["paths"]["project"]
    paths = OrderedDict()
    for key, value in facts["paths"].items():
        if prefix and (value.startswith(prefix) or value.startswith(prefix.replace("/", "\\"))):
            value = value[len(prefix):]
        paths[key] = value
    out = OrderedDict(facts)
    out["paths"] = paths
    out.update(prompt_facts(out))
    return out


class BudgetError(ValueError):
    """A managed block is over its byte budget after every shrink step (raised only in strict mode)."""


def _fit(template_path, facts, extra, rules, budget, shorter=(), demotable=(), notes=None, strict=False,
         label="AGENTS.md", parent=False):
    """Render an AGENTS.md block that inlines rule essentials and links the rest, within `budget` bytes.

    Always-on rules are inlined first; the others are inlined in order while they fit, and the ones that do not fit
    are linked. When the fixed parts and the always-on rules alone are over the budget:
    1. the context changes in `shorter` (dicts that make the fixed parts shorter) are applied one after another
       until the block fits or none is left. A change with `rules_relative` also renders the rules' essentials with
       project-relative paths (_unprefixed), which the template says once at the top of its Rules section;
    2. then the always-on rules in `demotable` (ids, in that order) are linked instead of inlined, one at a time,
       until the block fits; each one linked is reported in `notes`.
    The result is at most `budget` bytes unless the fixed parts and the always-on rules that may not be linked are
    too big by themselves (oversized custom rules, an extremely long project path): then it raises BudgetError in
    strict mode (validate_content.py) and otherwise returns the block with a warning in `notes`."""
    rules = list(rules)
    ctx_extra = OrderedDict(extra)
    cache = {}

    def entries():
        relative = bool(ctx_extra.get("rules_relative"))
        if relative not in cache:
            cache[relative] = _rule_entries(rules, _unprefixed(facts) if relative else None, strict)
        return cache[relative]

    inline = [r.id for r in rules if roster_mod.is_always(r)]

    def render(chosen):
        ctx = OrderedDict(ctx_extra)
        ctx["inline_rules"] = [e for e in entries() if e["id"] in chosen]
        ctx["linked_rules"] = [e for e in entries() if e["id"] not in chosen]
        return _render(template_path, facts, ctx)

    def size(text):
        return len(text.encode("utf-8"))

    text = render(inline)
    for change in shorter:
        if size(text) <= budget:
            break
        ctx_extra.update(change)
        text = render(inline)
    for ident in demotable:
        if size(text) <= budget:
            break
        if ident in inline:
            inline.remove(ident)
            text = render(inline)
    for entry in entries():
        if entry["id"] in inline:
            continue
        candidate = render(inline + [entry["id"]])
        if size(candidate) <= budget:
            inline.append(entry["id"])
            text = candidate
    linked_always = [r.id for r in rules if roster_mod.is_always(r) and r.id not in inline]
    if linked_always and notes is not None:
        one = len(linked_always) == 1
        custom = [i for i in linked_always if i not in ROOT_PRIORITY]
        if parent:
            cause = ("agents are opened above the project folder, which makes every path longer; opening them in "
                     "the project folder avoids this")
        elif custom:
            cause = ("the custom always-on rules (%s) are long; shorten their essentials in AgentKit/custom/rules/ or "
                     "set `always: false` on the least important" % ", ".join(custom))
        else:
            cause = "this combination of agents, roles and rules needs more room than the budget allows"
        notes.append("%s links the always-on rule%s %s instead of inlining %s essentials: with these settings the "
                     "AgentKit block would be over its %d-byte budget, which keeps the file within the 12,000 "
                     "characters Devin and Windsurf read. Agents find %s under More rules, and each role's rule list "
                     "tells it to read %s. Cause: %s."
                     % (label[:1].upper() + label[1:], "" if one else "s", ", ".join(linked_always),
                        "its" if one else "their", budget, "it" if one else "them", "it" if one else "them", cause))
    if size(text) > budget:
        problem = ("the AgentKit block of %s is %d bytes, over its %d-byte budget after every shrink step (inlined: "
                   "%s)" % (label, size(text), budget, ", ".join(inline) or "no rule"))
        if strict:
            raise BudgetError(problem)
        if notes is not None:
            notes.append("Warning: %s. Devin and Windsurf may not read the end of the file; shorten the custom "
                         "always-on rules in AgentKit/custom/rules/%s." % (problem, " or open agents in the project "
                                                                           "folder" if parent else ""))
    return text


# Root rules in the order their essentials are inlined: the always-on rules first (ue-core, agent-safety, reporting
# and ue-graph-layout are `always: true`), then the game-type rules (project-wide, Blueprints included), version
# control, then the rest; whatever does not fit the budget is linked instead.
ROOT_PRIORITY = ["ue-core", "agent-safety", "reporting", "ue-graph-layout", "ue-networking", "ue-singleplayer",
                 "ue-local-coop", "ue-sp-online", "vcs-perforce", "vcs-git", "vcs-plastic", "ue-gas",
                 "ue-online-services", "ue-editor-link", "ue-build", "ue-plugin-dev", "ue-content", "ue-blueprint",
                 "ue-testing", "ue-version-notes"]
# The root AGENTS.md names at most this many of the Director's notes files; the Director's playbook and its agent
# files list them all.
DIRECTOR_NOTES_SHOWN = 3
# Always-on rules whose essentials the root AGENTS.md inlines in every case. The other always-on rules (for example
# ue-graph-layout) are linked, lowest priority first, only as the last step that keeps the block within budget.
NEVER_LINKED = ("ue-core", "agent-safety", "reporting")


def _root_rule_order(rules):
    root = [r for r in rules.values() if r.meta.get("placement", "root") == "root"]

    def rank(rule):
        return (0 if roster_mod.is_always(rule) else 1,
                ROOT_PRIORITY.index(rule.id) if rule.id in ROOT_PRIORITY else len(ROOT_PRIORITY))
    return sorted(root, key=rank)


def build(det, answers, facts, enabled, custom_dir, setup_source=None, strict=False):
    """Return Result with all outputs (paths relative to the workspace root)."""
    # hooks_wanted: the owner's setting (project.json "hooks"); facts["hooks"] is narrowed below
    facts.setdefault("hooks_wanted", bool(facts.get("hooks")))
    # hooks_write: the owner wants hooks and an enabled agent has hook support, so its hook lines are written
    facts["hooks_write"] = bool(facts["hooks_wanted"]) and any(a.get("hooks") for a in enabled.values())
    # The agents that really get hooks: those with hook support, without the ones whose settings file local mode left
    # alone because it is in version control (hooks_missing, from localmode.LocalRun.local_facts). Templates say
    # "hooks" only when at least one agent gets them, and say which ones when another enabled agent gets none
    # (hook_text_facts): AGENTS.md, the rules, roles and skills are read by every agent, with hooks or without.
    missing = set(facts.get("hooks_missing") or [])
    hooked = [a for a in enabled.values() if a.get("hooks") and a.id not in missing] if facts["hooks_write"] else []
    unhooked = [a for a in enabled.values() if a not in hooked]
    facts["hooks"] = bool(hooked)
    facts.update(hook_text_facts(hooked, unhooked))
    # the enabled agents this kit has hook lines for that get none here (in version control with local files, a file
    # setup cannot change, hooks switched off): the Kit Doctor names them when no agent of the project has hooks
    facts["hooks_missing_label"] = join_names(short_name(a.name) for a in unhooked if a.get("hooks")) \
        if facts["hooks_write"] else ""
    facts["hooks_support_label"] = join_names(short_name(a.name) for a in enabled.values() if a.get("hooks"))
    # the enabled agents this kit has no hooks for, by name (hooks_notes names them)
    facts["hooks_none_names"] = [a.name for a in enabled.values() if not a.get("hooks")] if facts["hooks_write"] \
        else []
    # hooks_attribution: at least one hooked host tells the hook which agent made the call (Claude Code, Copilot),
    # so the touched-files log can say who edited what; Cursor, Gemini and Antigravity cannot
    facts["hooks_attribution"] = any((a.get("hooks") or {}).get("attribution") for a in hooked)
    # hooks_who_partial: an agent with hooks does not tell them who made a call (Cursor, Gemini CLI, Antigravity) next
    # to one that does: for its edits the log says "unknown", so a text may not promise "with who made it" for every
    # edit. hooks_who_label names the agents that do tell; hooks_who_careful: the sentence needs the condition (an
    # agent without hooks, or one whose hooks do not say who)
    # 9.9: hooked agents that cannot show the session-start line (Goose): the texts name them, so a session without
    # the line is not taken for one without hooks there. hooks_line: at least one hooked agent shows the line
    silent = [a for a in hooked if (a.get("hooks") or {}).get("no_session_line")]
    facts["hooks_no_line_label"] = join_names(short_name(a.name) for a in silent)
    facts["hooks_line"] = len(silent) < len(hooked)
    told = [a for a in hooked if (a.get("hooks") or {}).get("attribution")]
    facts["hooks_who_partial"] = bool(told) and len(told) < len(hooked)
    facts["hooks_who_label"] = join_names(short_name(a.name) for a in told)
    facts["hooks_who_careful"] = bool(facts.get("hooks_some")) or facts["hooks_who_partial"]
    # MCP client files that already reach the editor under another name (Epic's proxy): no second entry is written
    # there, and CLAUDE.md names the server Claude Code really has (mcp_proxy)
    facts["readonly_editor_mcp"] = bool(answers.get("readonly_editor_mcp"))
    mcp_kept, kept_notes, kept_fine = editorlink.kept_connections(det, answers, facts, enabled)
    facts["mcp_proxy"] = mcp_kept.get(".mcp.json", "") if "claude" in enabled else ""
    ed_servers = {}
    for aid, a in enabled.items():
        for m in a.get("mcp") or []:
            if m["path"] in mcp_kept:
                ed_servers[aid] = mcp_kept[m["path"]]
                break
    facts["editor_mcp_servers"] = ed_servers
    if facts["readonly_editor_mcp"] and facts.get("editor_link") and "claude" in enabled:
        facts["claude_editor_deny_others"] = editorlink.claude_other_editor_denies(
            det, answers, ed_servers.get("claude") or adapters_mod.SERVER_KEY)
    else:
        facts["claude_editor_deny_others"] = []
    facts.update(readonly_mcp_facts(enabled, hooked))
    # 6.1 (--readonly-mcp): the MCP servers the owner let the read-only roles use, per agent (editorlink.
    # readonly_mcp_plan; None, and every fact empty, when the owner named none: the files are then as without it)
    plan = editorlink.readonly_mcp_plan(det, answers, enabled, [a.id for a in hooked])
    facts["readonly_mcp"] = plan or {}
    facts["readonly_mcp_list"] = ""         # set per read-only role file where that agent gives it servers (adapters)
    facts["readonly_mcp_kd"] = join_names(
        "%s on %s" % (", ".join("`%s`" % adapters_mod.READONLY_MCP_FORMS[aid].format(
            server=adapters_mod.claude_server_spelling(n) if aid == "claude" else n) for n in names),
                      short_name(enabled[aid].name))
        for aid, names in (plan or {}).get("grant", {}).items() if names)
    facts["readonly_mcp_claude"] = bool(((plan or {}).get("grant") or {}).get("claude"))
    facts.update(prompt_facts(facts))
    roster = roster_mod.select(facts, answers, custom_dir, strict=strict)
    p = facts["paths"]["project"]          # "" or "Game/"
    ak = facts["paths"]["agentkit"]
    area_notes, director_notes = _area_notes(roster, custom_dir, ak, roster.warnings)
    outs = []
    fit_notes = []                         # what _fit had to give up to keep a block within its budget
    has_source = os.path.isdir(os.path.join(det.project.dir, "Source"))
    has_config = os.path.isdir(os.path.join(det.project.dir, "Config"))

    # ---------------------------------------------------------------- nested AGENTS.md (portable path rules)
    nested_files = []
    folder_files = []
    # local mode: the team's folder AGENTS.md files in version control (localmode.LocalRun.local_facts); their block
    # is still built (local mode leaves the team's file alone and says so), and AgentKit's rules go to a local file
    nested_local = facts.get("nested_local") or {}
    for placement, folder, exists in (("source", "Source", has_source), ("config", "Config", has_config)):
        rules = [r for r in roster.rules.values() if r.meta.get("placement") == placement]
        if not rules or not exists:
            continue
        path = "%s%s/AGENTS.md" % (p, folder)
        text = _fit("instructions/AGENTS.nested.md", facts, {"folder": folder, "placement": placement}, rules,
                    NESTED_BUDGET, notes=fit_notes, strict=strict, label=path)
        local = nested_local.get(path)
        nested_files.append(local or path)
        folder_files.append(OrderedDict([("folder", "%s%s/" % (p, folder)), ("file", local or path),
                                         ("about", FOLDER_ABOUT.get(placement, placement + " rules")),
                                         ("team", path if local else "")]))
        outs.append(BlockOut(path, "agentkit", text, "core", position="top",
                             create_suffix="\n<!-- Your notes for this folder go below; they are preserved. -->\n"))
        if local:
            outs.append(FileOut(local, _local_folder_header(path, ak) + text, "core"))
    for module in facts["modules"]:
        mdir = os.path.join(det.project.dir, "Source", module["name"])
        if not os.path.isdir(mdir):
            continue
        deps = _module_deps(mdir)
        path = "%sSource/%s/AGENTS.md" % (p, module["name"])
        local = nested_local.get(path)
        text = _render("instructions/AGENTS.module.md", facts,
                       {"module": module, "deps": deps, "module_api": module["name"].upper() + "_API"})
        nested_files.append(local or path)
        folder_files.append(OrderedDict([("folder", "%sSource/%s/" % (p, module["name"])), ("file", local or path),
                                         ("about", "module dependencies and exports"),
                                         ("team", path if local else "")]))
        outs.append(BlockOut(path, "agentkit", text, "core", position="top",
                             create_suffix="\n<!-- Module notes (owners, invariants, gotchas) go below; preserved. -->\n"))
        if local:
            text = _render("instructions/AGENTS.module.md", facts,
                           {"module": module, "deps": deps, "module_api": module["name"].upper() + "_API",
                            "local_file": True})
            outs.append(FileOut(local, _local_folder_header(path, ak) + text, "core"))

    # ---------------------------------------------------------------- root AGENTS.md
    has_subagents = any(a.get("agents") for a in enabled.values())
    no_skill_support = [a.name for a in enabled.values() if not a.get("skills")]
    extra = OrderedDict([
        ("has_subagents", has_subagents),
        ("skills_index", bool(no_skill_support) or not enabled),
        ("nested_files", nested_files),
        ("folder_files", folder_files),
        ("agent_names", [a.name for a in enabled.values()]),
        # per-area notes: the specialists' footers are rendered per role from area_notes (adapters.adapter_outputs),
        # the files routed to nobody are the Director's: the root AGENTS.md names a few, its playbook and agent files
        # all of them (director_notes_section)
        ("area_notes", area_notes),
        ("director_notes", _director_notes_label(director_notes, ak, DIRECTOR_NOTES_SHOWN)),
        # the full "## Notes files for the Director" section: appended to the Director's playbook here and to the
        # Director agent files by adapters.adapter_outputs, so both name every file from this one rendering
        ("director_notes_section", _render("instructions/role_notes.md", facts, OrderedDict([
            ("director_notes_all", _notes_label(director_notes))])).strip() if director_notes else ""),
        ("roster_names", ""),
        ("skills_short", False),
        ("skills_count", len(roster.skills)),
        ("commands_short", False),
        ("rules_relative", False),
        ("rules_ak", ak),                  # the AgentKit folder as the root block's Rules section writes it
    ])
    # when the fixed text and the always-on rules alone are over the budget, in this order: compact the inline skill
    # list when present (keeping .agents/skills/<name>/SKILL.md); the specialists by name only (their descriptions are
    # in the Director's playbook); the Director's notes files as a count; the Commands section as one line (`uak --help`
    # and the uak-build skill have the rest); with agents opened above the project, the Rules section's paths relative
    # to the project folder (said once there); then _fit links the always-on rules other than NEVER_LINKED, lowest
    # priority first
    root_tpl = _content.read("instructions/AGENTS.root.md")
    shorter = []
    if extra["skills_index"] and "skills_short" in root_tpl:
        shorter.append(OrderedDict([("skills_short", True)]))
    shorter.extend([OrderedDict([("roster_names", ", ".join("`uak-%s`" % r.id for r in roster.specialists))]),
                    OrderedDict([("director_notes", _director_notes_label(director_notes, ak, 0))]),
                    OrderedDict([("commands_short", True)])])
    # an override of the root template written for an older kit has no rules_relative sentence: keep its paths
    if p and "rules_relative" in root_tpl:
        shorter.append(OrderedDict([
            ("rules_relative", True), ("rules_ak", ak[len(p):]),
            ("folder_files", [OrderedDict([("folder", f["folder"][len(p):]), ("file", f["file"][len(p):]),
                                           ("about", f["about"]), ("team", f["team"][len(p):])])
                              for f in folder_files])]))
    root_rules = _root_rule_order(roster.rules)
    demotable = [r.id for r in reversed(root_rules) if roster_mod.is_always(r) and r.id not in NEVER_LINKED]
    root_text = _fit("instructions/AGENTS.root.md", facts, extra, root_rules, ROOT_BUDGET, shorter, demotable,
                     notes=fit_notes, strict=strict, label="the root AGENTS.md", parent=bool(p))
    if facts.get("root_guide_local"):
        # local mode, the team's AGENTS.md is in version control: never changed, AgentKit's guide goes to a local file
        if facts.get("root_guide_outside"):
            # 7.1: AGENTS.md is a link to a file outside the workspace (cli.Session.find_guide_outside)
            head = ("<!-- UE AgentKit: the root guide. Your AGENTS.md is a link to a file outside this folder, "
                    "where AgentKit does not write; setup regenerates this file (notes go in %scustom/notes.md). "
                    "-->\n\n" % ak)
        else:
            head = ("<!-- UE AgentKit: the root guide on this computer. Your team's AGENTS.md is in version control, "
                    "so AgentKit does not change it; setup regenerates this file (notes go in %scustom/notes.md). "
                    "-->\n\n" % ak)
        outs.append(FileOut(facts["root_guide"], head + root_text, "core"))
    else:
        outs.append(BlockOut("AGENTS.md", "agentkit", root_text, "core", position="top",
                             create_suffix="\n<!-- Project-specific notes for every agent go below this line; "
                                           "the block above is regenerated, this part is yours. -->\n"))

    # ---------------------------------------------------------------- AgentKit/ (neutral source of truth)
    for role in roster.roles.values():
        # the playbook a host without subagents (or the Director's fallback) adopts a role from: it also names the
        # role's area notes (a specialist's own file and the files routed to it; the Director's notes files)
        header = "# %s (`uak-%s`)\n\n> %s\n\n" % (role.meta.get("name", role.id), role.id, role.meta.get("description", ""))
        if role is roster.director:
            notes = extra["director_notes_section"]
        else:
            notes_ctx = OrderedDict(area_notes.get(role.id) or [])
            notes_ctx["readonly"] = bool(role.meta.get("readonly"))
            notes = _render("instructions/role_notes.md", facts, notes_ctx).strip()
        body = role.body.rstrip("\n") + "\n\n" + notes + "\n" if notes else role.body
        outs.append(FileOut("%sroles/%s.md" % (ak, role.id), header + body, "core"))
        for rel, ref_body in role.rendered_files.items():
            outs.append(FileOut("%sroles/%s/%s" % (ak, role.id, rel), ref_body, "core"))
    for rule in roster.rules.values():
        text = "# %s\n\n> %s\n\n%s" % (rule.meta.get("title", rule.id), rule.meta.get("description", ""),
                                      roster_mod.rule_full(rule))
        outs.append(FileOut("%srules/%s.md" % (ak, rule.id), text, "core"))
    outs.append(FileOut(ak + "README.md", _render("instructions/AgentKit_README.md", facts, extra), "core"))
    outs.append(FileOut(ak + "custom/README.md", _content.read("instructions/custom_README.md"), "core", seed=True))
    outs.append(FileOut(ak + "custom/notes.md", _render("instructions/notes.md", facts), "core", seed=True))
    # 10.2: the owner's say over the safety hook: one switch file per stock rule (the rule's name is the file's name)
    # and the owner's own lists. Created once, then the owner's (the app's Project rules page writes them)
    for rule_id in hookrules.RULE_IDS:
        outs.append(FileOut("%scustom/%s/%s.json" % (ak, hookrules.RULES_DIR, rule_id), hookrules.rule_file_text(rule_id),
                            "core", seed=True))
    outs.append(FileOut("%scustom/%s" % (ak, hookrules.CUSTOM_FILE), hookrules.custom_file_text(), "core", seed=True))
    for role in roster.specialists:        # one area notes file per specialist, created once and then the team's
        outs.append(FileOut(area_notes[role.id]["notes_file"],
                            _render("instructions/notes_area.md", facts, {"role": role.public()}), "core", seed=True))

    # runtime CLI + launchers
    # 6.8: the program is tools/uak_main.py; tools/uak.py is the short file every `uak` call starts with, which
    # keeps the program's compiled form (a start costs a third of what it did). The names the hooks' rules know
    # (`uak`, `uak.cmd`, `uak.py`) and every hook line stay as they were.
    outs.append(FileOut(ak + "tools/uak_main.py", _content.read("runtime/uak.py"), "core"))
    outs.append(FileOut(ak + "tools/uak.py", _content.read("runtime/uak_start.py"), "core"))
    # 6.3: the overlay window (`uak overlay`); always written, so it can be opened by hand when it is off
    outs.append(FileOut(ak + "tools/overlay.py", _content.read("runtime/overlay.py"), "core"))
    # 7.3: the overlay's pictures (tools/art/build_art.py made them): text files beside it, read by the window only
    for art in ("overlay_art_64.txt", "overlay_art_96.txt", "overlay_art_128.txt", "overlay_art_small.txt"):
        outs.append(FileOut(ak + "tools/" + art, _content.read("runtime/art/" + art), "core"))
    # the must-follow rules in a dozen lines: the session-start hook answers with it after Claude Code compacts a
    # session, and the rule text tells agents on other hosts to re-read it when they notice a summarized conversation
    outs.append(FileOut(ak + "tools/digest.md", _render("instructions/digest.md", facts), "core"))
    outs.append(FileOut(ak + "tools/uak.cmd", _content.read("runtime/uak.cmd"), "core", newline="\r\n"))
    outs.append(FileOut(ak + "tools/uak", _content.read("runtime/uak"), "core"))
    outs.append(FileOut(ak + "agentkit.cmd", _content.read("instructions/agentkit.cmd"), "core", newline="\r\n"))
    outs.append(FileOut(ak + "agentkit", _content.read("instructions/agentkit.sh"), "core"))
    if setup_source:
        outs.append(FileOut(ak + "setup/" + SETUP_FILE, setup_source, "core", newline="\r\n"))
    posix_launchers = [ak + "agentkit", ak + "tools/uak"]
    crlf_files = [o.path for o in outs if isinstance(o, FileOut) and o.newline == "\r\n"]

    # skills (copied into every directory an enabled agent reads; never symlinked). The root AGENTS.md's skills index
    # (an agent without skill support) points at .agents/skills, so that folder is written whenever the index is shown
    skill_out_dirs = adapters_mod.skill_dirs(enabled)
    if extra["skills_index"] and ".agents/skills" not in skill_out_dirs:
        skill_out_dirs.append(".agents/skills")
    for skill_dir in skill_out_dirs:
        for skill in roster.skills.values():
            text = frontmatter.dump(roster_mod.skill_frontmatter(skill)) + "\n" + skill.body
            outs.append(FileOut("%s/%s/SKILL.md" % (skill_dir, skill.id), text, "skills"))
            for rel, body in skill.rendered_files.items():
                outs.append(FileOut("%s/%s/%s" % (skill_dir, skill.id, rel), body, "skills"))

    # ignore files
    outs.append(BlockOut(".ignore", "ignore", adapters_mod.ignore_patterns(facts, answers), "core", style="hash"))
    local_ignores = "%s.local/\n%s.backup/\n*.agentkit-new\n" % (ak, ak)
    vcs_notes = []
    if facts.get("vcs_local"):
        pass                # every AgentKit file is ignored through a local list, written below once all are known
    elif det.vcs == "git":
        outs.append(BlockOut(".gitignore", "agentkit", local_ignores, "core", style="hash"))
        outs.append(BlockOut(".gitattributes", "agentkit", gitattributes_lines(crlf_files, posix_launchers), "core",
                             style="hash"))
    elif det.vcs == "perforce":
        outs.append(BlockOut(".p4ignore", "agentkit", local_ignores, "core", style="hash"))
    elif det.vcs == "plastic":
        # Plastic reads ignore.conf only at the workspace root; its "/" paths are relative to that root
        workspace = _workspace(det, answers)
        if det.vcs_root and os.path.normcase(os.path.abspath(det.vcs_root)) == os.path.normcase(workspace):
            outs.append(BlockOut("ignore.conf", "agentkit", "/%s.local\n/%s.backup\n*.agentkit-new\n" % (ak, ak),
                                 "core", style="hash"))
        else:
            rel = util.relposix(os.path.join(workspace, ak), det.vcs_root).rstrip("/") + "/" if det.vcs_root else ak
            vcs_notes.append("Add these lines to ignore.conf at your Plastic workspace root (%s) so machine-local "
                             "AgentKit files are never checked in: /%s.local, /%s.backup, *.agentkit-new"
                             % (det.vcs_root, rel, rel))

    # ---------------------------------------------------------------- adapters
    # ctx.footer is the generic footer (no area notes line); adapters render the real one per specialist from
    # footer_extra["area_notes"], which adds that role's notes file
    footer = _render("instructions/agent_footer.md", facts, extra)
    ctx = adapters_mod.RenderContext(facts, answers, roster, enabled, footer, nested_files, footer_extra=extra)
    ctx.mcp_kept = mcp_kept
    ctx.notes.extend(kept_notes)
    for adapter in enabled.values():
        outs.extend(adapters_mod.adapter_outputs(adapter, ctx))

    if facts.get("gemini_pointer") and "gemini" in enabled:
        outs.append(BlockOut(GEMINI_POINTER, "agentkit", _render("instructions/pointer.md", facts), "gemini",
                             position="top",
                             create_suffix="\n<!-- Your own notes for Gemini CLI go below this line; the block above "
                                           "is regenerated. -->\n"))

    # ---------------------------------------------------------------- editor link (plugins, ini, bridge plugin)
    outs.extend(editorlink.outputs(det, answers, facts, ctx.notes, enabled))
    if facts.get("vcs_local"):
        outs = _local_claude_outputs(outs, facts, root_text)

    # personal-scope agents: keep their files out of version control
    outs = dedupe(outs)
    if facts.get("vcs_local"):
        outs.extend(_local_ignore_outputs(det, answers, facts, outs, skill_out_dirs, ctx.notes))
    personal = [a for a in enabled if (answers.get("agent_scope") or {}).get(a) == "personal"]
    if personal and not facts.get("vcs_local"):
        ctx.notes.append("Note: `agent_scope: personal` (%s) has been retired; use local files mode (`--vcs-files "
                         "local`) to keep AgentKit's files out of version control." % ", ".join(personal))
    hook_hosts = [a.name for a in enabled.values() if a.get("hooks")]
    hook_files = []
    if facts.get("hooks_write") and hook_hosts:
        hook_paths = set(o.path for o in outs)
        for a in enabled.values():
            path = (a.get("hooks") or {}).get("path")
            if path and a.id == "claude" and facts.get("vcs_local"):
                path = CLAUDE_LOCAL_SETTINGS
            if path and path in hook_paths:
                hook_files.append((a.id, a.name, path))
    elif answers.get("hooks") is not False and any(a.get("hooks") is None for a in enabled.values()) and not hook_hosts:
        vcs_notes.append("Tool hooks: none of the chosen agents has hook support in this kit (Claude Code, Codex, "
                         "Cursor, Gemini CLI, GitHub Copilot, Antigravity, Qwen Code, Factory Droid and Goose do), so "
                         "nothing blocks a wrong call and "
                         "agent-safety relies on the rule text alone.")
    ctx.notes.extend((plan or {}).get("notes") or [])
    ctx.notes.extend(editorlink.readonly_editor_mcp_notes(facts, enabled))
    epic_note = editorlink.epic_skills_note(det, answers, facts, claude="claude" in enabled)
    if epic_note:
        ctx.notes.append(epic_note)
    notes = ["Warning: " + w for w in roster.warnings] + fit_notes + ctx.notes + vcs_notes
    if facts.get("engine_newer"):
        notes.insert(0, "Newer engine: " + newer_engine_text(facts["engine"]["major"], facts["engine"]["minor"],
                                                           facts["editor"]["link"]))
    return Result(outs, notes, ctx.snippets, roster, facts, hook_files, kept_fine)


def short_name(name):
    """An agent's name without its bracketed part: "GitHub Copilot (VS Code, Visual Studio, CLI)" is "GitHub
    Copilot"."""
    return re.sub(r"\s*\(.*\)\s*$", "", str(name)) or str(name)


def join_names(names):
    """"A", "A and B", "A, B and C"."""
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1] if names else ""


def hook_text_facts(hooked, unhooked):
    """The facts that keep every sentence about hooks true for the agent that reads it. Shared files are read by
    agents with hooks and by agents without:
    - hooks_hosts: the agents that get hooks, by name ("Claude Code, Cursor and Gemini CLI");
    - hooks_some: some enabled agent has hooks and another has none;
    - hooks_scope: "" when every enabled agent has hooks, else " in <hooks_hosts>", written right after the word
      "hooks" in a sentence ("the hooks in Claude Code and Cursor ask too");
    - hooks_none_label: the enabled agents without hooks ("OpenAI Codex and Zed"; over three: "the other N agents
      set up here"), "" when every enabled agent has hooks;
    - hooks_announce: an agent other than Claude Code has hooks, so the shared guide says how hooks that run
      announce themselves at session start (Claude Code reads the same, with what to do, in CLAUDE.md; the root
      AGENTS.md is within a few hundred bytes of its budget, so nothing is said there twice);
    - hooks_runs: the hooks of some enabled agent have an event for a specialist's start (Claude Code, Cursor,
      Copilot), so `uak touched --summary` can count the runs; Gemini CLI and Antigravity have no such event;
    - hooks_runs_scope: "" when every enabled agent has such hooks, else " in <the agents that do>" (as
      hooks_scope, for a sentence about counted runs)."""
    hosts = join_names(short_name(a.name) for a in hooked)
    some = bool(hooked) and bool(unhooked)
    none = [short_name(a.name) for a in unhooked]
    label = join_names(none) if len(none) <= 3 else "the other %d agents set up here" % len(none)
    counting = [a for a in hooked if counts_runs(a)]
    return OrderedDict([("hooks_hosts", hosts), ("hooks_some", some),
                        ("hooks_announce", any(a.id != "claude" for a in hooked)),
                        ("hooks_scope", " in %s" % hosts if some else ""),
                        ("hooks_none_label", label if some else ""),
                        ("hooks_runs", bool(counting)),
                        ("hooks_runs_scope", " in %s" % join_names(short_name(a.name) for a in counting)
                         if counting and (unhooked or len(counting) < len(hooked)) else "")])


def _new_host_hook_notes(ids):
    """9.9: what the human must know about the hooks of Codex, Qwen Code, Factory Droid and Goose, said only when
    their hook lines were written (the agents' own notes are printed with or without hooks)."""
    out = ""
    approve = [n for i, n in (("codex", "Codex"), ("qwen", "Qwen Code")) if i in ids]
    if approve:
        out += (" %s run%s a project's hook lines only after you approved them: approve AgentKit's when the agent "
                "lists them as new or changed; a session whose first lines say \"UE AgentKit ... hooks are active\" "
                "has them." % (" and ".join(approve), "s" if len(approve) == 1 else ""))
    no_ask = [n for i, n in (("codex", "Codex"), ("goose", "Goose")) if i in ids]
    if no_ask:
        out += (" %s cannot put a question to you from a hook: there a call that needs your yes is refused, and the "
                "agent is told to ask you in chat and to run it again with UAK_HUMAN_OK=1 in front."
                % " and ".join(no_ask))
    if "factory" in ids:
        out += (" Factory Droid reads .factory/hooks.json and, once that file is there, no longer the hooks in "
                ".factory/settings.json: if you keep hooks of your own in settings.json, move them into hooks.json "
                "(setup keeps entries it did not write).")
    if "goose" in ids:
        out += (" Goose has no way to show the \"hooks are active\" line: `uak doctor` (line `hooks seen`) shows "
                "when its hooks last ran.")
    if set(ids) & {"factory", "goose"}:
        out += (" On Windows the hook lines of Factory Droid and Goose need `sh` (Git for Windows has it).")
    return out


def counts_runs(adapter):
    """True when this agent's hook lines have an event for a specialist's start (or tracks subagent starts via
    invoke_subagent / rootConversationId): only then does the touched-files log hold the runs that `uak touched
    --summary` counts."""
    hooks = adapter.get("hooks") or {}
    if hooks.get("counts_runs"):
        return True
    events = hooks.get("events") or []
    return any(isinstance(e, dict) and e.get("event") == "subagent-start" for e in events)


def readonly_mcp_facts(enabled, hooked=None):
    """Facts on what keeps a read-only role (code reviewer, Kit Doctor) from the editor's MCP server under a name
    AgentKit did not write (Epic's proxy `unreal-mcp-proxy`), per enabled agent that can have MCP servers
    (adapters.readonly_mcp_wall). For texts every agent reads (the Kit Doctor's steps):
    - mcp_walls_full: the agents with hooks and tool lists for it, by name ("Claude Code"; "" when none);
    - mcp_walls_list: the agents whose read-only roles get no tool of such a server ("GitHub Copilot and Gemini CLI");
    - mcp_walls_none: the agents where only the rule text holds the role ("Cursor and OpenCode"; "" when none);
    - mcp_walls_hooked: every agent of mcp_walls_full really has its hooks in this project (`hooked`: the agents
      that get hooks), so the text may say "the hooks and the tool lists"; false when hooks are off or not installed."""
    groups = {"full": [], "list": [], "": []}
    full = []
    for a in enabled.values():
        if a.get("mcp") or a.get("global_mcp"):
            wall = adapters_mod.readonly_mcp_wall(a)
            groups[wall].append(short_name(a.name))
            if wall == "full":
                full.append(a)
    return OrderedDict([("mcp_walls_full", join_names(groups["full"])), ("mcp_walls_list", join_names(groups["list"])),
                        ("mcp_walls_none", join_names(groups[""])),
                        ("mcp_walls_hooked", bool(full) and all(a in (hooked or []) for a in full))])


def prompt_facts(facts):
    """Single source of truth for dynamic hook, VCS, and editor-link sentences shared across roles, rules, and skills.
    Recomputed by generate.build() and generate._unprefixed() so every template stays consistent and path-accurate."""
    paths = facts.get("paths") or {}
    ak = paths.get("agentkit", "AgentKit/")
    uak = paths.get("uak", ak + "tools/uak")
    hooks = bool(facts.get("hooks"))
    hooks_some = bool(facts.get("hooks_some"))
    hooks_scope = facts.get("hooks_scope") or ""
    hooks_hosts = facts.get("hooks_hosts") or ""
    hooks_none = facts.get("hooks_none_label") or ""
    hooks_announce = bool(facts.get("hooks_announce"))
    hooks_line = bool(facts.get("hooks_line"))
    no_line = facts.get("hooks_no_line_label") or ""
    attr = bool(facts.get("hooks_attribution"))
    who_partial = bool(facts.get("hooks_who_partial"))
    who_careful = bool(facts.get("hooks_who_careful"))
    who_label = facts.get("hooks_who_label") or "Claude Code and GitHub Copilot"

    # ---- VCS commands & handover format
    vcs = facts.get("vcs") or "none"
    if vcs == "perforce":
        vcs_check = "`p4 opened`"
        vcs_diff = "`%s cl`, `p4 opened`, `p4 diff -du`" % uak
        vcs_handover = (
            "Before handing over the task changelist: update its description (`p4 change -o <N> > "
            "%s.local/change.txt`, edit, `p4 change -i < %s.local/change.txt`) using the Submission description "
            "format in `%srules/vcs-perforce.md` (summary, `What:`, `How verified:`, plain `- ` dashes; never "
            "mention agents, AgentKit, roles, or the user)." % (ak, ak, ak)
        )
    elif vcs == "plastic":
        vcs_check = "`cm status`"
        vcs_diff = "`cm status`, `cm diff`"
        vcs_handover = (
            "Before handing over pending changes (or checking in when asked): write `%s.local/checkin.txt` "
            "using the Checkin description format in `%srules/vcs-plastic.md` (summary, `What:`, `How verified:`, "
            "plain `- ` dashes; never mention agents, AgentKit, roles, or the user)." % (ak, ak)
        )
    elif vcs == "git":
        vcs_check = "`git status --short`"
        vcs_diff = "`git status`, `git diff`"
        vcs_handover = (
            "Before committing (only when asked) or writing a PR: use the Commit description and Pull request "
            "description formats in `%srules/vcs-git.md` (summary, `What:`, `How verified:`, plain `- ` dashes; "
            "save multi-line messages to `%s.local/commit.txt`; never mention agents, AgentKit, roles, the user, "
            "or AI attribution footers)." % (ak, ak)
        )
    else:
        vcs_check = "file timestamps"
        vcs_diff = ("`%s touched` and file timestamps" % uak) if hooks else "file timestamps"
        vcs_handover = ""

    # ---- Hook enforcement, session proof, unhooked agents, attribution, handoff
    if hooks:
        hook_enforce = (
            "Tool hooks%s enforce part of this: edits to binary assets, build products, and generated files are "
            "denied, VCS submit/push/revert ask first, and `%s rules` lists active rules. Never work around a denial."
            % (hooks_scope, uak)
        )
        if hooks_announce:
            if hooks_line:
                hook_sign = (
                    "Session proof: main sessions start with `UE AgentKit ... hooks are active` (subagents do not). "
                    "Missing%s: no hooks ran — tell the human first.%s"
                    % (" in an agent with hooks" if hooks_some else "",
                       " Exception: %s cannot show that line — check `%s doctor` (`hooks seen`)." % (no_line, uak)
                       if no_line else "")
                )
            else:
                hook_sign = (
                    "%s cannot show a session-start line: check `%s doctor` (`hooks seen`) for when hooks last ran."
                    % (no_line, uak)
                )
        else:
            hook_sign = ""
        hook_unhooked = (
            "No hooks in %s: nothing blocks or logs calls there; these rules are the only wall." % hooks_none
        ) if hooks_some else ""
        if attr and not who_careful:
            hook_edit_log = "Hooks%s log every edit with who made it (`%s touched`)." % (hooks_scope, uak)
        elif attr and who_partial:
            hook_edit_log = (
                "Hooks%s log every edit (`%s touched`), naming who made it only in %s; for other hooked agents the "
                "log records what changed, not who — name the specialist in your report yourself."
                % (hooks_scope, uak, who_label)
            )
        elif attr and hooks_some:
            hook_edit_log = (
                "Hooks%s log every edit with who made it (`%s touched`); edits from unhooked agents (%s) are not "
                "logged, so name their specialist yourself." % (hooks_scope, uak, hooks_none)
            )
        else:
            hook_edit_log = (
                "Hooks%s log every edit (`%s touched`) without agent attribution on this host; name the specialist "
                "for every step in your report yourself." % (hooks_scope, uak)
            )
        if hooks_some:
            hook_unhooked_log = (
                "Hooks are set up only in %s here: work in %s is not in the touched-files log (check %s and file "
                "timestamps instead)." % (hooks_hosts, hooks_none, vcs_check)
            )
            hook_handoff = (
                "Hooks%s keep the rest of `handoff.md` up to date; in unhooked agents (%s), run `%s handoff` "
                "yourself and list changed files in open items." % (hooks_scope, hooks_none, uak)
            )
        else:
            hook_unhooked_log = ""
            hook_handoff = "Hooks%s keep the rest of `handoff.md` up to date on turn/session end." % hooks_scope
    else:
        hook_enforce = hook_sign = hook_unhooked = hook_edit_log = ""
        hook_unhooked_log = (
            "No hooks are active here, so there is no touched-files log: check %s and file timestamps yourself."
            % vcs_check
        )
        hook_handoff = "Without hooks, run `%s handoff` yourself and list changed files in open items." % uak

    if attr:
        kd_parts = []
        if hooks_some:
            kd_parts.append("covers%s only" % hooks_scope)
        if who_partial:
            kd_parts.append('says who only for %s ("unknown" elsewhere — also check VCS state and timestamps)' % who_label)
        suffix = ("; " + "; ".join(kd_parts)) if kd_parts else ""
        kd_touched = "`%s touched` (grouped by file: who, tool, when; `--all` for full log%s) and VCS state" % (
            uak, suffix)
    elif hooks:
        kd_touched = "`%s touched` (host does not attribute edits), VCS state, and file timestamps" % uak
    else:
        kd_touched = "VCS state and file timestamps (no hooks active here)"

    # ---- Editor link summary (never mentions 5.9/Auto Start Server on bridge or none)
    editor = facts.get("editor") or {}
    link = editor.get("link") or "none"
    port = editor.get("port") or 0
    eng = facts.get("engine") or {}
    eng_label = eng.get("label") or "Unreal Engine"
    proj = facts.get("project") or {}
    mcp_prefs = facts.get("mcp_prefs") or "Editor Preferences > Model Context Protocol"
    if facts.get("native_unsupported"):
        link_status = (
            "This cannot work as set up: native Unreal MCP requires UE 5.8+, so %s has no such server. Ask the "
            "human to re-run setup with `--editor-link bridge` or `--editor-link none`; until then use `%s py FILE "
            "--headless` with the editor closed." % (eng_label, uak)
        )
    elif facts.get("native_pending"):
        allow_hint = "" if facts.get("plugin_project") else " Or re-run setup with `--allow-editor-config`."
        link_status = (
            "Not enabled yet: setup has not enabled the editor's MCP plugins (%s). Tell the human to complete: "
            "%s%s Never make these edits yourself."
            % (facts.get("native_why_off") or "not allowed", facts.get("native_step") or "", allow_hint)
        )
    elif link == "bridge":
        act = ("via `EnabledByDefault` in its `.uplugin` (no `.uproject` entry; report any `.agentkit-new` beside "
               "it, never merge)" if facts.get("bridge_activation") == "uplugin"
               else "via the editor-only entry in `%s`" % (proj.get("uproject") or ".uproject"))
        link_status = (
            "The bridge serves only on machines with `%s.local/machine.json` or `UAK_BRIDGE=on`; activation is %s. "
            "Connection refused while open means AgentKitBridge is disabled or not listening on port %s (`%s doctor` "
            "says which)." % (ak, act, port, uak)
        )
    elif link == "native" and facts.get("mcp_autostart"):
        note59 = (" (note: %s is newer than UE 5.9 — verify against the editor)" % eng_label
                  if facts.get("engine_beyond") else " (from Epic's 5.9 preview docs; not tried in a 5.9 editor)")
        link_status = (
            "On UE 5.9%s the MCP server starts with the editor unless Auto Start Server is off in %s; `%s editor` "
            "starts it on port %s." % (note59, mcp_prefs, uak, port)
        )
    elif link == "native":
        link_status = (
            "The native MCP server serves on port %s when launched via `%s editor` or with Auto Start Server on in "
            "%s." % (port, uak, mcp_prefs)
        )
    else:
        link_status = (
            "The link is off (`editor.link=none`): run editor work via `%s py FILE --headless` with the editor "
            "closed (re-run setup to enable live access)." % uak
        )

    ro_kd = facts.get("readonly_mcp_kd") or ""
    if ro_kd:
        cl_note = ("; on Claude Code `disallowedTools` names the editor's MCP servers one by one instead of `mcp__*`"
                   if facts.get("readonly_mcp_claude") else "")
        kd_ro_mcp = (
            "Allowed `--readonly-mcp` servers (not a finding): %s%s. Any other MCP entry, or any entry for the "
            "editor's server, is a finding." % (ro_kd, cl_note)
        )
    else:
        kd_ro_mcp = ""

    return OrderedDict([
        ("hook_enforce_line", hook_enforce),
        ("hook_session_sign", hook_sign),
        ("hook_unhooked_line", hook_unhooked),
        ("hook_edit_log_line", hook_edit_log),
        ("hook_unhooked_log_note", hook_unhooked_log),
        ("hook_handoff_line", hook_handoff),
        ("vcs_check_cmd", vcs_check),
        ("vcs_diff_cmd", vcs_diff),
        ("vcs_handover_line", vcs_handover),
        ("editor_link_status_line", link_status),
        ("kit_doctor_readonly_mcp_line", kd_ro_mcp),
        ("kit_doctor_touched_line", kd_touched),
    ])


CLAUDE_SETTINGS = ".claude/settings.json"
CLAUDE_LOCAL_SETTINGS = ".claude/settings.local.json"


def _local_claude_outputs(outs, facts, root_text):
    """Local mode, Claude Code: its permission entries and hooks go to .claude/settings.local.json (Claude Code reads
    it beside settings.json and merges the hooks of both; it is personal, never shared), and with CLAUDE.md in version
    control (facts claude_rule) AgentKit's guide reaches Claude through CLAUDE_GUIDE_RULE instead of a CLAUDE.md
    block."""
    out = []
    prefix = facts["paths"].get("project") or ""
    for o in outs:
        # the workspace's settings file and, with the project in a subfolder, its copy in the project folder
        if o.owner == "claude" and o.path in (CLAUDE_SETTINGS, prefix + CLAUDE_SETTINGS):
            o.path = o.path[:-len(CLAUDE_SETTINGS)] + CLAUDE_LOCAL_SETTINGS
            if isinstance(o, JsonListOut) and list(o.json_key) == ["permissions", "deny"]:
                item = "Edit(/%s)" % CLAUDE_LOCAL_SETTINGS
                o.items = list(o.items) + ([item] if item not in o.items else [])
        if facts.get("claude_rule") and o.path == "CLAUDE.md" and o.owner == "claude" and isinstance(o, BlockOut):
            # the CLAUDE.md block rendered without its import line (claude_rule), after AgentKit's root guide unless
            # the team's CLAUDE.md already imports the AGENTS.md that holds it (claude_rule_guide)
            guide = root_text.rstrip("\n") + "\n\n" if facts.get("claude_rule_guide") else ""
            out.append(FileOut(CLAUDE_GUIDE_RULE, "<!-- UE AgentKit: loaded by Claude Code in every session (a rule "
                                                  "without paths). Your team's CLAUDE.md is in version control, so "
                                                  "AgentKit's part is here; setup regenerates this file. -->\n\n"
                               + guide + o.content.lstrip("\n"), "claude"))
            continue
        out.append(o)
    return out


def _is_hook_out(o):
    """An output that carries uak's hook lines: a list of hook entries in a host's settings, or Copilot's own file."""
    if isinstance(o, JsonListOut):
        return any(writer_mod.hook_runs(x) for x in o.items)
    if isinstance(o, FileOut):
        text = o.content
        return "uak" in text and " hook " in text
    return False


def _json_dict(raw):
    """A settings file's bytes as a dict, or None (missing, not JSON, not an object; comments are read)."""
    if raw is None:
        return None
    try:
        return formats.JsonDoc(util.decode(raw)[0]).data
    except (ValueError, RecursionError):
        return None


def claude_reads(raw):
    """A Claude Code settings file (its bytes) as Claude Code itself reads it: a dict, or None. Claude Code skips
    the WHOLE file when it is not strict JSON: a // or /* */ comment, a trailing comma, a file that is cut off. Then
    no hook, no deny list and no switch in it counts (tried with Claude Code 2.1.325, which logs "Invalid or
    malformed JSON"; a byte order mark at the start is fine). So for Claude Code's files "installed" and "switched
    off" are decided with this reader, never with the one that reads comments. uak.py: claude_settings_doc."""
    if raw is None:
        return None
    try:
        data = json.loads(util.decode(raw)[0])
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def claude_user_settings():
    """The user's own Claude Code settings file on this computer: settings.json in the folder Claude Code uses
    (CLAUDE_CONFIG_DIR when it is set, else ~/.claude). It counts for every project, below the project's two files.
    Only what setup PRINTS may depend on it: nothing setup writes into the project does (a teammate has another home
    folder). uak.py has the same function."""
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(util.home(), ".claude"),
                        "settings.json")


def _file_bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except (IOError, OSError):
        return None


def hooks_switched_off(agent, docs):
    """"" or how AgentKit's hook lines of `agent` are switched off in its settings files (`docs`: the parsed files;
    for Claude Code in the order the last one wins: the user's own file, settings.json, settings.local.json, each
    as claude_reads gives it). Each of
    these agents documents a switch that leaves the lines in the file and stops them from running: Antigravity
    "enabled": false inside the hook's own group, Claude Code "disableAllHooks": true, Gemini CLI "hooksConfig":
    {"enabled": false} or AgentKit's hook names in its "disabled" list. Setup never changes such a switch: it is the
    owner's (or a teammate's) choice. uak.py has the same reader for `uak doctor` (a test compares their answers)."""
    docs = [d for d in docs if isinstance(d, dict)]
    if agent == "antigravity":
        for d in docs:
            group = d.get(adapters_mod.ANTIGRAVITY_HOOK_NAME)
            if isinstance(group, dict) and group.get("enabled") is False:
                return '"enabled": false under "%s"' % adapters_mod.ANTIGRAVITY_HOOK_NAME
    elif agent in ("claude", "qwen"):
        values = [d.get("disableAllHooks") for d in docs if isinstance(d.get("disableAllHooks"), bool)]
        if values and values[-1]:
            return '"disableAllHooks": true'
    elif agent == "gemini":
        for d in docs:
            config = d.get("hooksConfig") if isinstance(d.get("hooksConfig"), dict) else {}
            if config.get("enabled") is False:
                return '"hooksConfig": {"enabled": false}'
            old = d.get("hooks") if isinstance(d.get("hooks"), dict) else {}
            for where, names in (("hooksConfig", config.get("disabled")), ("hooks", old.get("disabled"))):
                if isinstance(names, list) and any(isinstance(n, str) and n.startswith("uak-agentkit")
                                                   for n in names):
                    return 'AgentKit\'s hook names in the "disabled" list under "%s"' % where
    return ""


def hooks_switch_at(agent, docs):
    """The place in `docs` of the file whose setting switches the hooks off (hooks_switched_off), or -1. For Claude
    Code and Qwen Code that is the last file that has the key: the file to name to the owner, which is not always the
    file that holds the hook lines. uak.py has the same function."""
    if agent in ("claude", "qwen"):
        at = [i for i, d in enumerate(docs) if isinstance(d, dict) and isinstance(d.get("disableAllHooks"), bool)]
        return at[-1] if at and docs[at[-1]]["disableAllHooks"] else -1
    return next((i for i, d in enumerate(docs) if hooks_switched_off(agent, [d])), -1)


def _goose_plugin_disabled(writer):
    """9.9: check .config/goose/settings.json (project workspace, then user home) for ue-agentkit in disabledPlugins,
    matching uak.py goose_plugin_off. Returns (why, path, is_user)."""
    proj_rel = ".config/goose/settings.json"
    user_path = os.path.join(util.home(), ".config", "goose", "settings.json")
    for rel_or_abs, raw, is_user in ((proj_rel, writer._read_bytes(proj_rel), False),
                                     (user_path, _file_bytes(user_path), True)):
        doc = _json_dict(raw)
        names = doc.get("disabledPlugins") if isinstance(doc, dict) else None
        if isinstance(names, list) and adapters_mod.GOOSE_PLUGIN in names:
            return '"disabledPlugins" names %s' % adapters_mod.GOOSE_PLUGIN, rel_or_abs, is_user
    return "", "", False


def _codex_flags_from_toml(text):
    """Parse allow_managed_hooks_only and [features] hooks/codex_hooks from a Codex config.toml."""
    file_managed, hooks_key, file_hooks = None, "hooks", None
    try:
        import tomllib
        data = tomllib.loads(text)
        if isinstance(data, dict):
            if isinstance(data.get("allow_managed_hooks_only"), bool):
                file_managed = data["allow_managed_hooks_only"]
            feats = data.get("features")
            if isinstance(feats, dict):
                if isinstance(feats.get("hooks"), bool):
                    file_hooks, hooks_key = feats["hooks"], "hooks"
                elif isinstance(feats.get("codex_hooks"), bool):
                    file_hooks, hooks_key = feats["codex_hooks"], "codex_hooks"
        return file_managed, hooks_key, file_hooks
    except Exception:
        pass
    sec = ""
    for raw in text.splitlines():
        line = re.sub(r"#.*$", "", raw).strip()
        if not line:
            continue
        m_sec = re.match(r"^\[([^\[\]]+)\]$", line)
        if m_sec:
            sec = m_sec.group(1).strip().lower()
            continue
        if sec == "":
            m_m = re.match(r"^allow_managed_hooks_only\s*=\s*(true|false)\b", line, re.I)
            if m_m:
                file_managed = (m_m.group(1).lower() == "true")
        elif sec == "features":
            m_h = re.match(r"^hooks\s*=\s*(true|false)\b", line, re.I)
            if m_h:
                file_hooks, hooks_key = (m_h.group(1).lower() == "true"), "hooks"
            elif file_hooks is None:
                m_c = re.match(r"^codex_hooks\s*=\s*(true|false)\b", line, re.I)
                if m_c:
                    file_hooks, hooks_key = (m_c.group(1).lower() == "true"), "codex_hooks"
    return file_managed, hooks_key, file_hooks


def _codex_hooks_disabled(writer, prefix=""):
    """10.55 (M36c): check $CODEX_HOME/config.toml (~/.codex/config.toml), workspace .codex/config.toml,
    and project .codex/config.toml for allow_managed_hooks_only = true or [features] hooks = false."""
    home = (os.environ.get("CODEX_HOME") or "").strip() or os.path.join(util.home(), ".codex")
    user_path = os.path.join(home, "config.toml")
    sources = [(user_path, _file_bytes(user_path), True),
               (".codex/config.toml", writer._read_bytes(".codex/config.toml"), False)]
    if prefix:
        p_rel = prefix + ".codex/config.toml"
        sources.append((p_rel, writer._read_bytes(p_rel), False))
    hooks_val, hooks_key, hooks_src, hooks_user = None, "hooks", "", False
    managed_val, managed_src, managed_user = None, "", False
    for path, raw, is_user in sources:
        if raw is None:
            continue
        text = util.decode(raw)[0]
        file_managed, f_key, file_hooks = _codex_flags_from_toml(text)
        if file_managed is True and managed_val is not True:
            managed_val, managed_src, managed_user = True, path, is_user
        if file_hooks is not None:
            hooks_val, hooks_key, hooks_src, hooks_user = file_hooks, f_key, path, is_user
    if managed_val is True:
        return '"allow_managed_hooks_only = true"', managed_src, managed_user
    if hooks_val is False:
        return '"[features] %s = false"' % hooks_key, hooks_src, hooks_user
    return "", "", False


def unready_hooks(writer, outputs, old, hook_files, prefix="", skip=()):
    """The agents whose hook lines this run will NOT leave working in their settings file, although setup writes
    hook lines for them: [OrderedDict(id, name, path, kind, why, copy, switch)]. Decided from what the file will
    really hold: the writer plans the file exactly as the run will (same outputs, a copy of the same manifest
    entries), and the result is read back.
    - kind "unwritten": the lines are not in the file afterwards. Setup leaves a settings file alone when it cannot
      read it as JSON, when it has comments, or when the place for the lines holds something else (`why`; "whole":
      the file is AgentKit's own and one with that name was already there).
      Claude Code: why "unread" when the lines ARE in the file and Claude Code skips the file (claude_reads).
    - kind "off": the lines are there and a settings file switches them off (hooks_switched_off); `switch` is the
      file that holds that setting, which for Claude Code may be the other one of settings.json and
      settings.local.json, or the user's own file (claude_user_settings). Then `user` is true: the record is true
      on this computer only, so it goes into the notes and into no generated text (unready_facts).
    copy: the record is about the second copy in the .uproject folder (`prefix` + path) while the workspace's own
    file is fine. skip: paths another reason already covers (local mode: files in version control)."""
    records = []
    main = [(i, n, path, False) for i, n, path in hook_files if path not in skip]
    copies = [(i, n, prefix + path, True) for i, n, path in hook_files
              if prefix and prefix + path not in skip and any(o.path == prefix + path for o in outputs)]
    paths = set(path for _i, _n, path, _c in main + copies)
    outs = [o for o in outputs if o.path in paths]
    plan = writer.plan(outs, copy.deepcopy([e for e in old or [] if e.get("path") in paths]))
    actions = dict((a.path, a) for a in plan.actions)
    bad, user_said = set(), set()
    for aid, name, path, is_copy in main + copies:
        if is_copy and aid in bad:
            continue                    # the workspace's own file already says it
        action = actions.get(path)
        if action is None:
            continue
        if action.op in ("create", "update"):
            raw = action.data
        elif action.op == "delete":
            raw = None
        else:                           # unchanged, skip, conflict: the file stays as it is
            raw = writer._read_bytes(path)
        mine = [o for o in outs if o.path == path and o.owner == aid and _is_hook_out(o)]
        if not mine:
            continue
        doc = _json_dict(raw)
        text = util.decode(raw)[0] if raw is not None else ""
        present = True
        for o in mine:
            if isinstance(o, FileOut):
                # AgentKit's own file (Copilot / Goose): must be valid JSON and contain pre-tool hook lines
                present = present and (doc is not None) and "uak" in text and " hook pre-tool" in text
            else:
                node = doc
                for part in o.json_key:
                    node = node.get(part) if isinstance(node, dict) else None
                # 7.1 / 10.55 (M29): verify every required hook entry has its own matching slot (1-to-1, exact
                # matcher first, then edited-matcher hook_calls match) so a missing PreToolUse matcher is caught.
                if not isinstance(node, list):
                    present = False
                else:
                    avail = list(range(len(node)))
                    ok_all = True
                    # Pass 1: exact item or exact (hook_calls, matcher) match
                    rem = []
                    for item in o.items:
                        icalls = writer_mod.hook_calls(item)
                        imatch = item.get("matcher") if isinstance(item, dict) else None
                        hit = next((idx for idx in avail if node[idx] == item), None)
                        if hit is None and icalls:
                            hit = next((idx for idx in avail
                                        if writer_mod.hook_calls(node[idx]) == icalls and
                                        (node[idx].get("matcher") if isinstance(node[idx], dict) else None) == imatch),
                                       None)
                        if hit is not None:
                            avail.remove(hit)
                        else:
                            rem.append((item, icalls))
                    # Pass 2: owner-edited matcher still running the same hook calls
                    for _item, icalls in rem:
                        hit = next((idx for idx in avail if icalls and writer_mod.hook_calls(node[idx]) == icalls), None)
                        if hit is not None:
                            avail.remove(hit)
                        else:
                            ok_all = False
                            break
                    present = present and ok_all
        kind = why = ""
        switch = path
        user = False
        if present and aid == "claude" and claude_reads(raw) is None:
            # the lines are in the file, and Claude Code skips the whole file (a comment)
            kind, why = "unwritten", "unread"
        elif not present:
            kind = "unwritten"
            detail = action.detail if action.op == "skip" else \
                next((n for n in plan.notes if path in n and "left it alone" in n), "")
            if "comments" in detail:
                why = "comments"
            elif "cannot parse" in detail or (any(isinstance(o, FileOut) for o in mine) and raw is not None and
                                              doc is None):
                why = "broken"
            elif any(isinstance(o, FileOut) for o in mine):
                new_p = path + writer_mod.NEW_SUFFIX
                new_act = actions.get(new_p)
                has_new = (new_act is not None and new_act.op == "create") or (
                    (new_act is None or new_act.op != "delete") and
                    not writer.unsafe(new_p) and os.path.isfile(writer._abs(new_p))
                )
                why = "whole" if has_new else "whole-kept"
            else:
                why = "other"
        else:
            docs, both = [doc], [path]
            if aid == "claude":
                # Claude Code's order, the last one wins: the user's own file, then settings.json, then
                # settings.local.json of the same .claude folder; each as Claude Code reads it (claude_reads)
                folder = path.rsplit("/", 1)[0]
                both = [claude_user_settings(), folder + "/settings.json", folder + "/settings.local.json"]
                docs = [claude_reads(_file_bytes(both[0]))] + \
                    [claude_reads(raw if b == path else writer._read_bytes(b)) for b in both[1:]]
            elif aid == "qwen":
                qpath = os.path.join(util.home(), ".qwen", "settings.json")
                qraw = _file_bytes(qpath)
                if qraw is not None:
                    both = [qpath, path]
                    docs = [_json_dict(qraw), doc]
            elif aid == "antigravity":
                gpath = os.path.join(util.home(), ".gemini", "config", "hooks.json")
                graw = _file_bytes(gpath)
                if graw is not None:
                    both = [gpath, path]
                    docs = [_json_dict(graw), doc]
            off = hooks_switched_off(aid, docs)
            if off:
                kind, why = "off", off
                at = hooks_switch_at(aid, docs)
                switch = both[at] if at >= 0 else path
                user = ((aid == "claude" and at == 0) or
                        (aid in ("antigravity", "qwen") and len(both) > 1 and at == 0))
            elif aid == "goose":
                goff, gwhere, guser = _goose_plugin_disabled(writer)
                if goff:
                    kind, why, switch, user = "off", goff, gwhere, guser
            elif aid == "codex":
                coff, cwhere, cuser = _codex_hooks_disabled(writer, prefix=prefix)
                if coff:
                    kind, why, switch, user = "off", coff, cwhere, cuser
        if kind and user:
            if aid in user_said:
                continue                # said once: it holds for the workspace's file and for the copy
            user_said.add(aid)
            is_copy = False
        elif kind and not is_copy:
            bad.add(aid)
        if kind:
            records.append(OrderedDict([("id", aid), ("name", name), ("path", path), ("kind", kind), ("why", why),
                                        ("copy", is_copy), ("switch", switch), ("user", user)]))
    return records


UNWRITTEN_WHY = {
    "comments": ("it has comments, and setup does not rewrite a file with comments",
                 "add the lines shown under Changes (below the `? %s` line) by hand, or take the comments out and "
                 "run setup again"),
    # Claude Code skips a settings file with a comment completely (claude_reads): lines added by hand would not run
    "comments-claude": ("it has comments, and setup does not rewrite a file with comments",
                        "take the comments out and run setup again (Claude Code itself does not read a settings "
                        "file that has a comment)"),
    "unread": ("it has a comment, and Claude Code does not read a settings file that has one: no hooks and no deny "
               "list come from it", "take the comment out of that file and run setup again"),
    "broken": ("it is not valid JSON", "repair the file (or delete it, if you do not need it) and run setup again"),
    "other": ("the place for AgentKit's lines in it holds something else",
              "add the lines shown under Changes (below the `? %s` line, or in the note on that file) by hand"),
    # a whole file of AgentKit's own (Copilot's .github/hooks/uak-agentkit.json): there is no place in it to add to
    "whole": ("the file that is there is not the one AgentKit generates (it was there before, or it was changed), "
              "and setup kept it",
              "AgentKit's version is in %s.agentkit-new: use that file in its place (or run setup with --overwrite, "
              "which keeps a backup of yours)"),
    "whole-kept": ("the file that is there is not the one AgentKit generates (it was changed, and AgentKit's own "
                   "version has not changed since), and setup kept it",
                   "run setup with --overwrite to replace %s with AgentKit's version (setup keeps a backup of yours)"),
}


def unready_notes(records):
    """One plain note per agent whose hooks this run does not leave working (unready_hooks), with the fix."""
    notes = []
    for r in records:
        short = short_name(r["name"])
        if r["copy"]:
            # the workspace's own file is fine: only a session started in the project folder is without hooks
            lead = "Tool hooks are %s in the project folder's copy of %s's settings" % (
                "switched OFF" if r["kind"] == "off" else "NOT installed", short)
            tail = "Started in that folder, %s has NO hooks" % short
        else:
            lead = "Tool hooks are switched OFF for %s" % short if r["kind"] == "off" else \
                "Tool hooks NOT installed for %s" % short
            tail = ("%s has NO hooks: nothing blocks a wrong call there, and its edits are not in the touched-files "
                    "log" % short)
        if r["kind"] == "off":
            where = r.get("switch") or r["path"]
            if r.get("user"):
                # the user's own file: true on this computer, for every project
                lead += " on this computer"
                where += " (your own %s settings, which count for every project)" % short
            notes.append("%s: %s in %s. %s. Setup left that setting as it is. To switch the hooks on again, take it "
                         "out of that file (or set it the other way)."
                         % (lead, r["why"], where, tail))
        else:
            why, fix = UNWRITTEN_WHY.get(unwritten_key(r), UNWRITTEN_WHY["other"])
            said = "%s: %s" % (r["path"], why) if r["why"] == "unread" else \
                "setup could not change %s (%s)" % (r["path"], why)
            notes.append("%s: %s. %s. To fix it: %s."
                         % (lead, said, tail, fix % r["path"] if "%s" in fix else fix))
    return notes


def unwritten_key(record):
    """The UNWRITTEN_WHY entry for a record of unready_hooks: Claude Code has its own text for a file with
    comments."""
    return "comments-claude" if record["why"] == "comments" and record["id"] == "claude" else record["why"]


def unready_facts(records, facts):
    """Facts from unready_hooks for the next build: those agents count as agents without hooks in every text
    (hooks_missing), the notes name them (hooks_unready), and CLAUDE.md says what is true for Claude Code."""
    out = OrderedDict()
    # a switch in the user's own Claude Code settings: for the notes of this run only (hooks_notes), and for no text
    # setup writes, which a teammate with another home folder reads too
    user = [r for r in records if r.get("user")]
    if user:
        out["hooks_user_off"] = user
    records = [r for r in records if not r.get("user")]
    if not records:
        return out
    out["hooks_unready"] = list(records)
    main = [r for r in records if not r["copy"]]
    out["hooks_missing"] = list(facts.get("hooks_missing") or []) + \
        [r["id"] for r in main if r["id"] not in (facts.get("hooks_missing") or [])]
    out["hooks_unready_label"] = join_names(short_name(r["name"]) for r in main)
    if any(r["copy"] and r["id"] == "claude" for r in records):
        out["claude_settings_project"] = ""     # CLAUDE.md must not name a copy that does not hold the hooks
    for r in main:
        if r["id"] != "claude":
            continue
        if r["kind"] == "off":
            out["claude_hooks_off"] = "`%s` in `%s`" % (r["why"], r.get("switch") or r["path"])
        else:
            out["claude_hooks_missing"] = True
            why = UNWRITTEN_WHY.get(unwritten_key(r), UNWRITTEN_WHY["other"])[0]
            out["claude_hooks_why"] = "your `%s`: %s" % (r["path"], why) if r["why"] == "unread" else \
                "setup could not change your `%s` (%s)" % (r["path"], why)
    return out


def overlay_note(facts, enabled):
    """Setup's note on the overlay window (6.3): how it opens, what feeds it for the agents of this project, and how
    to switch it off."""
    uak = facts["paths"]["uak"]
    missing = set(facts.get("hooks_missing") or [])
    hooked = [short_name(a.name) for aid, a in enabled.items() if a.get("hooks") and aid not in missing] \
        if facts.get("hooks") else []
    others = [short_name(a.name) for aid, a in enabled.items()
              if not a.get("hooks") or not facts.get("hooks") or aid in missing]
    if hooked:
        extras = []
        if "Claude Code" in hooked:
            extras.append("Claude Code also tells it about reads, searches and hand-offs through background hook lines")
        if "Google Antigravity" in hooked:
            extras.append("Antigravity also reports reads, searches and subagent hand-offs")
        feed = "In %s the hooks tell it what each action is%s." % (
            join_names(hooked), ("; " + "; ".join(extras)) if extras else "")
        if others:
            feed += " In %s it shows only what the agents write themselves with `%s now`." % (join_names(others), uak)
    else:
        feed = "No hooks run in this project, so it shows only what the agents write themselves with `%s now`." % uak
    return ("Overlay window: on. A small window that stays on top says in plain words what the agents are doing and "
            "why, with the team, the files touched and the last build and test results. It opens with each session "
            "(by hand: `%s overlay`; close it: `%s overlay --stop`; without a window: `%s overlay --text`). Drag it "
            "anywhere, resize it at its lower right corner, right-click for its menu. %s It needs a Python with "
            "tkinter (python.org's has it; on Linux the package python3-tk): `%s overlay --status` says whether one "
            "was found. To switch it off, run setup with --no-overlay." % (uak, uak, uak, feed, uak))


def hooks_notes(hook_files, written, facts, vcs_name, guessed=False):
    """The notes on tool hooks for the hosts in hook_files ([(id, name, path)]): "installed" for those whose hook
    file this run really writes (`written`: the output paths left after local mode set aside the files in version
    control), "NOT installed" for the others. Returns (notes, [(id, path) not installed])."""
    ak = facts["paths"]["agentkit"]
    # the agents whose hook lines this run cannot leave working in their file (unready_hooks): not "installed"
    unready = [r for r in facts.get("hooks_unready") or [] if not r.get("copy")]
    # Claude Code's hooks switched off in the user's own settings on this computer (unready_hooks, `user`)
    user_off = list(facts.get("hooks_user_off") or [])
    unready = unready + user_off
    not_ready = set(r["id"] for r in unready)
    missed = [(i, name, path) for i, name, path in hook_files if path not in written]
    hook_files = [(i, name, path) for i, name, path in hook_files if i not in not_ready or path not in written]
    done = [name for _i, name, path in hook_files if path in written]
    notes = []
    ids = [i for i, _n, path in hook_files if path in written]
    if done:
        notes.append("Tool hooks installed for %s: they deny edits to binary assets, build products, Saved/, engine "
                     "files and AgentKit's generated files, ask before VCS submit/push/revert and recursive or bulk "
                     "deletes, and log every edit to %s.local/touched.jsonl (`%s touched`). Turn them off with "
                     "--no-hooks or "
                     "in Customize more.%s%s" % (
                         ", ".join(done), ak, facts["paths"]["uak"],
                         " Gemini CLI points out new hook lines once, then runs them."
                         if "gemini" in ids else "",
                         " Antigravity loads them only after you trust the folder." if "antigravity" in ids else "")
                     + _new_host_hook_notes(ids))
    # the enabled agents without hooks, by name: "installed for A" must never read as "every agent is covered"
    none = list(facts.get("hooks_none_names") or [])
    if none and (done or missed or unready):
        notes.append("NO tool hooks for %s: this kit has none for %s. Nothing blocks a wrong call there and %s edits "
                     "are not in the touched-files log: the rule text is %s only wall." % (
                         join_names(none), "it" if len(none) == 1 else "them", "its" if len(none) == 1 else "their",
                         "its" if len(none) == 1 else "their"))
    claude_hooks = "claude" in ids
    # hosts that read their settings only from the folder they are started in (never from a parent folder;
    # Antigravity walks upward only inside git/jj repositories, not Perforce/Plastic/plain folders)
    start_ids = ("claude", "gemini", "factory", "qwen", "goose")
    if facts.get("vcs") != "git":
        start_ids = start_ids + ("antigravity",)
    start_only_rows = [(i, name, path) for i, name, path in hook_files if path in written and i in start_ids]
    start_only = [name for _i, name, _p in start_only_rows]
    if start_only:
        prefix = facts["paths"].get("project") or ""
        copies = [prefix + path for _i, _n, path in start_only_rows]
        broken = set(r["path"] for r in facts.get("hooks_unready") or [] if r.get("copy"))
        copies = [c for c in copies if c in written and c not in broken] if prefix else []
        has_line = any(i != "goose" for i, _n, _p in start_only_rows)
        has_goose = any(i == "goose" for i, _n, _p in start_only_rows)
        line_note = (" A session with hooks%s begins with the line \"UE AgentKit %s hooks are active\"; without that "
                     "line, the instructions tell the agent to stop and tell you."
                     % (" (except Goose)" if has_goose else "",
                        (facts.get("generator") or {}).get("version") or VERSION)) if has_line else ""
        # what to do first, then why, in short sentences (the owner is no expert)
        notes.append("%s read%s the hooks and deny rules only from the folder %s started in. So start %s in the "
                     "folder named under 'Open your agent in' below%s. Started in any other folder, the agent has no "
                     "hooks. That also goes for an agent another program starts, such as the Unreal Assistant panel "
                     "of UE 5.9 (Epic does not say which folder it uses).%s" % (
                         join_names(start_only), "s" if len(start_only) == 1 else "",
                         "it is" if len(start_only) == 1 else "they are",
                         "it" if len(start_only) == 1 else "them",
                         ", or the project folder %s, which has its own copy of them (%s)" % (
                             prefix, ", ".join(copies)) if copies else "",
                         line_note))
    if util.IS_WINDOWS and claude_hooks:
        if adapters_mod.claude_hook_python(facts):
            notes.append("Claude Code's hook lines start Python directly (%s), so they need no Git Bash; they need "
                         "Claude Code 2.1.139 or newer (`%s doctor` checks it). If that Python moves, run setup "
                         "again." % (adapters_mod.claude_hook_python(facts), facts["paths"]["uak_cmd"]))
        elif not util.git_bash_found():
            notes.append("Warning: Claude Code runs AgentKit's hook lines through Git Bash, and this computer has "
                         "none. Install Git for Windows (git-scm.com), or set CLAUDE_CODE_GIT_BASH_PATH to its "
                         "bin\\bash.exe. Until then, Claude Code 2.1.299 or newer blocks every file edit, shell "
                         "command, editor-link call and other MCP tool call (\"Git Bash wasn't found\"), and older "
                         "versions skip the hooks.%s" % (" (With AgentKit's files local, --vcs-files local, setup writes hook lines that "
                                       "need no Git Bash.)" if facts.get("vcs_files") == "shared" else ""))
    if claude_hooks and facts.get("vcs_files") == "shared":
        # one shared settings file serves every teammate's computer, so this is said on every system
        notes.append("Claude Code's hook lines in .claude/settings.json are shared with your team and run through "
                     "Git Bash on Windows: teammates on Windows who use Claude Code need Git for Windows "
                     "(git-scm.com), or Claude Code 2.1.299 or newer blocks their file edits, shell commands, "
                     "editor-link calls and other MCP tool calls. Keeping AgentKit's files local (--vcs-files local) "
                     "avoids this.")
    version = (facts.get("generator") or {}).get("version") or VERSION
    uak_doctor = "`%s doctor`" % (facts["paths"]["uak_cmd"] if util.IS_WINDOWS else facts["paths"]["uak"])
    shared = facts.get("vcs_files") == "shared"
    if "gemini" in ids:
        # Gemini CLI runs hook lines in bash on macOS and Linux and in PowerShell on Windows (adapters.py)
        if adapters_mod.own_windows_python(facts):
            notes.append("Gemini CLI's hook lines start Python directly through PowerShell (%s), the shell Gemini "
                         "CLI runs hooks in on Windows. They follow Gemini CLI's source and were not tried on a real "
                         "Windows PC: after the first Gemini session, %s (line `hooks seen`) shows whether they ran. "
                         "If that Python moves, run setup again." % (adapters_mod.own_windows_python(facts),
                                                                     uak_doctor))
        elif util.IS_WINDOWS:
            notes.append("Warning: Gemini CLI on Windows runs hook lines in PowerShell, and AgentKit's Gemini hook "
                         "lines in .gemini/settings.json are `sh` lines%s. They do not run on this computer: Gemini "
                         "CLI has NO hooks here (most likely nothing is blocked or logged), and the same holds for "
                         "teammates on Windows.%s" % (" shared with your team" if shared else "",
                                         " With AgentKit's files local (--vcs-files local) setup writes hook lines "
                                         "PowerShell can run." if shared else ""))
        elif shared:
            # one shared settings file serves every teammate's computer, so this is said on every system
            notes.append("Gemini CLI's hook lines in .gemini/settings.json are shared with your team and are `sh` "
                         "lines. Gemini CLI on Windows runs hooks in PowerShell, where they do not run: teammates on "
                         "Windows who use Gemini CLI have NO hooks (most likely nothing is blocked or logged). Keeping AgentKit's "
                         "files local (--vcs-files local) avoids this: setup then writes a line PowerShell can run.")
    if "antigravity" in ids:
        # Antigravity runs hook lines through `sh -c` on macOS and Linux and through cmd.exe on Windows (adapters.py)
        if util.IS_WINDOWS and not adapters_mod.own_windows_file(facts):
            notes.append("Warning: Antigravity on Windows runs hook lines through cmd.exe, and AgentKit's Antigravity "
                         "hook lines in .agents/hooks.json are `sh` lines%s. They do not run on this computer: "
                         "Antigravity has NO hooks here (nothing is blocked or logged), and the same holds for "
                         "teammates on Windows.%s" % (" shared with your team" if shared else "",
                                                      " With AgentKit's files local (--vcs-files local) setup writes "
                                                      "hook lines cmd.exe can run." if shared else ""))
        elif shared and not util.IS_WINDOWS:
            notes.append("Antigravity's hook lines in .agents/hooks.json are shared with your team and are `sh` "
                         "lines. Antigravity on Windows runs hooks through cmd.exe, where they do not run: teammates "
                         "on Windows who use Antigravity have NO hooks (nothing is blocked or logged). Keeping "
                         "AgentKit's files local (--vcs-files local) avoids this: setup then writes a line cmd.exe "
                         "can run.")
        notes.append("Antigravity's hooks (.agents/hooks.json, for the App, the IDE and agy) were built from Google's "
                     "documentation and were not tried in a real Antigravity. A hook line that fails does not block "
                     "there: Antigravity then works without hooks and says nothing. So check once: start Antigravity "
                     "in the folder named under 'Open your agent in' below (inside a git repository a folder below "
                     "it works too), trust the folder, and ask the agent whether its session started with the line "
                     "\"UE AgentKit %s hooks are active\"; in agy, /hooks lists the hooks it loaded. %s (line "
                     "`hooks seen`) shows when they last ran. Until you have seen that, count on the rule text "
                     "only.%s" % (version, uak_doctor,
                                 " On Windows the line needs agy 1.5.8 or newer when the path to AgentKit has a "
                                 "space." if adapters_mod.own_windows_file(facts) else ""))
    if util.IS_WINDOWS and not util.which("sh"):
        sh_names = [n for i, n in (("cursor", "Cursor"), ("qwen", "Qwen Code"),
                                   ("factory", "Factory Droid"), ("goose", "Goose"))
                    if i in ids and not (i == "qwen" and adapters_mod.own_windows_python(facts))]
        if sh_names:
            notes.append("Warning: the hook lines of %s are `sh` lines, and no `sh` is on PATH on this computer: "
                         "install Git for Windows (git-scm.com) so hooks can run, then check `%s`."
                         % (join_names(sh_names), uak_doctor.strip("`")))
    missed_ids = set(i for i, _n, _p in missed)
    notes.extend(unready_notes([r for r in list(facts.get("hooks_unready") or []) + user_off
                                if r["id"] not in missed_ids]))
    for _i, name, path in missed:
        notes.append("Tool hooks NOT installed for %s: its settings file %s is %s, and with AgentKit's files local "
                     "setup never changes a file in version control. That agent relies on the rule text alone (or "
                     "use shared files: --vcs-files shared)." % (
                         name, path, ("may be in %s (setup could not check)" % vcs_name) if guessed else
                         "in %s" % vcs_name))
    return notes, [(i, p) for i, _n, p in missed]


def local_entries(outs, ak, prefix, skill_dirs):
    """Workspace-relative paths of what AgentKit writes, for the local-mode ignore lists: folders AgentKit owns as a
    whole (the AgentKit folder, its plugins, each skill's folder) end in "/"; other files are named one by one. Paths
    outside the workspace (.git/info/exclude) are left out."""
    dirs = [ak] + [prefix + d for d in editorlink.KIT_PLUGIN_DIRS]
    found = set()
    for o in outs:
        path = o.path
        if os.path.isabs(path) or path.startswith("../") or "/.git/" in "/" + path:
            continue
        hit = next((d for d in dirs if path.startswith(d)), None)
        if hit is None:
            for sd in skill_dirs:
                rest = path[len(sd) + 1:] if path.startswith(sd + "/") else ""
                if "/" in rest:
                    hit = "%s/%s/" % (sd, rest.split("/", 1)[0])
                    break
        found.add(hit or path)
    return sorted(found, key=lambda x: x.lower())


def _local_ignore_outputs(det, answers, facts, outs, skill_dirs, notes):
    """Local mode: the ignore list that keeps every AgentKit file out of version control without changing a shared
    file. git: a block in the repository's own .git/info/exclude (never committed). Perforce: LOCAL_P4IGNORE at the
    workspace root, which P4IGNORE must name (setup prints the command). Plastic: a private ignore.conf at the
    workspace root when the Plastic workspace root is the folder agents are opened in (a versioned one is never
    changed: cli leaves files in version control alone in local mode), else a file with the lines to add."""
    ak, prefix = facts["paths"]["agentkit"], facts["paths"]["project"]
    entries = local_entries(outs, ak, prefix, skill_dirs)
    # the setup file each person keeps next to the .uproject (QUICKSTART, step 1 of a switch): never committed or
    # submitted either (an ignore entry does not affect a file a team already has in version control)
    entries = sorted(set(entries) | {prefix + SETUP_FILE}, key=lambda x: x.lower())
    head = "# UE AgentKit, local mode: these files stay on this computer (regenerated by setup; do not add them)\n"
    if det.vcs == "git":
        git_exclude = _git_exclude_rel(det, answers)
        patterns = _git_exclude_patterns(det, answers, entries) if git_exclude else None
        if patterns is None:
            notes.append("Could not find this repository's git directory (for .git/info/exclude), so AgentKit's files "
                         "are not ignored automatically. Add these paths to your own ignore rules (not a committed "
                         ".gitignore): %s" % ", ".join("/" + e for e in entries))
            return []
        return [BlockOut(git_exclude, "agentkit-local", "\n".join(patterns + ["*.agentkit-new"]) + "\n", "core",
                         style="hash")]
    if det.vcs == "perforce":
        lines = ["/" + e for e in entries + [LOCAL_P4IGNORE]] + ["*.agentkit-new"]
        return [FileOut(LOCAL_P4IGNORE, head + "\n".join(lines) + "\n", "core")]
    if det.vcs == "plastic":
        workspace = _workspace(det, answers)
        if det.vcs_root and os.path.normcase(os.path.abspath(det.vcs_root)) == os.path.normcase(workspace):
            lines = ["/" + e.rstrip("/") for e in entries + ["ignore.conf"]] + ["*.agentkit-new"]
            return [BlockOut("ignore.conf", "agentkit-local", "\n".join(lines) + "\n", "core", style="hash")]
        rels = []
        for e in entries:
            try:
                rels.append("/" + util.relposix(os.path.join(workspace, *e.split("/")), det.vcs_root).rstrip("/"))
            except ValueError:
                continue
        notes.append("Plastic: AgentKit's files are local, but your Plastic workspace root (%s) is above the folder "
                     "agents are opened in, so setup did not write an ignore.conf. To hide them from Pending Changes, "
                     "add the lines in %s%s to the ignore.conf at that root, or to your own plastic4 ignore.conf."
                     % (det.vcs_root, ak, LOCAL_PLASTIC_LINES))
        return [FileOut(ak + LOCAL_PLASTIC_LINES, "\n".join(rels + ["*.agentkit-new"]) + "\n", "core")]
    return []


def _notes_label(paths):
    """Workspace-relative paths as inline code, comma separated, for a template sentence ("" when none)."""
    return ", ".join("`%s`" % p for p in paths)


def _director_notes_label(paths, ak, shown):
    """The Director's notes files for the root AGENTS.md sentence: at most `shown` paths, then how many more there
    are and where all of them are listed (the Director's playbook), so many notes files never crowd out the rules."""
    if len(paths) <= shown:
        return _notes_label(paths)
    where = "listed in `%sroles/director.md`" % ak
    if not shown:
        return "%d file%s, %s" % (len(paths), "" if len(paths) == 1 else "s", where)
    return "%s and %d more, all %s" % (_notes_label(paths[:shown]), len(paths) - shown, where)


def _area_notes(roster, custom_dir, ak, warnings):
    """Per-area notes files under AgentKit/custom/notes/ (workspace-relative paths).

    Returns (area, director). `area` maps every specialist id to the footer context of its agent file: `notes_file`
    (its own file, seeded by build), `notes_more` (further files routed to it) and `notes_more_label`. `director` lists
    the files routed to nobody, which the root AGENTS.md names for the Director. Any other *.md in the folder is routed
    by a `roles: [id, id]` frontmatter line (same syntax as skills) or `all_roles: true`; without one it is the
    Director's. A file named after a role that is not active is left alone (it is that role's own file). A file whose
    frontmatter does not parse is skipped with a warning, like a malformed custom role."""
    base = ak + "custom/notes/"
    area = OrderedDict()
    for role in roster.specialists:
        area[role.id] = OrderedDict([("notes_file", base + role.id + ".md"), ("notes_more", []),
                                     ("notes_more_label", "")])
    director = []
    folder = os.path.join(custom_dir, "notes") if custom_dir else ""
    if not folder or not os.path.isdir(folder):
        return area, director
    known = set(roster_mod.load_all("role", custom_dir))     # every role id, active or not
    for name in sorted(os.listdir(folder)):
        stem, ext = os.path.splitext(name)
        full = os.path.join(folder, name)
        if ext != ".md" or name.startswith("_") or not os.path.isfile(full) or stem in area:
            continue
        if stem in known and stem not in roster.roles:
            continue                      # an inactive role's own file: left alone until the role is active again
        try:
            meta, _body = frontmatter.split(util.read_text(full, ""))
        except ValueError as exc:         # FrontmatterError, or a UTF-16 file that does not decode
            warnings.append("ignoring notes file %s: %s" % (full, exc))
            continue
        path = base + name
        targets = meta.get("roles")
        if isinstance(targets, str):
            targets = templating.split_conditions(targets)
        elif targets is not None and targets is not False and not isinstance(targets, (list, tuple)):
            warnings.append("ignoring notes file %s: `roles:` must be a list of role ids, not %r (for every role, "
                            "write `all_roles: true`)" % (full, targets))
            continue
        targets = [str(t) for t in (targets or [])]
        if meta.get("all_roles"):
            targets = list(roster.roles)
        if not targets:
            director.append(path)
            continue
        for ident in targets:
            if ident in area:
                area[ident]["notes_more"].append(path)
            elif ident in roster.roles:   # the director, named by id
                if path not in director:
                    director.append(path)
            elif ident not in known:
                warnings.append("notes file %s names unknown role %r in `roles:`" % (full, ident))
    for entry in area.values():
        entry["notes_more_label"] = _notes_label(entry["notes_more"])
    return area, director


def _git_exclude_rel(det, answers):
    """Workspace-relative path of the info/exclude file git reads for this repo (a .git FILE, as in worktrees and
    submodules, is followed to the real git dir), or None when it cannot be resolved."""
    try:
        path = git_exclude_file(det.vcs_root)
        if not path or not os.path.isdir(os.path.dirname(os.path.dirname(path))):
            return None
        return util.relposix(path, _workspace(det, answers))
    except (IOError, OSError, ValueError):      # unreadable .git file, or a different drive than the workspace
        return None


def _git_exclude_patterns(det, answers, owned):
    """info/exclude lines for workspace-relative `owned` paths. git reads them relative to the work tree root, which
    is above the workspace when agents are opened in a project subfolder. Files outside the work tree are skipped
    (git never sees them); None when the paths cannot be related (different drive)."""
    ws = _workspace(det, answers)
    out = []
    for p in owned:
        try:
            rel = util.relposix(os.path.join(ws, *p.split("/")), det.vcs_root)
        except ValueError:
            return None
        if rel != ".." and not rel.startswith("../"):
            out.append("/" + _GLOB_SPECIAL.sub(r"\\\1", rel))
    return out


_GLOB_SPECIAL = re.compile(r"([*?\[\\])")


def gitattributes_pattern(rel):
    """A .gitattributes pattern matching exactly the workspace-relative file `rel` (the .gitattributes file is at the
    workspace root). Glob characters are escaped and the leading "/" anchors it (and keeps a "#" or "!" in a folder
    name from starting a comment or a negation). A path with whitespace or a double quote is written in git's C-style
    quotes, since a bare pattern ends at the first whitespace."""
    pattern = "/" + _GLOB_SPECIAL.sub(r"\\\1", rel)
    if re.search(r'[\s"]', pattern):
        pattern = '"%s"' % (pattern.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t")
                            .replace("\n", "\\n").replace("\r", "\\r"))
    return pattern


def gitattributes_lines(crlf_files, lf_files):
    """The .gitattributes block: line endings for AgentKit's own launchers only (cmd.exe needs CRLF for the .cmd
    files, sh needs LF for the POSIX ones), so the team's own *.bat / *.cmd files and their rules are never touched."""
    lines = ["%s text eol=crlf" % gitattributes_pattern(p) for p in sorted(set(crlf_files))]
    lines += ["%s text eol=lf" % gitattributes_pattern(p) for p in sorted(set(lf_files))]
    return "\n".join(lines) + "\n"


def _workspace(det, answers):
    return profile.workspace_dir(det, answers)     # the same validated workspace cli writes into


def _module_deps(module_dir):
    from agentkit import detect
    return detect.build_cs_deps(module_dir)
