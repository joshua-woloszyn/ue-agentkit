"""Load roles / rules / skills from content (+ AgentKit/custom), filter by conditions, render bodies."""

import os
import re
from collections import OrderedDict

from agentkit import _content, frontmatter, templating, util

DETAILS_MARKER = "<!-- details -->"
SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
SKILL_EXTENSION_KEYS = ("requires", "allowed-tools", "roles", "all_roles")
# Ids become file names (AgentKit/roles/<id>.md, .claude/agents/uak-<id>.md, ...): same rule as adapter ids.
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
ID_MAX = 64
# Rules inlined into the root AGENTS.md whatever the size budget (unless their frontmatter says `always: false`).
ALWAYS_ON = ("ue-core", "agent-safety")


class Item(object):
    """A role, rule or skill after loading. `meta` is frontmatter, `template` the unrendered body."""

    def __init__(self, kind, ident, meta, template, source, files=None):
        self.kind = kind
        self.id = ident
        self.meta = meta
        self.template = template
        self.source = source          # content path or custom file path
        self.files = files or OrderedDict()   # skills: extra relative files -> template text
        self.body = ""                # rendered
        self.line_offset = 0          # 7.1: the lines of the file before the body (frontmatter), for messages
        self.rendered_files = OrderedDict()

    @property
    def requires(self):
        """The conditions as a list of strings (load_all has already normalized and warned about odd values)."""
        req = self.meta.get("requires") or []
        if isinstance(req, str):
            req = templating.split_conditions(req)
        elif not isinstance(req, (list, tuple)):
            req = []
        return [str(c) for c in req]

    def public(self):
        """Object exposed to templates (facts.roles / facts.rules / facts.skills)."""
        if self.kind == "role":
            return OrderedDict([("id", self.id), ("name", self.meta.get("name", self.id)),
                                ("description", self.meta.get("description", "")),
                                ("summary", first_sentence(self.meta.get("description", ""))),
                                ("brief", brief(self.meta.get("description", ""))),
                                ("agent_name", "uak-" + self.id),
                                ("readonly", bool(self.meta.get("readonly", False))),
                                ("tier", self.meta.get("tier", "specialist"))])
        if self.kind == "rule":
            return OrderedDict([("id", self.id), ("title", self.meta.get("title", self.id)),
                                ("description", self.meta.get("description", "")),
                                ("placement", self.meta.get("placement", "root")),
                                ("file", "rules/%s.md" % self.id)])
        return OrderedDict([("name", self.id), ("description", self.meta.get("description", "")),
                            ("summary", first_sentence(self.meta.get("description", "")))])


class ContentError(ValueError):
    """7.1: the roles, rules and skills cannot be put together, and the owner can repair it (a role file, an
    answer): the message says which file or answer and what to do. Setup prints it instead of a Python error
    listing; --uninstall goes on without the texts, --doctor reports it as a finding."""


def where(item):
    """7.1: the file a role, rule or skill came from, for a message: the custom file, the owner's override of a
    built-in one, or the kit's own file."""
    source = str(item.source).split(", changed by ")[0]
    if os.path.isabs(source) or os.path.exists(source):
        return source
    return _content.where(source)


def brief(text, limit=120):
    """A role's "when to use it" for the root AGENTS.md list: its description without parentheses, up to the colon
    that starts its list of topics ("Use for NPC and game AI"), at most `limit` characters. The full description
    stays in the Director's Specialists table and in the role's own files."""
    text = re.sub(r"\s*\([^()]*\)", "", " ".join(str(text).split()))
    head = text.split(": ", 1)[0]
    if len(head) >= 12:
        text = head
    text = first_sentence(text, limit)
    return text[:-1] if text.endswith(".") and not text.endswith("...") else text


def first_sentence(text, limit=160):
    text = " ".join(str(text).split())
    m = re.match(r"^(.+?[.!?])(\s|$)", text)
    out = m.group(1) if m else text
    if len(out) <= limit:
        return out
    cut = out[: limit - 3]
    if " " in cut[limit // 2:]:
        cut = cut[: cut.rindex(" ")]      # end on a word boundary
    return cut.rstrip(" ,;:-") + "..."


def valid_id(ident):
    return bool(ID_RE.match(ident)) and len(ident) <= ID_MAX


# --------------------------------------------------------------------------- loading

def _load_md(kind, path, text, source):
    meta, body = frontmatter.split(text)
    # A role's `name` is its display name ("AI Engineer"), so only skills fall back to `name` for the id.
    ident = meta.get("id") or (meta.get("name") if kind == "skill" else None) \
        or os.path.splitext(os.path.basename(path))[0]
    item = Item(kind, str(ident), meta, body, source)
    whole = text.replace("\r\n", "\n")
    item.line_offset = whole.count("\n", 0, max(0, len(whole) - len(body)))
    return item


def load_builtin(kind):
    folder = {"role": "roles/", "rule": "rules/", "skill": "skills/"}[kind]
    items = OrderedDict()
    paths = _content.listdir(folder)
    if kind == "skill":
        for path in paths:
            parts = path.split("/")
            if len(parts) == 3 and parts[2] == "SKILL.md":
                item = _load_md(kind, path, _content.read(path), path)
                item.id = parts[1]
                for other in paths:
                    if other.startswith("skills/%s/" % parts[1]) and other != path:
                        item.files[other[len("skills/%s/" % parts[1]):]] = _content.read(other)
                items[item.id] = item
    else:
        for path in paths:
            if path.endswith(".md") and path.count("/") == 1:
                item = _load_md(kind, path, _content.read(path), path)
                if kind == "role":
                    prefix = "roles/%s/" % item.id
                    for other in paths:
                        if other.startswith(prefix) and other.endswith(".md") and not os.path.basename(other).startswith("_"):
                            item.files[other[len(prefix):]] = _content.read(other)
                items[item.id] = item
    return items


def load_custom(kind, custom_dir, warnings=None):
    """User items from AgentKit/custom/{roles,rules,skills}; same format as built-ins.

    Items whose id is not lowercase letters, digits and dashes are skipped (ids become file names, so an id like
    `../../x` would otherwise write outside the project); each skip is reported in `warnings` when given.
    """
    items = OrderedDict()
    if not custom_dir:
        return items
    folder = os.path.join(custom_dir, {"role": "roles", "rule": "rules", "skill": "skills"}[kind])
    if not os.path.isdir(folder):
        return items
    if kind == "skill":
        for name in sorted(os.listdir(folder)):
            skill_md = os.path.join(folder, name, "SKILL.md")
            if os.path.isfile(skill_md):
                try:
                    item = _load_md(kind, skill_md, util.read_text(skill_md, ""), skill_md)
                except frontmatter.FrontmatterError as exc:
                    if warnings is not None:
                        warnings.append("ignoring custom skill %s: %s" % (skill_md, exc))
                    continue
                item.id = name
                base = os.path.join(folder, name)
                for dirpath, _d, files in os.walk(base):
                    for f in files:
                        full = os.path.join(dirpath, f)
                        if full != skill_md:
                            item.files[util.relposix(full, base)] = util.read_text(full, "")
                if _check_id(item, warnings):
                    items[item.id] = item
    else:
        for name in sorted(os.listdir(folder)):
            if name.endswith(".md") and not name.startswith("_"):
                full = os.path.join(folder, name)
                try:
                    item = _load_md(kind, full, util.read_text(full, ""), full)
                except frontmatter.FrontmatterError as exc:
                    if warnings is not None:
                        warnings.append("ignoring custom %s %s: %s" % (kind, full, exc))
                    continue
                if kind == "role":
                    ref_dir = os.path.join(folder, item.id)
                    if os.path.isdir(ref_dir):
                        for dirpath, _d, files in os.walk(ref_dir):
                            for f in sorted(files):
                                if f.endswith(".md") and not f.startswith("_"):
                                    rfull = os.path.join(dirpath, f)
                                    item.files[util.relposix(rfull, ref_dir)] = util.read_text(rfull, "")
                if _check_id(item, warnings):
                    items[item.id] = item
    return items


def _check_id(item, warnings):
    if valid_id(item.id):
        return True
    if warnings is not None:
        warnings.append("ignoring custom %s %s: its id %r must be lowercase letters, digits and dashes (max %d)"
                        % (item.kind, item.source, item.id, ID_MAX))
    return False


# Frontmatter keys that hold id lists and may be patched additively in an override: `skills+: [x]` appends,
# `skills-: [y]` removes, `skills: [...]` still replaces the whole list (frontmatter.py; AgentKit/custom/README.md).
LIST_KEYS = ("skills", "rules", "requires", "applies_to", "owns")
# 7.8 / 10.55 (O1): skills the kit renamed or folded: an override written for the old name still means the skill
SKILL_RENAMES = {"touched-files-list": "report", "uak-map": "uak-impact"}


def _list_for(key, value):
    """A frontmatter value as a list. Ids (skills, rules, requires) split on commas; globs (applies_to, owns) do
    not, since a glob may hold commas inside braces."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if key in ("applies_to", "owns") else templating.split_conditions(value)
    if not isinstance(value, (list, tuple)):      # only from a built-in file: merge_meta drops a custom scalar
        value = [value]
    out = [str(v) for v in value]
    return [SKILL_RENAMES.get(v, v) for v in out] if key == "skills" else out


def _shown(value):
    """A frontmatter scalar as the user wrote it (`true`, not Python's `True`)."""
    return ("true" if value else "false") if isinstance(value, bool) else repr(value)


def _not_a_list(value):
    """A frontmatter value that cannot stand for a list: not empty, not a string, not a list (`true`, a number)."""
    return value is not None and value is not False and not isinstance(value, (str, list, tuple))


def merge_meta(base, patch, warnings=None, what=""):
    """base frontmatter patched by an override's frontmatter. Plain keys replace; `<key>+` and `<key>-` add to or
    remove from the list under <key> (strings count as one-item lists); both are applied after a plain `<key>`.
    A + or - on a key that is not a list key is ignored with a warning. A list key given a value that is not a list
    (`skills: true`, `requires+: 3`) is ignored with a warning: the base list is kept, never replaced by it."""
    merged = OrderedDict(base)
    plus, minus = [], []
    for key, value in patch.items():
        name = key[:-1] if key.endswith(("+", "-")) else key
        if name in LIST_KEYS and _not_a_list(value):
            if warnings is not None:
                if name != key:
                    outcome = "nothing was added or removed"
                elif name in base:
                    outcome = "the built-in list was kept (to add to it, write `%s+: [...]`)" % name
                else:
                    outcome = "the field was left out"
                warnings.append("%s: ignored `%s: %s`, which must be a list; %s"
                                % (what, key, _shown(value), outcome))
            continue
        if key.endswith("+") and key[:-1] in LIST_KEYS:
            plus.append((key[:-1], value))
        elif key.endswith("-") and key[:-1] in LIST_KEYS:
            minus.append((key[:-1], value))
        elif key.endswith("+") or key.endswith("-"):
            if warnings is not None:
                warnings.append("%s: ignored %r; only these list keys can be patched with + or -: %s"
                                % (what, key, ", ".join(LIST_KEYS)))
        else:
            merged[key] = value
    for key, value in plus:
        current = _list_for(key, merged.get(key))
        for v in _list_for(key, value):
            if v not in current:
                current.append(v)
        merged[key] = current
    for key, value in minus:
        drop = set(_list_for(key, value))
        merged[key] = [v for v in _list_for(key, merged.get(key)) if v not in drop]
    return merged


def load_all(kind, custom_dir=None, warnings=None):
    """Built-ins overlaid with custom items; a custom item with the same id replaces/extends the built-in.

    A custom file with frontmatter only (no body) changes just those fields; `skills+`, `skills-`, `rules+`,
    `rules-` (and the other LIST_KEYS) patch a list instead of replacing it. A custom file with a body replaces the
    built-in, but its list keys may still use + and - against the built-in's lists."""
    items = load_builtin(kind)
    for ident, custom in load_custom(kind, custom_dir, warnings).items():
        what = "custom %s %s" % (kind, custom.source)
        if ident in items and custom.template.strip() == "":
            # Frontmatter-only override: merge metadata, keep built-in body.
            items[ident].meta = merge_meta(items[ident].meta, custom.meta, warnings, what)
            items[ident].files.update(custom.files)
            items[ident].source = "%s, changed by %s" % (items[ident].source, custom.source)
        elif ident in items:
            # A body override replaces the built-in, fields included: an omitted `requires` or `readonly` means what
            # it says. Only a list the file patches with + or - starts from the built-in's list.
            base = OrderedDict((k, v) for k, v in items[ident].meta.items()
                               if k in LIST_KEYS and (k + "+" in custom.meta or k + "-" in custom.meta))
            custom.meta = merge_meta(base, custom.meta, warnings, what)
            items[ident] = custom
        else:
            custom.meta = merge_meta(OrderedDict(), custom.meta, warnings, what)
            items[ident] = custom
    for item in items.values():
        _normalize_lists(item, warnings)
    return items


def _normalize_lists(item, warnings):
    """`requires` (and a rule's `applies_to`) as a list of strings, so a malformed custom file never crashes setup,
    --doctor or --uninstall: `requires: true` or `requires: [true]` is dropped with a warning naming the file.
    Conditions split on commas; globs do not (a glob may hold commas inside braces)."""
    keys = ("requires", "applies_to") if item.kind == "rule" else ("requires",)
    for key in keys:
        value = item.meta.get(key)
        if value is None or value is False:
            continue
        if isinstance(value, str):
            value = templating.split_conditions(value) if key == "requires" else [value]
        elif not isinstance(value, (list, tuple)):
            if warnings is not None:
                warnings.append("%s %s (%s): ignored `%s: %s`, which must be a list"
                                % (item.kind, item.id, item.source, key, _shown(value)))
            value = []
        good = [v for v in value if isinstance(v, str)]
        if len(good) != len(value) and warnings is not None:
            warnings.append("%s %s (%s): ignored %s in `%s:`; each entry must be text, such as %s"
                            % (item.kind, item.id, item.source,
                               ", ".join(_shown(v) for v in value if not isinstance(v, str)), key,
                               "`cpp` or `features:ui`" if key == "requires" else '`"Source/**"`'))
        item.meta[key] = good


# --------------------------------------------------------------------------- selection + rendering

class Roster(object):
    def __init__(self, roles, rules, skills, warnings=None):
        self.roles = roles      # OrderedDict id -> Item (active, rendered)
        self.rules = rules
        self.skills = skills
        self.warnings = warnings or []    # problems with AgentKit/custom content (shown as setup notes)

    @property
    def director(self):
        for r in self.roles.values():
            if r.meta.get("tier") == "director":
                return r
        return None

    @property
    def specialists(self):
        return [r for r in self.roles.values() if r.meta.get("tier") != "director"]


def _active(items, facts, enable=(), disable=()):
    out = OrderedDict()
    for ident, item in items.items():
        if ident in disable:
            continue
        if ident in enable or templating.check_all(item.requires, facts):
            out[ident] = item
    return out


def select(facts, answers, custom_dir=None, strict=False):
    """Pick active items, publish them into facts, then render all bodies. Returns Roster."""
    enable = set(answers.get("roles_enable") or [])
    disable = set(answers.get("roles_disable") or [])
    warnings = []
    every_role = load_all("role", custom_dir, warnings)
    roles = _active(every_role, facts, enable, disable)
    if not any(r.meta.get("tier") == "director" for r in roles.values()):
        raise ContentError(no_director_why(every_role, disable, custom_dir))
    rules = _active(load_all("rule", custom_dir, warnings), facts)
    every_skill = load_all("skill", custom_dir, warnings)
    skills = _active(every_skill, facts)

    # Skills route themselves to roles: `roles: [gameplay-engineer, director]` or `all_roles: true` in a skill's
    # frontmatter adds it to those roles' skill lists (agents with a per-subagent skills field then load it), so a
    # project skill in AgentKit/custom/skills reaches the specialists without editing every role.
    known_roles = set(every_role)
    known_skills = set(every_skill)
    for role in roles.values():           # id lists as lists; a value that is not one (`skills: true`) is dropped
        for key in ("skills", "rules"):
            role.meta[key] = _id_list(role.meta.get(key), warnings, "`%s:` of role %s" % (key, role.id))
        role.meta["skills"] = [SKILL_RENAMES.get(s, s) for s in role.meta["skills"]]   # 7.8: a renamed skill
    for skill in skills.values():
        targets = _id_list(skill.meta.get("roles"), warnings, "`roles:` of skill %s" % skill.id)
        if skill.meta.get("all_roles"):
            targets = [r for r in roles if not (skill.id == "uak-impact" and r == "housekeeper")]
        for ident in targets:
            if ident not in roles:
                if ident not in known_roles and warnings is not None:
                    warnings.append("skill %s names unknown role %r in `roles:`" % (skill.id, ident))
                continue
            wanted = _id_list(roles[ident].meta.get("skills"))
            if skill.id not in wanted:
                roles[ident].meta["skills"] = wanted + [skill.id]

    # Role skill and rule lists only keep active items.
    for role in roles.values():
        wanted = _id_list(role.meta.get("skills"))
        for ident in wanted:
            if ident not in known_skills and warnings is not None:
                warnings.append("role %s lists unknown skill %r" % (role.id, ident))
        role.meta["skills"] = [s for s in wanted if s in skills]
        role.meta["rules"] = role_rules(role, rules)
    facts["role_ids"] = list(roles)         # for templates: `{% if role_ids:qa-engineer %}`

    facts["roles"] = [r.public() for r in roles.values()]
    facts["specialists"] = [r.public() for r in roles.values() if r.meta.get("tier") != "director"]
    facts["rules"] = [r.public() for r in rules.values()]
    facts["skills"] = [s.public() for s in skills.values()]

    for collection in (roles, rules, skills):
        for item in collection.values():
            source = where(item)
            item.body = templating.render(item.template, facts, strict=strict, source=source,
                                          line_offset=item.line_offset).strip() + "\n"
            for rel, text in item.files.items():
                item.rendered_files[rel] = templating.render(
                    text, facts, strict=strict, source=os.path.join(os.path.dirname(source), *rel.split("/"))
                    if os.path.isabs(source) else "%s (its file %s)" % (source, rel))
    for role in roles.values():
        section = role_rules_section(role, rules, facts)
        if section:
            role.body = role.body.rstrip("\n") + "\n\n" + section
    return Roster(roles, rules, skills, warnings)


def kit_roles():
    """7.1: the kit's own role files, read without AgentKit/custom/overrides (which may hold a role file too)."""
    saved = list(_content.OVERRIDE_ROOTS)
    _content.OVERRIDE_ROOTS[:] = []
    try:
        return load_builtin("role")
    finally:
        _content.OVERRIDE_ROOTS[:] = saved


def role_wall_changes(custom_dir):
    """7.1: where a file of the owner's (AgentKit/custom/roles/, or a role file in AgentKit/custom/overrides/roles/)
    changes what holds a built-in role back: [OrderedDict(id, name, what, was, now, file)], `what` one of
    - "writable": a read-only role of the kit (code reviewer, Kit Doctor) is no longer read-only;
    - "tier": its tier changed (specialist / director);
    - "skills": a read-only role's list of skills changed (the nearest thing a role file has to a tool list).
    A file that cannot be read as a role counts as no change here: setup reports that mistake itself."""
    try:
        kit = kit_roles()
        now = load_all("role", custom_dir)
    except (ValueError, IOError, OSError):
        return []
    out = []
    for ident, base in kit.items():
        mine = now.get(ident)
        if mine is None:
            continue
        source = str(mine.source)
        path = source.split(", changed by ")[-1] if ", changed by " in source else where(mine)
        name = base.meta.get("name", ident)

        def add(what, was, new):
            out.append(OrderedDict([("id", ident), ("name", name), ("what", what), ("was", was), ("now", new),
                                    ("file", path)]))
        if base.meta.get("readonly") and not mine.meta.get("readonly"):
            add("writable", "read-only", "may write")
        if base.meta.get("tier", "specialist") != mine.meta.get("tier", "specialist"):
            add("tier", str(base.meta.get("tier", "specialist")), str(mine.meta.get("tier", "specialist")))
        if base.meta.get("readonly"):
            was, new = _id_list(base.meta.get("skills")), _id_list(mine.meta.get("skills"))
            extra = [key for key in ("tools", "allowed-tools", "disallowedTools") if key in mine.meta]
            if sorted(was) != sorted(new) or extra:
                add("skills", ", ".join(was) or "none",
                    (", ".join(new) or "none") + ("".join("; `%s:` set" % key for key in extra)))
    return out


def no_director_why(every_role, disable, custom_dir):
    """7.1: why no Director role is active, as a plain message that names the answer or the file and the fix.
    The Director is the main chat of every agent: setup cannot write the team without it."""
    lead = "AgentKit cannot set up the team without the Director (the main agent that plans and hands out the work). "
    directors = [r for r in every_role.values() if r.meta.get("tier") == "director"]
    switched_off = [r.id for r in directors if r.id in disable]
    if switched_off:
        return lead + ("The answer \"roles_disable\" switches it off: it lists %s. Take %s out of \"roles_disable\" "
                       "(in AgentKit/project.json under \"answers\", or in your --answers file) and run setup again."
                       % (", ".join("\"%s\"" % i for i in switched_off), "it" if len(switched_off) == 1 else "them"))
    mine = every_role.get("director")
    if mine is not None and mine.meta.get("tier") != "director":
        path = where(mine)
        return lead + ("Your role file %s replaces the kit's Director role but has no `tier: director` line in its "
                       "frontmatter (the lines between the two `---` at the top). Add that line, or move the file "
                       "out of %s, then run setup again." % (path, os.path.join(custom_dir or "AgentKit/custom",
                                                                               "roles")))
    if directors:
        off = directors[0]
        return lead + ("The Director role (%s) is switched off by its own `requires:` line (%s), which this project "
                       "does not meet. Take that line out, then run setup again." % (
                           where(off), ", ".join(off.requires) or "empty"))
    return lead + ("No role file has `tier: director`. Check the files in %s (and in AgentKit/custom/overrides/roles), "
                   "then run setup again." % os.path.join(custom_dir or "AgentKit/custom", "roles"))


def is_always(rule):
    """Always-on rules are inlined into the root AGENTS.md first; generate._fit links one only as its last shrink step
    (never ue-core, agent-safety or reporting) and says so in a setup note."""
    return bool(rule.meta.get("always", rule.id in ALWAYS_ON))


def _id_list(value, warnings=None, what=""):
    """A frontmatter id list: a list, or a comma-separated string. Any other value (`true`, a number) is ignored,
    with a warning about `what` when `warnings` is given, instead of failing the whole setup run."""
    if isinstance(value, str):
        value = templating.split_conditions(value)
    elif value is not None and value is not False and not isinstance(value, (list, tuple)):
        if warnings is not None:
            warnings.append("ignoring %s: it must be a list of ids, not %r" % (what, value))
        return []
    return [str(v) for v in (value or [])]


def role_rules(role, rules):
    """Active rule ids that apply to a role: every rule marked `all_roles: true` (game type, version control: they
    apply to whatever the role touches), then its frontmatter `rules` list. Always-on rules are left out (they are
    in the root AGENTS.md). The Director works from the root AGENTS.md, so it only gets its own list."""
    out = []
    if role.meta.get("tier") != "director":
        out.extend(r.id for r in rules.values() if r.meta.get("all_roles") and not is_always(r))
    out.extend(r for r in _id_list(role.meta.get("rules")) if r in rules and r not in out and not is_always(rules[r]))
    return out


def role_rules_section(role, rules, facts):
    """Markdown appended to a role body: the rule files this role must read (and on-demand skill names for
    specialists, so Claude Code loads skills on demand instead of preloading every SKILL.md into context)."""
    ids = role.meta.get("rules") or []
    skill_ids = role.meta.get("skills") or []
    is_director = role.meta.get("tier") == "director"
    if not ids and is_director:
        return ""
    base = facts["paths"]["agentkit"] + "rules/"
    lines = ["## Rules for this role", "Read the matching rule file before you work in that area:"]
    for ident in ids:
        lines.append("- %s: `%s%s.md`" % (rules[ident].meta.get("title", ident), base, ident))
    always = [r.id for r in rules.values() if is_always(r)]
    if always:
        # the root guide: the root AGENTS.md, or AgentKit/AGENTS.local.md in local mode when the team's AGENTS.md is in
        # version control (facts root_guide)
        guide = ("`%s`" % facts["root_guide"]) if facts.get("root_guide_local") else "the root `AGENTS.md`"
        lines.append("- Always on (in %s: summarized there, or linked under More rules when the file had no room; then read it): %s"
                     % (guide, ", ".join("`%s%s.md`" % (base, ident) for ident in always)))
    if not is_director and skill_ids:
        lines.append("- Skills (load on demand when relevant): %s" % ", ".join("`%s`" % s for s in skill_ids))
    return "\n".join(lines) + "\n"


def rule_essentials(rule, body=None):
    """The part of a rule above the details marker (inlined into AGENTS.md files). `body`: the rule rendered with
    other facts (generate._fit's project-relative paths) instead of its own rendered body."""
    body = rule.body if body is None else body
    if DETAILS_MARKER in body:
        body = body.split(DETAILS_MARKER, 1)[0]
    body = re.sub(r"^\s*#+\s*Essentials\s*\n", "", body.strip() + "\n", count=1)
    return body.strip() + "\n"


def rule_full(rule):
    return rule.body.replace(DETAILS_MARKER + "\n", "").replace(DETAILS_MARKER, "")


def skill_frontmatter(skill):
    meta = OrderedDict()
    meta["name"] = skill.id
    meta["description"] = skill.meta.get("description", "")
    for key, value in skill.meta.items():
        if key in ("name", "description") or key in SKILL_EXTENSION_KEYS:
            continue
        meta[key] = value
    return meta


def validate_skill(skill):
    problems = []
    if not SKILL_NAME_RE.match(skill.id) or len(skill.id) > 64:
        problems.append("skill name %r does not match the Agent Skills naming rules" % skill.id)
    desc = skill.meta.get("description", "")
    if not desc or len(desc) > 1024:
        problems.append("skill %s: description must be 1-1024 characters" % skill.id)
    return problems
