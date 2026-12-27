"""Lint every agent file (source templates and rendered outputs across all 21 built-in agents) against the fixed
UE AgentKit Agent File Standards (dev/AGENT_FILE_STANDARDS.md).

Usage:
    python3 -I dev/tools/lint_agent_files.py [SRC_TREE] [--audit] [--strict] [--json]

Modes:
    default  : check source files + rendered outputs across 5 project combos (including parent-folder and plugin);
               exit 1 on hard errors (warnings printed)
    --strict : also exit 1 on warnings
    --audit  : print every finding (errors and warnings) grouped by 5 -> 1 priority scale
    --json   : print structured JSON findings (with summary counts)

Zero external dependencies (Python 3.8+ stdlib only; uses tomllib when on Python 3.11+).
"""
import glob
import json
import os
import re
import shutil
import sys
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(HERE)
import testpaths  # noqa: E402

# --------------------------------------------------------------------------- fixed standards (AGENT_FILE_STANDARDS.md)

LIMITS = {
    "root_budget": 11700,
    "nested_budget": 8192,
    "codex_chain": 32 * 1024,
    "agy_rule_hard": 24000,
    "agy_always_agg": 80000,
    "pointer_warn_bytes": 4 * 1024,
    "pointer_hard_bytes": 8 * 1024,
    "pointer_warn_lines": 60,
    "digest_warn_bytes": 4608,
    "digest_hard_bytes": 6 * 1024,
    "digest_warn_lines": 50,
    "digest_hard_lines": 60,
    "rule_ess_always_warn_b": 2048,
    "rule_ess_always_hard_b": 3584,
    "rule_ess_always_warn_l": 25,
    "rule_ess_always_hard_l": 40,
    "rule_ess_other_warn_b": 3072,
    "rule_ess_other_hard_b": 4608,
    "rule_ess_other_warn_l": 32,
    "rule_ess_other_hard_l": 50,
    "rule_full_warn_b": 11500,        # approaching Devin/Windsurf 12,000-char cap
    "rule_full_hard_b": 23500,        # below Antigravity 24,000-byte cut
    "role_spec_warn_b": 14 * 1024,
    "role_spec_hard_b": 20 * 1024,
    "role_spec_warn_l": 180,
    "role_spec_hard_l": 260,
    "role_heavy_warn_b": 24 * 1024,   # director, kit-doctor
    "role_heavy_hard_b": 32 * 1024,
    "role_heavy_warn_l": 280,
    "role_heavy_hard_l": 360,
    "role_desc_warn": 320,
    "rule_desc_warn": 250,
    "skill_min_lines": 15,
    "skill_warn_lines": 160,
    "skill_hard_lines": 300,
    "skill_warn_bytes": 14 * 1024,
    "skill_hard_bytes": 22 * 1024,
    "skill_desc_min": 40,
    "skill_desc_warn_max": 500,
    "skill_desc_hard_max": 1024,
    "skill_code_block_warn": 35,
    "ref_warn_lines": 220,
    "ref_hard_lines": 350,
    "ref_warn_bytes": 8 * 1024,
    "ref_hard_bytes": 14 * 1024,
    "prose_line_warn": 600,
    "density_warn_bpl": 240,
    "ignore_warn_bytes": 1024,
    "ignore_warn_lines": 30,
}

HEAVY_ROLES = frozenset(("director", "kit-doctor"))
VALID_PLACEMENTS = frozenset(("root", "source", "config", "none"))
VALID_TIERS = frozenset(("director", "specialist"))
SKILL_TRIGGER_RE = re.compile(r"^(use when|use for|run when|use to|use before|use after|use this)\b", re.I)
RULE_TRIGGER_RE = re.compile(r"^(read |use |apply |follow |check |before |when |for |always |rules |never )", re.I)
VERIFY_RE = re.compile(
    r"(^#+\s*.*(?:verif|report back|authority checklist|tell the human)|"
    r"\bverif|\buak\s+(?:test|build|check|logs|doctor|impact|status|tidy|report|pystub|problems|server|clients)\b|"
    r"DataValidation|\bcompile\b|\bscreenshot\b|read[- ]back|\bconfirm\b|sizes before and after|check\s+that|"
    r"\bstat\s+[A-Z])", re.I | re.M)

ALLOWED_HOME_NAMES = frozenset((
    "devuser", "user", "username", "youruser", "your_user", "your name", "you", "name",
    "me", "alice", "bob", "antigravity", "<user>", "<username>", "<name>", "%username%",
))
REAL_HOME_RE = re.compile(
    r"(?:[A-Za-z]:\\Users\\|(?<![A-Za-z0-9_])/(?:Users|home)/)([A-Za-z0-9_.-]{2,32})(?:[/\\]|$)")
SECRET_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AIza[A-Za-z0-9_-]{30,}|"
    r"AKIA[0-9A-Z]{16})\b")
UNRENDERED_RE = re.compile(r"\{\{[^{}\n]{1,80}\}\}|\{%\s*(?:if|elif|else|endif|for|endfor)\b")
TEMPLATE_DOC_FILES = frozenset(("AgentKit/custom/README.md", "AgentKit/README.md"))

STRICT_JSON_RE = re.compile(
    r"(?:^|/)(?:\.claude/settings(?:\.local)?\.json|\.agents/(?:hooks|mcp_config)\.json|"
    r"\.codex/hooks\.json|\.cursor/(?:hooks|mcp)\.json|\.github/hooks/[^/]+\.json|"
    r"\.factory/(?:hooks|mcp)\.json|\.qwen/settings\.json|\.mcp\.json|\.vscode/mcp\.json|"
    r"\.amp/settings\.json|\.augment/settings\.json|\.devin/mcp_config\.json|"
    r"\.junie/mcp/mcp\.json|\.kiro/settings/mcp\.json|"
    r"\.agents/plugins/[^/]+/(?:plugin|hooks/hooks)\.json|opencode\.json|"
    r"AgentKit/custom/hooks(?:/[^/]+)?\.json|AgentKit/(?:project|manifest)\.json)$")
JSONC_RE = re.compile(r"(?:^|/)(?:\.kilo/kilo\.jsonc|opencode\.jsonc|\.gemini/settings\.json)$")
POINTER_PATHS = frozenset((
    "CLAUDE.md", "GEMINI.md", "QWEN.md", ".github/copilot-instructions.md",
    ".continue/rules/uak-agents.md", ".aiassistant/rules/uak-agents.md", ".aider.conf.yml",
))
IGNORE_PATHS = frozenset((
    ".ignore", ".cursorignore", ".geminiignore", ".aiexclude", ".gitignore", ".gitattributes", ".agentkit.p4ignore",
))
HOST_AGENT_DIRS = (
    ".claude/agents/", ".agents/agents/", ".codex/agents/", ".cursor/agents/",
    ".github/agents/", ".gemini/agents/", ".devin/agents/", ".opencode/agents/",
    ".kilo/agents/", ".kiro/agents/", ".junie/agents/", ".factory/droids/",
    ".augment/agents/", ".qwen/agents/",
)
HOST_SKILL_DIRS = (".agents/skills/", ".claude/skills/", ".kiro/skills/", ".cline/skills/")
READONLY_ROLE_NAMES = ("uak-code-reviewer", "uak-kit-doctor")

BOILERPLATE_NORM = frozenset((
    "commands below use the posix launcher; cmd/powershell users run `agentkit/tools/uak.cmd` with the same arguments.",
    "you are a specialist. do not delegate to other agents; if work falls outside your scope, say so in your hand-back.",
    "## hand back to the director",
    "## verification",
    "## mission",
    "## you own",
))


class Finding(object):
    def __init__(self, level, severity, code, title, where, detail):
        self.level = level          # "error" | "warn"
        self.severity = severity    # 1..5
        self.code = code
        self.title = title
        self.where = where
        self.detail = detail

    def as_dict(self):
        return OrderedDict([
            ("level", self.level), ("severity", self.severity), ("code", self.code),
            ("title", self.title), ("where", self.where), ("detail", self.detail),
        ])


class Linter(object):
    def __init__(self):
        self.findings = []
        self._by_key = {}

    def add(self, level, severity, code, title, where, detail, dedupe_key=None):
        """Record finding; if dedupe_key already exists, keep the higher-severity or larger-detail entry."""
        key = dedupe_key or (level, code, where, title)
        existing = self._by_key.get(key)
        if existing is not None:
            if severity > existing.severity:
                existing.severity = severity
                existing.title = title
                existing.detail = detail
            return
        f = Finding(level, severity, code, title, where, detail)
        self._by_key[key] = f
        self.findings.append(f)

    def error(self, severity, code, title, where, detail, dedupe_key=None):
        self.add("error", severity, code, title, where, detail, dedupe_key)

    def warn(self, severity, code, title, where, detail, dedupe_key=None):
        self.add("warn", severity, code, title, where, detail, dedupe_key)


# --------------------------------------------------------------------------- helpers

def _strip_code_fences(text):
    in_fence = False
    for idx, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            yield idx, line


def _check_text_hygiene(linter, raw_bytes, rel):
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        linter.error(4, "UTF8_BOM", "UTF-8 BOM present", rel, "remove BOM so strict JSON/frontmatter parsers work")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        linter.error(5, "UTF8_INVALID", "Invalid UTF-8 encoding", rel, str(exc))
        return None
    if "\r\n" in text:
        linter.error(4, "LINE_END_LF", "CRLF line endings in LF source file", rel, "convert to LF (\\n)")
    if text and not text.endswith("\n"):
        linter.warn(1, "NO_TRAILING_NL", "Missing trailing newline", rel, "end file with a single newline")
    if "\n\n\n\n" in text:
        linter.warn(1, "BLANK_SPAM", "More than 2 consecutive blank lines", rel, "collapse extra blank lines")
    ws_lines = [i for i, l in enumerate(text.splitlines(), 1) if l.endswith((" ", "\t")) and l.strip()]
    if len(ws_lines) >= 3:
        linter.warn(1, "TRAILING_WS", "Trailing whitespace on %d lines" % len(ws_lines), rel,
                    "first at line %d" % ws_lines[0])
    for m in REAL_HOME_RE.finditer(text):
        who = m.group(1)
        if who.lower() not in ALLOWED_HOME_NAMES and not who.startswith("<"):
            linter.error(5, "PRIVACY_PATH", "Hardcoded user home path (%r)" % m.group(0), rel,
                         "replace with placeholder devuser or a generic path")
    for m in SECRET_RE.finditer(text):
        linter.error(5, "SECRET_LEAK", "Possible secret/token literal", rel,
                     "remove hardcoded secret (%s...)" % m.group(0)[:8])
    return text


def _check_rendered_prose(linter, text, rel, combo):
    """Check rendered text for wall-of-text paragraphs and internal repeated lines (no template-branch false hits)."""
    long_lines = []
    seen = {}
    dupes = 0
    for idx, line in _strip_code_fences(text):
        s = line.strip()
        if not s or s.startswith(("|", "<!--", "#")):
            continue
        if len(s) > LIMITS["prose_line_warn"]:
            long_lines.append((idx, len(s)))
        norm = " ".join(s.strip(" \t-*#>").lower().split())
        if len(norm) >= 40 and norm not in BOILERPLATE_NORM:
            if norm in seen:
                dupes += 1
            else:
                seen[norm] = idx
    if long_lines:
        worst_line, worst_len = max(long_lines, key=lambda x: x[1])
        linter.warn(3 if worst_len >= 900 else 2, "WALL_OF_TEXT",
                    "Long rendered prose line(s) (%d lines > %d chars; max %d chars in %s)"
                    % (len(long_lines), LIMITS["prose_line_warn"], worst_len, combo),
                    rel, "break wall-of-text paragraphs into short bullets for readability",
                    dedupe_key=("warn", "WALL_OF_TEXT", rel))
    if dupes >= 2:
        linter.warn(2, "INTERNAL_REPEAT", "%d repeated rendered prose line(s) (in %s)" % (dupes, combo),
                    rel, "deduplicate repeated statements",
                    dedupe_key=("warn", "INTERNAL_REPEAT", rel))


def _check_skill_code_blocks(linter, text, rel):
    in_fence = False
    start = 0
    count = 0
    for idx, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            if not in_fence:
                in_fence = True
                start = idx
                count = 0
            else:
                if count > LIMITS["skill_code_block_warn"]:
                    linter.warn(2, "SKILL_LONG_CODE",
                                "Inline code block of %d lines at L%d (> %d)"
                                % (count, start, LIMITS["skill_code_block_warn"]),
                                rel, "move large boilerplate/tables to references/*.md and link from SKILL.md")
                in_fence = False
        elif in_fence:
            count += 1


# --------------------------------------------------------------------------- Part 1: source tree checks

def lint_sources(linter, src_tree, frontmatter, roster_mod):
    content_dir = os.path.join(src_tree, "content")
    known_roles = set(os.path.splitext(os.path.basename(p))[0]
                      for p in glob.glob(os.path.join(content_dir, "roles", "*.md")))
    known_rules = set(os.path.splitext(os.path.basename(p))[0]
                      for p in glob.glob(os.path.join(content_dir, "rules", "*.md")))
    known_skills = set(os.path.basename(os.path.dirname(p))
                       for p in glob.glob(os.path.join(content_dir, "skills", "*", "SKILL.md")))

    # 1. Rules
    for path in sorted(glob.glob(os.path.join(content_dir, "rules", "*.md"))):
        rel = os.path.relpath(path, src_tree).replace(os.sep, "/")
        text = _check_text_hygiene(linter, open(path, "rb").read(), rel)
        if text is None:
            continue
        stem = os.path.splitext(os.path.basename(path))[0]
        try:
            meta, body = frontmatter.split(text)
        except Exception as exc:  # noqa: BLE001
            linter.error(5, "FM_PARSE", "Invalid frontmatter", rel, str(exc))
            continue
        rid = str(meta.get("id") or "")
        if rid != stem or not roster_mod.valid_id(rid):
            linter.error(5, "RULE_ID", "Rule id mismatch or invalid slug (%r vs %r)" % (rid, stem), rel,
                         "set frontmatter id to match lowercase filename slug")
        if not meta.get("title"):
            linter.error(4, "RULE_TITLE", "Missing frontmatter title", rel, "add `title:` in frontmatter")
        desc = str(meta.get("description") or "").strip()
        if not desc:
            linter.error(4, "RULE_DESC", "Missing frontmatter description", rel, "add trigger description")
        else:
            if len(desc) > LIMITS["rule_desc_warn"]:
                linter.warn(2, "RULE_DESC_LEN",
                            "Rule description is %d chars (> %d)" % (len(desc), LIMITS["rule_desc_warn"]),
                            rel, "keep rule description concise for root AGENTS.md links")
            if not RULE_TRIGGER_RE.match(desc):
                linter.warn(1, "RULE_DESC_TRIGGER", "Rule description lacks trigger wording", rel,
                            "start description with 'Read before ...' or 'Use when ...'")
        place = str(meta.get("placement") or "root")
        if place not in VALID_PLACEMENTS:
            linter.error(4, "RULE_PLACEMENT", "Invalid placement %r" % place, rel,
                         "use one of: root, source, config, none")
        if roster_mod.DETAILS_MARKER not in body:
            linter.error(4, "RULE_SPLIT", "Missing `<!-- details -->` split marker", rel,
                         "rules must separate `## Essentials` and `## Details` with `<!-- details -->`")
        if not re.search(r"^##\s+Essentials\b", body, re.M):
            linter.error(4, "RULE_ESSENTIALS", "Missing `## Essentials` heading", rel,
                         "add `## Essentials` above `<!-- details -->`")
        if not re.search(r"^##\s+Details\b", body, re.M):
            linter.warn(2, "RULE_DETAILS", "Missing `## Details` heading", rel,
                        "add `## Details` below `<!-- details -->`")

    # 2. Roles
    for path in sorted(glob.glob(os.path.join(content_dir, "roles", "*.md"))):
        rel = os.path.relpath(path, src_tree).replace(os.sep, "/")
        text = _check_text_hygiene(linter, open(path, "rb").read(), rel)
        if text is None:
            continue
        stem = os.path.splitext(os.path.basename(path))[0]
        try:
            meta, body = frontmatter.split(text)
        except Exception as exc:  # noqa: BLE001
            linter.error(5, "FM_PARSE", "Invalid frontmatter", rel, str(exc))
            continue
        rid = str(meta.get("id") or "")
        if rid != stem or not roster_mod.valid_id(rid):
            linter.error(5, "ROLE_ID", "Role id mismatch or invalid slug (%r vs %r)" % (rid, stem), rel,
                         "set frontmatter id to match filename slug")
        if not meta.get("name"):
            linter.error(4, "ROLE_NAME", "Missing frontmatter name", rel, "add `name:` in frontmatter")
        tier = str(meta.get("tier") or "")
        if tier not in VALID_TIERS:
            linter.error(5, "ROLE_TIER", "Invalid or missing tier %r" % tier, rel,
                         "set `tier: director` or `specialist`")
        desc = str(meta.get("description") or "").strip()
        if not desc:
            linter.error(4, "ROLE_DESC", "Missing frontmatter description", rel, "add role description")
        elif len(desc) > LIMITS["role_desc_warn"]:
            linter.warn(2, "ROLE_DESC_LEN",
                        "Role description is %d chars (> %d)" % (len(desc), LIMITS["role_desc_warn"]),
                        rel, "shorten role description")
        if "readonly" not in meta or not isinstance(meta.get("readonly"), bool):
            linter.error(4, "ROLE_READONLY", "Missing boolean `readonly:` field", rel, "set `readonly: true` or `false`")
        for s in (meta.get("skills") or []):
            if str(s) not in known_skills:
                linter.error(4, "ROLE_UNKNOWN_SKILL", "Unknown skill %r in role frontmatter" % s, rel,
                             "fix or remove unknown skill id")
        for r in (meta.get("rules") or []):
            if str(r) not in known_rules:
                linter.error(4, "ROLE_UNKNOWN_RULE", "Unknown rule %r in role frontmatter" % r, rel,
                             "fix or remove unknown rule id")
        if tier == "specialist":
            if "Do not delegate" not in body:
                linter.error(5, "ROLE_NO_DELEGATE", "Specialist missing no-delegation wall text", rel,
                             "include 'Do not delegate' rule in specialist body")
            if not re.search(r"^##\s+Hand\s+back\b", body, re.I | re.M):
                linter.warn(2, "ROLE_HANDBACK", "Specialist missing `## Hand back` section", rel,
                            "add a clear `## Hand back to the Director` section")
        role_ref_dir = os.path.join(content_dir, "roles", stem)
        if os.path.isdir(role_ref_dir):
            for ref_path in sorted(glob.glob(os.path.join(role_ref_dir, "*.md"))):
                if not os.path.isfile(ref_path):
                    continue
                ref_rel = os.path.relpath(ref_path, src_tree).replace(os.sep, "/")
                ref_raw = open(ref_path, "rb").read()
                ref_text = _check_text_hygiene(linter, ref_raw, ref_rel)
                if ref_text is None:
                    continue
                ref_name = os.path.basename(ref_path)
                if ref_name not in body and ("%s/%s" % (stem, ref_name)) not in body:
                    linter.error(4, "ORPHAN_REF", "Unreferenced role reference file %s" % ref_name, ref_rel,
                                 "link it from %s or remove it" % rel)

    # 3. Skills & References
    for path in sorted(glob.glob(os.path.join(content_dir, "skills", "*", "SKILL.md"))):
        rel = os.path.relpath(path, src_tree).replace(os.sep, "/")
        text = _check_text_hygiene(linter, open(path, "rb").read(), rel)
        if text is None:
            continue
        slug = os.path.basename(os.path.dirname(path))
        try:
            meta, body = frontmatter.split(text)
        except Exception as exc:  # noqa: BLE001
            linter.error(5, "FM_PARSE", "Invalid frontmatter", rel, str(exc))
            continue
        name = str(meta.get("name") or "")
        if name != slug or not roster_mod.SKILL_NAME_RE.match(slug) or len(slug) > 64:
            linter.error(5, "SKILL_NAME", "Skill name/slug invalid (%r vs folder %r)" % (name, slug), rel,
                         "match Agent Skills lowercase slug rule and folder name")
        desc = str(meta.get("description") or "").strip()
        if not desc or len(desc) > LIMITS["skill_desc_hard_max"]:
            linter.error(5, "SKILL_DESC_CAP", "Skill description length %d outside 1..1024" % len(desc), rel,
                         "Agent Skills spec requires 1-1024 characters")
        else:
            if len(desc) < LIMITS["skill_desc_min"]:
                linter.warn(2, "SKILL_DESC_SHORT", "Skill description too short (%d chars < %d)"
                            % (len(desc), LIMITS["skill_desc_min"]), rel, "add concrete trigger keywords")
            elif len(desc) > LIMITS["skill_desc_warn_max"]:
                linter.warn(2, "SKILL_DESC_LONG", "Skill description is %d chars (> %d target)"
                            % (len(desc), LIMITS["skill_desc_warn_max"]), rel, "tighten description")
            if not SKILL_TRIGGER_RE.match(desc):
                linter.warn(2, "SKILL_DESC_TRIGGER", "Skill description does not start with trigger phrase", rel,
                            "start with 'Use when ...' or 'Use for ...' so agents match reliably")
        for r in (meta.get("roles") or []):
            if str(r) not in known_roles:
                linter.error(4, "SKILL_UNKNOWN_ROLE", "Unknown role %r in `roles:`" % r, rel,
                             "fix or remove unknown role id")
        if not VERIFY_RE.search(body):
            linter.warn(3, "SKILL_NO_VERIFY", "Skill lacks explicit verification step", rel,
                        "end skill with concrete verification (build/test/DataValidation/read-back)")
        _check_skill_code_blocks(linter, body, rel)

        # References inside this skill folder
        skill_dir = os.path.dirname(path)
        for ref_path in sorted(glob.glob(os.path.join(skill_dir, "references", "*"))):
            if not os.path.isfile(ref_path):
                continue
            ref_rel = os.path.relpath(ref_path, src_tree).replace(os.sep, "/")
            ref_raw = open(ref_path, "rb").read()
            ref_text = _check_text_hygiene(linter, ref_raw, ref_rel)
            if ref_text is None:
                continue
            ref_name = os.path.basename(ref_path)
            if ref_name not in body and ("references/" + ref_name) not in body:
                linter.error(4, "ORPHAN_REF", "Unreferenced skill file %s" % ref_name, ref_rel,
                             "link it from %s or remove it" % rel)
            rlines = len(ref_text.splitlines())
            rbytes = len(ref_raw)
            if rlines > LIMITS["ref_hard_lines"] or rbytes > LIMITS["ref_hard_bytes"]:
                linter.error(4, "REF_TOO_BIG", "Reference file too large (%dL, %dB)" % (rlines, rbytes), ref_rel,
                             "keep under %d lines / %d B" % (LIMITS["ref_hard_lines"], LIMITS["ref_hard_bytes"]))
            elif rlines > LIMITS["ref_warn_lines"] or rbytes > LIMITS["ref_warn_bytes"]:
                linter.warn(2, "REF_LARGE", "Reference file large (%dL, %dB)" % (rlines, rbytes), ref_rel,
                            "target <= %d lines / %d B" % (LIMITS["ref_warn_lines"], LIMITS["ref_warn_bytes"]))

    # 4. Instruction templates (all LF in source tree)
    for path in sorted(glob.glob(os.path.join(content_dir, "instructions", "*"))):
        if not os.path.isfile(path):
            continue
        rel = os.path.relpath(path, src_tree).replace(os.sep, "/")
        _check_text_hygiene(linter, open(path, "rb").read(), rel)


# --------------------------------------------------------------------------- Part 2: rendered outputs (all 21 agents)

def _check_toml(linter, text, rel):
    try:
        import tomllib  # Python 3.11+
    except ImportError:
        return None
    try:
        return tomllib.loads(text)
    except Exception as exc:  # noqa: BLE001
        linter.error(5, "TOML_INVALID", "Invalid TOML syntax", rel, str(exc))
        return None


def _check_hook_json(linter, path, doc):
    """Validate per-host hook schemas and timeout units across all 6 hook formats."""
    if not isinstance(doc, dict):
        return
    if path.endswith(".gemini/settings.json"):
        hooks = doc.get("hooks") or {}
        for ev, groups in hooks.items():
            for grp in (groups or []):
                for h in (grp.get("hooks") or []):
                    t = h.get("timeout")
                    if not isinstance(t, int) or t < 1000 or t > 30000:
                        linter.error(5, "HOOK_TIMEOUT_MS", "Gemini hook %s timeout must be 1000..30000 ms (got %r)"
                                     % (ev, t), path, "Gemini CLI uses milliseconds for hook timeouts")
    elif path.endswith(".github/hooks/uak-agentkit.json"):
        if doc.get("version") != 1:
            linter.error(5, "HOOK_COPILOT_VER", "Copilot hook file missing version: 1", path, "set version: 1")
        for ev, items in (doc.get("hooks") or {}).items():
            for it in (items or []):
                t = it.get("timeoutSec")
                if not isinstance(t, int) or t < 1 or t > 30:
                    linter.error(5, "HOOK_TIMEOUT_SEC", "Copilot hook %s bad timeoutSec (%r)" % (ev, t),
                                 path, "Copilot uses timeoutSec (1..30)")
                if not it.get("bash"):
                    linter.error(4, "HOOK_COPILOT_BASH", "Copilot hook %s missing bash command" % ev, path, "")
    elif path.endswith(".cursor/hooks.json"):
        if doc.get("version") != 1:
            linter.error(5, "HOOK_CURSOR_VER", "Cursor hook file missing version: 1", path, "set version: 1")
        for ev, items in (doc.get("hooks") or {}).items():
            for it in (items or []):
                t = it.get("timeout")
                if not isinstance(t, int) or t < 1 or t > 30:
                    linter.error(5, "HOOK_TIMEOUT", "Cursor hook %s bad timeout (%r)" % (ev, t), path, "seconds 1..30")
    elif path.endswith(".agents/hooks.json"):
        ug = doc.get("ue-agentkit")
        if not isinstance(ug, dict):
            linter.error(5, "HOOK_AGY_KEY", "Antigravity hooks missing 'ue-agentkit' top key", path, "")
            return
        for ev, items in ug.items():
            for it in (items or []):
                handlers = it.get("hooks") if isinstance(it, dict) and "hooks" in it else [it]
                for h in (handlers or []):
                    t = h.get("timeout")
                    if not isinstance(t, int) or t < 1 or t > 30:
                        linter.error(5, "HOOK_TIMEOUT", "Antigravity hook %s bad timeout (%r)" % (ev, t),
                                     path, "seconds 1..30")
    elif path.endswith((".claude/settings.json", ".codex/hooks.json", ".factory/hooks.json",
                        ".qwen/settings.json", "hooks/hooks.json")):
        hooks = doc.get("hooks") or {}
        for ev, groups in hooks.items():
            for grp in (groups or []):
                for h in (grp.get("hooks") or []):
                    t = h.get("timeout")
                    max_t = 3 if (path.endswith(".codex/hooks.json") and ev == "SessionEnd") else 30
                    if not isinstance(t, int) or t < 1 or t > max_t:
                        linter.error(5, "HOOK_TIMEOUT", "%s hook %s timeout %r exceeds 1..%ds"
                                     % (os.path.basename(path), ev, t, max_t), path, "keep within host timeout")
                    cmd = str(h.get("command") or "")
                    if path.endswith((".factory/hooks.json", ".qwen/settings.json")) and "exit 0" not in cmd:
                        linter.error(4, "HOOK_EXIT0", "%s hook %s lacks missing-launcher exit 0 guard"
                                     % (os.path.basename(path), ev), path, "missing launcher must exit 0, not 2")


def _check_host_agent_file(linter, path, txt, cname):
    """Validate host-specific agent file formats across all 14 agent directories."""
    where = "%s (%s)" % (path, cname)
    base = os.path.basename(path)
    if path.startswith(".codex/agents/"):
        parsed = _check_toml(linter, txt, where)
        if parsed is not None:
            for req_k in ("name", "description", "developer_instructions"):
                if not parsed.get(req_k):
                    linter.error(5, "CODEX_AGENT_KEY", "Codex agent TOML missing %r" % req_k, where,
                                 "required Codex custom agent key")
        return
    if not txt.startswith("---\n") or "\n---\n" not in txt[4:2000]:
        linter.error(5, "HOST_AGENT_FM", "Generated host agent file missing YAML frontmatter fences", where,
                     "must start with --- frontmatter ---")
        return
    head = txt.split("\n---\n", 1)[0]
    if path.startswith(".agents/agents/"):
        if "subagent: true" not in head or "mainAgent: false" not in head:
            linter.error(5, "AGY_AGENT_FLAGS", "Antigravity specialist missing subagent/mainAgent flags", where,
                         "keep specialists out of primary chat selector")
        if any(r in base for r in READONLY_ROLE_NAMES + ("uak-housekeeper",)) and "inheritMcp: false" not in head:
            linter.error(5, "AGY_INHERIT_MCP", "Antigravity read-only/housekeeper missing inheritMcp: false", where,
                         "read-only roles and housekeeper must not inherit workspace MCP servers")
    elif path.startswith((".opencode/agents/", ".kilo/agents/")) and "uak-director" not in base:
        if "permission: {" not in head or "task: deny" not in head:
            linter.error(5, "OPENCODE_PERM", "OpenCode/Kilo specialist missing nested permission: {task: deny}", where,
                         "preserve nested YAML flow permission map")
    elif path.startswith(".github/agents/"):
        if "uak-director" in base:
            if "disable-model-invocation: true" not in head:
                linter.error(5, "COPILOT_DIRECTOR", "Copilot director missing disable-model-invocation: true", where,
                             "director must never be invoked as a subagent")
        elif "include-custom-instructions: true" not in head or "agents: []" not in head:
            linter.error(4, "COPILOT_SPEC", "Copilot specialist missing include-custom-instructions or agents: []",
                         where, "required for Copilot CLI & VS Code subagent walls")
    elif path.startswith(".kiro/agents/"):
        # Ensure any @server/tool scalar is quoted (unquoted @ is a reserved YAML indicator)
        if re.search(r"[\[,]\s*@[A-Za-z0-9_-]+/", head):
            linter.error(5, "KIRO_AT_QUOTE", "Unquoted @server/tool YAML scalar in Kiro agent", where,
                         "quote leading @ scalars for strict YAML parsers")


def _materialize_outputs(outputs, formats):
    """Build in-memory {path: final_text} map from generate.build() outputs without writing to disk."""
    files = OrderedDict()
    for out in outputs:
        p = out.path
        cls = type(out).__name__
        if cls == "FileOut":
            files[p] = out.content
        elif cls == "BlockOut":
            cur = files.get(p, "")
            files[p] = formats.set_block(cur, out.style, out.block_id, out.content, out.position)
        elif cls == "JsonOut":
            cur = files.get(p, "{}\n")
            doc = formats.JsonDoc(cur)
            doc.set(out.json_key, out.value)
            files[p] = doc.dumps()
        elif cls == "JsonListOut":
            cur = files.get(p, "{}\n")
            doc = formats.JsonDoc(cur)
            lst = list(doc.get(out.json_key) or [])
            for item in out.items:
                if item not in lst:
                    lst.append(item)
            doc.set(out.json_key, lst)
            files[p] = doc.dumps()
    return files


def lint_rendered(linter, src_tree, detect, profile, generate, adapters, formats, frontmatter, roster_mod, util):
    parent = testpaths.work_dir("lint_")
    try:
        proj = os.path.join(parent, "MyGame")
        testpaths.copy_fixture(os.path.join(testpaths.FIXTURES, "proj_template"), proj)
        e57 = os.path.join(testpaths.FIXTURES, "UE_5.7")
        e58 = os.path.join(testpaths.FIXTURES, "UE_5.8")
        e59 = os.path.join(parent, "UE_5.9")
        shutil.copytree(e58, e59)
        with open(os.path.join(e59, "Engine", "Build", "Build.version"), "w", encoding="utf-8") as f:
            f.write('{"MajorVersion": 5, "MinorVersion": 9, "PatchVersion": 0, "Changelist": 0, '
                    '"CompatibleChangelist": 0, "IsLicenseeVersion": 0, "IsPromotedBuild": 1, '
                    '"BranchName": "++UE5+Release-5.9"}\n')
        pproj = os.path.join(parent, "agents_folder", "MyGameProjectFolder2")
        testpaths.copy_fixture(os.path.join(testpaths.FIXTURES, "proj_template"), pproj)
        plug = os.path.join(parent, "MyPlugin")
        os.makedirs(os.path.join(plug, "Source", "MyPlugin", "Private"), exist_ok=True)
        with open(os.path.join(plug, "MyPlugin.uplugin"), "w", encoding="utf-8") as f:
            f.write('{"FileVersion": 3, "Version": 1, "VersionName": "1.0", "FriendlyName": "MyPlugin", '
                    '"Modules": [{"Name": "MyPlugin", "Type": "Runtime", "LoadingPhase": "Default"}]}\n')

        all_features = ["gas", "ai", "ui", "tech_art", "world", "enhanced_input", "commonui", "mass", "pcg",
                        "niagara", "metasounds", "statetree", "animation", "game_features", "localization",
                        "sequencer", "xr", "mobile"]
        combos = [
            ("57-bridge-hybrid-multi-p4", proj, "game", e57, {
                "editor_link": "bridge", "editor_consent": True, "lang": "hybrid", "game_mode": "multi",
                "net_topology": "both", "net_backend": "eos", "features": all_features, "autonomy": "ask",
                "delegation": "strict", "hooks": True, "overlay": True, "graph_plugin": True}, "perforce"),
            ("58-native-bp-single-git", proj, "game", e58, {
                "editor_link": "native", "editor_consent": True, "lang": "bp", "game_mode": "single",
                "autonomy": "balanced", "delegation": "flexible", "hooks": True, "overlay": True}, "git"),
            ("59-native-hybrid-multi-git", proj, "game", e59, {
                "editor_link": "native", "editor_consent": True, "lang": "hybrid", "game_mode": "multi",
                "net_topology": "dedicated", "net_backend": "eos", "features": ["gas", "ai", "ui", "world"],
                "autonomy": "balanced", "delegation": "strict", "hooks": True, "graph_plugin": True}, "git"),
            ("57-bridge-parent", pproj, "game", e57, {
                "editor_link": "bridge", "editor_consent": True, "lang": "hybrid", "game_mode": "multi",
                "net_topology": "both", "net_backend": "eos", "features": all_features, "autonomy": "ask",
                "delegation": "strict", "hooks": True, "workspace": ".."}, "perforce"),
            ("58-plugin-cpp", plug, "plugin", e58, {
                "editor_link": "none", "lang": "cpp", "game_mode": "single", "autonomy": "balanced",
                "delegation": "strict", "hooks": True}, "git"),
        ]
        registry = adapters.load_registry()
        all_agents = list(registry)

        for cname, pdir, pkind, eng, extra, vcs in combos:
            desc_file = os.path.join(pdir, "MyPlugin.uplugin" if pkind == "plugin" else "MyGame.uproject")
            project = detect.Project(desc_file, pkind)
            det = detect.detect(project, eng)
            det.vcs = vcs
            det.vcs_root = os.path.dirname(pdir) if extra.get("workspace") == ".." else pdir
            if extra.get("workspace") == "..":
                det.workspace = os.path.dirname(pdir)
            answers = profile.default_answers(det)
            answers.update(extra)
            answers["agents"] = all_agents
            enabled = OrderedDict((a, registry[a]) for a in all_agents)
            meta = [OrderedDict([("id", a.id), ("name", a.name)]) for a in enabled.values()]
            facts = profile.build_facts(det, answers, meta)
            try:
                res = generate.build(det, answers, facts, enabled, None, strict=True)
            except Exception as exc:  # noqa: BLE001
                linter.error(5, "RENDER_FAIL", "generate.build failed for %s" % cname, cname,
                             "%s: %s" % (type(exc).__name__, exc))
                continue
            for w in res.roster.warnings:
                linter.warn(3, "ROSTER_WARN", "Roster warning in %s" % cname, cname, w)

            # Rendered cross-file shingle tracker per combo (so mutually exclusive rules never collide!)
            combo_shingles = {}

            def record_rendered_shingles(rel, body):
                clean = []
                for _i, line in _strip_code_fences(body):
                    s = " ".join(line.strip(" \t-*#>").lower().split())
                    if len(s) < 28 or s.startswith(("|", "<!--")) or s in BOILERPLATE_NORM:
                        continue
                    clean.append(s)
                for i in range(len(clean) - 3):
                    combo_shingles.setdefault(tuple(clean[i:i + 4]), set()).add(rel)

            # Rendered rules
            for rule in res.roster.rules.values():
                rrel = "content/rules/%s.md" % rule.id
                ess = roster_mod.rule_essentials(rule)
                eb, el = len(ess.encode("utf-8")), len(ess.splitlines())
                always = roster_mod.is_always(rule)
                wb = LIMITS["rule_ess_always_warn_b"] if always else LIMITS["rule_ess_other_warn_b"]
                hb = LIMITS["rule_ess_always_hard_b"] if always else LIMITS["rule_ess_other_hard_b"]
                wl = LIMITS["rule_ess_always_warn_l"] if always else LIMITS["rule_ess_other_warn_l"]
                hl = LIMITS["rule_ess_always_hard_l"] if always else LIMITS["rule_ess_other_hard_l"]
                if eb > hb or el > hl:
                    linter.error(4, "RULE_ESS_HARD", "Rendered Essentials exceeds hard cap (%dB/%dL; always=%s; %s)"
                                 % (eb, el, always, cname), rrel, "trim Essentials <= %dB / %dL" % (hb, hl),
                                 dedupe_key=("error", "RULE_ESS_HARD", rrel))
                elif eb > wb or el > wl:
                    linter.warn(3 if always else 2, "RULE_ESS_WARN",
                                "Rendered Essentials large (%dB/%dL; always=%s; %s)" % (eb, el, always, cname),
                                rrel, "target <= %dB / %dL to protect ROOT_BUDGET" % (wb, wl),
                                dedupe_key=("warn", "RULE_ESS_WARN", rrel))
                full_text = roster_mod.rule_full(rule)
                fb = len(full_text.encode("utf-8"))
                if fb > LIMITS["rule_full_hard_b"]:
                    linter.error(5, "RULE_FULL_HARD", "Rendered rule exceeds Antigravity 24 KB cut (%dB in %s)"
                                 % (fb, cname), rrel, "split or tighten <= %dB" % LIMITS["rule_full_hard_b"],
                                 dedupe_key=("error", "RULE_FULL_HARD", rrel))
                elif fb > LIMITS["rule_full_warn_b"]:
                    linter.warn(3, "RULE_FULL_WARN",
                                "Rendered rule exceeds Devin/Windsurf 12k char cap (%dB in %s)" % (fb, cname),
                                rrel, "target <= %dB" % LIMITS["rule_full_warn_b"],
                                dedupe_key=("warn", "RULE_FULL_WARN", rrel))
                _check_rendered_prose(linter, full_text, rrel, cname)
                record_rendered_shingles(rrel, full_text)

            # Rendered roles (measure base role body before auto-appended Rules/Footer)
            for role in res.roster.roles.values():
                rrel = "content/roles/%s.md" % role.id
                base_body = role.body.split("\n## Rules for this role\n", 1)[0]
                rb, rl = len(base_body.encode("utf-8")), len(base_body.splitlines())
                heavy = role.id in HEAVY_ROLES
                wb = LIMITS["role_heavy_warn_b"] if heavy else LIMITS["role_spec_warn_b"]
                hb = LIMITS["role_heavy_hard_b"] if heavy else LIMITS["role_spec_hard_b"]
                wl = LIMITS["role_heavy_warn_l"] if heavy else LIMITS["role_spec_warn_l"]
                hl = LIMITS["role_heavy_hard_l"] if heavy else LIMITS["role_spec_hard_l"]
                if rb > hb or rl > hl:
                    linter.error(4, "ROLE_HARD", "Rendered role exceeds hard cap (%dB/%dL in %s)" % (rb, rl, cname),
                                 rrel, "keep <= %dB / %dL" % (hb, hl),
                                 dedupe_key=("error", "ROLE_HARD", rrel))
                elif rb > wb or rl > wl:
                    linter.warn(3, "ROLE_WARN", "Rendered role exceeds target (%dB/%dL in %s)" % (rb, rl, cname),
                                rrel, "target <= %dB / %dL" % (wb, wl),
                                dedupe_key=("warn", "ROLE_WARN", rrel))
                _check_rendered_prose(linter, base_body, rrel, cname)
                # Exclude standard Hand back section from cross-file dupe shingles (specialists share the same hand-back format)
                shingle_body = re.split(r"\n##\s+Hand\s+back\b", base_body, maxsplit=1, flags=re.I)[0]
                record_rendered_shingles(rrel, shingle_body)
                for ref_name, ref_text in role.rendered_files.items():
                    rrrel = "content/roles/%s/%s" % (role.id, ref_name)
                    rrb, rrl = len(ref_text.encode("utf-8")), len(ref_text.splitlines())
                    if rrl > LIMITS["ref_hard_lines"] or rrb > LIMITS["ref_hard_bytes"]:
                        linter.error(4, "REF_TOO_BIG",
                                     "Rendered role reference too large (%dL/%dB in %s)" % (rrl, rrb, cname),
                                     rrrel, "keep <= %d lines / %d B"
                                     % (LIMITS["ref_hard_lines"], LIMITS["ref_hard_bytes"]),
                                     dedupe_key=("error", "REF_TOO_BIG", rrrel))
                    elif rrl > LIMITS["ref_warn_lines"] or rrb > LIMITS["ref_warn_bytes"]:
                        linter.warn(2, "REF_LARGE",
                                    "Rendered role reference large (%dL/%dB in %s)" % (rrl, rrb, cname),
                                    rrrel, "target <= %d lines / %d B"
                                    % (LIMITS["ref_warn_lines"], LIMITS["ref_warn_bytes"]),
                                    dedupe_key=("warn", "REF_LARGE", rrrel))
                    _check_rendered_prose(linter, ref_text, rrrel, cname)

            # Rendered skills
            for skill in res.roster.skills.values():
                srel = "content/skills/%s/SKILL.md" % skill.id
                sb, sl = len(skill.body.encode("utf-8")), len(skill.body.splitlines())
                if sl > LIMITS["skill_hard_lines"] or sb > LIMITS["skill_hard_bytes"]:
                    linter.error(4, "SKILL_HARD", "Rendered SKILL.md exceeds hard cap (%dL/%dB in %s)" % (sl, sb, cname),
                                 srel, "offload detail to references/ (<= %dL / %dB)"
                                 % (LIMITS["skill_hard_lines"], LIMITS["skill_hard_bytes"]),
                                 dedupe_key=("error", "SKILL_HARD", srel))
                elif sl < LIMITS["skill_min_lines"]:
                    linter.warn(2, "SKILL_STUB", "Rendered SKILL.md very short (%dL < %d in %s)"
                                % (sl, LIMITS["skill_min_lines"], cname), srel,
                                "verify skill has complete actionable steps and verification",
                                dedupe_key=("warn", "SKILL_STUB", srel))
                elif sl > LIMITS["skill_warn_lines"] or sb > LIMITS["skill_warn_bytes"]:
                    linter.warn(3, "SKILL_WARN", "Rendered SKILL.md large (%dL/%dB in %s)" % (sl, sb, cname),
                                srel, "target <= %dL / %dB; move long boilerplate/tables to references/"
                                % (LIMITS["skill_warn_lines"], LIMITS["skill_warn_bytes"]),
                                dedupe_key=("warn", "SKILL_WARN", srel))
                if pkind == "plugin" and re.search(r"\buak\s+check\b", skill.body):
                    linter.error(4, "PLUGIN_UAK_CHECK", "Plugin-rendered skill mentions game-only `uak check`",
                                 srel, "guard `uak check` with {% if !plugin_project %}",
                                 dedupe_key=("error", "PLUGIN_UAK_CHECK", srel))
                _check_rendered_prose(linter, skill.body, srel, cname)
                record_rendered_shingles(srel, skill.body)

            # Cross-file rendered duplicates within the same active project combo
            for block, files in combo_shingles.items():
                if len(files) >= 2:
                    pair = tuple(sorted(files))
                    linter.warn(3, "CROSS_FILE_DUPE",
                                "Repeated 4+ line rendered prose block across %d active files" % len(pair),
                                " <-> ".join(pair[:3]), "sample: %r" % (block[0][:80]),
                                dedupe_key=("warn", "CROSS_FILE_DUPE", pair))

            # Materialize every generated file for all 21 agents
            mat = _materialize_outputs(res.outputs, formats)

            # Codex root -> folder -> module chain <= 32 KiB
            root_b = len((mat.get("AGENTS.md") or "").encode("utf-8"))
            src_b = len((mat.get("Source/AGENTS.md") or "").encode("utf-8"))
            mod_name = "MyPlugin" if pkind == "plugin" else "MyGame"
            mod_b = len((mat.get("Source/%s/AGENTS.md" % mod_name) or "").encode("utf-8"))
            cfg_b = len((mat.get("Config/AGENTS.md") or "").encode("utf-8"))
            if root_b + src_b + mod_b > LIMITS["codex_chain"]:
                linter.error(5, "CODEX_CHAIN", "Root+Source+Module AGENTS.md exceeds Codex 32 KiB cap (%dB)"
                             % (root_b + src_b + mod_b), cname, "keep combined chain <= 32768 B")
            if root_b + cfg_b > LIMITS["codex_chain"]:
                linter.error(5, "CODEX_CHAIN", "Root+Config AGENTS.md exceeds Codex 32 KiB cap (%dB)"
                             % (root_b + cfg_b), cname, "keep combined chain <= 32768 B")

            # Antigravity aggregate always-on <= 80 KB
            agy_agg = root_b
            for p, txt in mat.items():
                if p.startswith(".agents/rules/") and "trigger: always_on" in txt[:400]:
                    agy_agg += len(txt.encode("utf-8"))
            if agy_agg > LIMITS["agy_always_agg"]:
                linter.error(4, "AGY_AGG", "Antigravity always-on rules total %dB (> 80 KB)" % agy_agg, cname,
                             "Antigravity demotes rules past ~20k tokens")

            for p, txt in mat.items():
                if p.endswith((".py", ".cmd", ".txt", ".sh")) or "/overlay_art_" in p:
                    continue
                b = len(txt.encode("utf-8"))
                l = len(txt.splitlines())
                base_p = p.split("MyGameProjectFolder2/", 1)[-1]

                if base_p not in TEMPLATE_DOC_FILES and not p.endswith(".json") and UNRENDERED_RE.search(txt):
                    m = UNRENDERED_RE.search(txt)
                    linter.error(5, "UNRENDERED_TAG", "Unrendered template tag %r" % m.group(0),
                                 "%s (%s)" % (p, cname), "fix template condition or variable name")

                if base_p in POINTER_PATHS:
                    if b > LIMITS["pointer_hard_bytes"]:
                        linter.error(4, "POINTER_HARD",
                                     "Pointer file exceeds %dB (%dB)" % (LIMITS["pointer_hard_bytes"], b),
                                     base_p, "pointers must link to AGENTS.md, not inline rules",
                                     dedupe_key=("error", "POINTER_HARD", base_p))
                    elif b > LIMITS["pointer_warn_bytes"] or l > LIMITS["pointer_warn_lines"]:
                        linter.warn(2, "POINTER_WARN", "Pointer file large (%dB/%dL)" % (b, l),
                                    base_p, "target <= 4 KB / 60 lines",
                                    dedupe_key=("warn", "POINTER_WARN", base_p))

                if base_p == "AgentKit/tools/digest.md":
                    if b > LIMITS["digest_hard_bytes"] or l > LIMITS["digest_hard_lines"]:
                        linter.error(4, "DIGEST_HARD", "Compaction digest exceeds hard cap (%dB/%dL)" % (b, l),
                                     "content/instructions/digest.md", "keep <= 6 KB / 60 lines",
                                     dedupe_key=("error", "DIGEST_HARD", base_p))
                    elif b > LIMITS["digest_warn_bytes"] or l > LIMITS["digest_warn_lines"]:
                        linter.warn(2, "DIGEST_WARN", "Compaction digest large (%dB/%dL)" % (b, l),
                                    "content/instructions/digest.md", "target <= 4.5 KB / 50 lines",
                                    dedupe_key=("warn", "DIGEST_WARN", base_p))

                if base_p in IGNORE_PATHS:
                    if b > LIMITS["ignore_warn_bytes"] or l > LIMITS["ignore_warn_lines"]:
                        linter.warn(2, "IGNORE_LARGE", "Ignore file block large (%dB/%dL)" % (b, l),
                                    base_p, "keep ignore patterns compact",
                                    dedupe_key=("warn", "IGNORE_LARGE", base_p))

                if p.startswith(".agents/rules/") and p.endswith(".md"):
                    if b > LIMITS["agy_rule_hard"]:
                        linter.error(5, "AGY_RULE_CUT", "Antigravity rule exceeds 24,000 B cut (%dB)" % b,
                                     "%s (%s)" % (p, cname), "Antigravity truncates rule files past 24,000 B")
                    if not txt.startswith("---\n") or "\ntrigger:" not in txt[:400]:
                        linter.error(5, "AGY_NO_TRIGGER", "Antigravity rule missing `trigger:` frontmatter",
                                     "%s (%s)" % (p, cname), "Antigravity silently drops rules without valid trigger")
                elif p.startswith(".github/instructions/") and p.endswith(".instructions.md"):
                    head = txt[:400]
                    if "applyTo:" not in head or re.search(r"^applyTo:\s*\[", head, re.M):
                        linter.error(4, "COPILOT_APPLYTO", "Copilot instruction must use comma-string `applyTo:`",
                                     "%s (%s)" % (p, cname), "not a YAML list")

                if p.startswith(HOST_AGENT_DIRS):
                    _check_host_agent_file(linter, p, txt, cname)

                if p.endswith("/SKILL.md") and p.startswith(HOST_SKILL_DIRS):
                    try:
                        smeta, _ = frontmatter.split(txt)
                        leaked = [k for k in roster_mod.SKILL_EXTENSION_KEYS if k in smeta]
                        if leaked:
                            linter.error(4, "SKILL_EXT_LEAK", "Kit extension key(s) leaked to host SKILL.md: %s"
                                         % ", ".join(leaked), "%s (%s)" % (p, cname),
                                         "strip kit-only keys on host output")
                    except Exception as exc:  # noqa: BLE001
                        linter.error(5, "HOST_SKILL_FM", "Invalid host SKILL.md frontmatter",
                                     "%s (%s)" % (p, cname), str(exc))

                if p.endswith(".toml") and not p.startswith(".codex/agents/"):
                    _check_toml(linter, txt, "%s (%s)" % (p, cname))

                if STRICT_JSON_RE.search(p):
                    try:
                        doc = json.loads(txt)
                    except ValueError as exc:
                        linter.error(5, "JSON_STRICT", "Invalid strict JSON (comments/trailing comma?)",
                                     "%s (%s)" % (p, cname), str(exc))
                    else:
                        _check_hook_json(linter, p, doc)
                elif JSONC_RE.search(p):
                    try:
                        doc = util.loads_jsonc(txt)
                    except ValueError as exc:
                        linter.error(5, "JSONC_INVALID", "Invalid JSONC syntax", "%s (%s)" % (p, cname), str(exc))
                    else:
                        _check_hook_json(linter, p, doc)
    finally:
        shutil.rmtree(parent, ignore_errors=True)


# --------------------------------------------------------------------------- CLI

def main(argv):
    audit_mode = "--audit" in argv
    strict_mode = "--strict" in argv
    json_mode = "--json" in argv
    pos = [a for a in argv[1:] if not a.startswith("-")]
    src_tree = testpaths.src_tree([argv[0]] + pos)
    sys.path.insert(0, os.path.join(src_tree, "src"))

    from agentkit import adapters, detect, formats, frontmatter, generate, profile, roster, util  # noqa: E402

    linter = Linter()
    lint_sources(linter, src_tree, frontmatter, roster)
    lint_rendered(linter, src_tree, detect, profile, generate, adapters, formats, frontmatter, roster, util)

    errors = [f for f in linter.findings if f.level == "error"]
    warns = [f for f in linter.findings if f.level == "warn"]

    if json_mode:
        print(json.dumps({
            "errors": len(errors),
            "warnings": len(warns),
            "findings": [f.as_dict() for f in sorted(linter.findings, key=lambda x: (-x.severity, x.level, x.where))],
        }, indent=2))
    elif audit_mode:
        if not linter.findings:
            print("all good, nothing to do")
        else:
            for sev in (5, 4, 3, 2, 1):
                group = [f for f in linter.findings if f.severity == sev]
                if not group:
                    continue
                print("\n=== Priority %d (%d) ===" % (sev, len(group)))
                for f in sorted(group, key=lambda x: (x.level != "error", x.code, x.where)):
                    tag = "ERROR" if f.level == "error" else "WARN"
                    print("[%d] [%s:%s] %s - %s - %s" % (f.severity, tag, f.code, f.title, f.where, f.detail))
        print("\nSummary: %d error(s), %d warning(s)" % (len(errors), len(warns)))
    else:
        for f in sorted(errors, key=lambda x: (-x.severity, x.where)):
            print("FAIL [%d] %s (%s): %s -- %s" % (f.severity, f.code, f.where, f.title, f.detail))
        for f in sorted(warns, key=lambda x: (-x.severity, x.where)):
            print("WARN [%d] %s (%s): %s -- %s" % (f.severity, f.code, f.where, f.title, f.detail))
        if not errors:
            print("ok   agent file standards (%d warnings across source + all 21 rendered agents)" % len(warns))
        print("FAILURES: %d" % (len(errors) + (len(warns) if strict_mode else 0)))

    return 1 if (errors or (strict_mode and warns)) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
