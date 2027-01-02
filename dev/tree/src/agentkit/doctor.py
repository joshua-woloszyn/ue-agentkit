"""Health checks: drift against the manifest, size budgets, config validity, editor reachability, agent quirks."""

import json
import os
import re
import subprocess
import sys

from agentkit import CHECKED_ENGINE, detect, formats, newer_engine_text, roster as roster_mod, util

SIZE_LIMITS = [
    (re.compile(r"(^|/)AGENTS\.md$"), 32 * 1024, "Codex reads at most 32 KiB of AGENTS.md per directory chain"),
    # antigravity.google/docs/rules: a rule file is cut at 24,000 bytes, and AGENTS.md counts as one
    (re.compile(r"^\.agents/rules/|(^|/)AGENTS\.md$"), 24 * 1000,
     "Antigravity reads only the first 24,000 bytes of a rule file (AGENTS.md included)"),
    (re.compile(r"^\.devin/rules/|^\.windsurf/rules/"), 12000, "Devin/Windsurf rules are limited to 12,000 characters"),
]


class Report(object):
    def __init__(self):
        self.items = []     # (level, message)

    def ok(self, msg):
        self.items.append(("ok", msg))

    def warn(self, msg):
        self.items.append(("warn", msg))

    def fail(self, msg):
        self.items.append(("fail", msg))

    @property
    def failed(self):
        return any(level == "fail" for level, _ in self.items)

    def print(self, console):
        marks = {"ok": "  ok  ", "warn": "  !!  ", "fail": " FAIL "}
        for level, msg in self.items:
            console.say("%s %s" % (marks[level], msg))


def check_outputs(workspace, entries, report):
    seen_json = set()
    for e in entries:
        full = os.path.join(workspace, *e["path"].split("/"))
        if e["kind"] == "file":
            text = util.read_text(full)
            if text is None:
                report.warn("missing generated file %s (re-run setup to restore)" % e["path"])
            elif e.get("sha") and util.sha(text) != e["sha"]:
                report.warn("you modified generated file %s (setup will keep it; changes go to .agentkit-new)" % e["path"])
        elif e["kind"] == "block":
            text = util.read_text(full)
            if text is None or formats.find_block(text, e.get("style", "md"), e["id"]) is None:
                report.warn("managed block '%s' missing from %s" % (e["id"], e["path"]))
        elif e["kind"] in ("json", "jsonlist"):
            if e["path"] in seen_json:
                continue
            seen_json.add(e["path"])
            text = util.read_text(full)
            if text is None:
                report.warn("missing %s" % e["path"])
                continue
            try:
                is_claude_set = e["path"].endswith((".claude/settings.json", ".claude/settings.local.json"))
                if is_claude_set:
                    obj = json.loads(text)
                    if not isinstance(obj, dict):
                        raise ValueError("top-level JSON value is not an object")
                else:
                    formats.JsonDoc(text)
            except ValueError as exc:
                report.fail("%s is not valid JSON: %s" % (e["path"], exc))
    seen_size = set()
    for e in entries:
        if e["path"] in seen_size:
            continue
        seen_size.add(e["path"])
        for rx, limit, why in SIZE_LIMITS:
            if rx.search(e["path"]):
                full = os.path.join(workspace, *e["path"].split("/"))
                size = os.path.getsize(full) if os.path.isfile(full) else 0
                if size > limit:
                    report.warn("%s is %d bytes: %s" % (e["path"], size, why))
    # 10.46 / 10.55 (M35): Antigravity aggregate always-on rules budget (root AGENTS.md + always_on rules only;
    # subfolder AGENTS.md files are directory-scoped, not always-on root rules)
    agy_always_bytes = 0
    seen_agy = set()
    for e in entries:
        p = e["path"]
        if p in seen_agy:
            continue
        if p == "AGENTS.md" or p.startswith(".agents/rules/"):
            seen_agy.add(p)
            full = os.path.join(workspace, *p.split("/"))
            if not os.path.isfile(full):
                continue
            if p.startswith(".agents/rules/"):
                head = (util.read_text(full, "") or "")[:400]
                if "trigger: always_on" not in head:
                    continue
            agy_always_bytes += os.path.getsize(full)
    if agy_always_bytes > 80000:
        report.warn("Always-on rules total %d bytes (~%d tokens): Antigravity demotes rules past its 20,000-token "
                    "aggregate rules budget to path pointers" % (agy_always_bytes, agy_always_bytes // 4))
    # Codex 32 KiB root-to-folder AGENTS.md chain check (deepest files get silently cut first)
    agents_mds = {}
    for e in entries:
        p = e["path"]
        if re.search(r"(^|/)AGENTS\.md$", p):
            full = os.path.join(workspace, *p.split("/"))
            if os.path.isfile(full):
                agents_mds[p] = os.path.getsize(full)
    for p, leaf_b in sorted(agents_mds.items()):
        if "/" not in p:
            continue
        parts = p.split("/")[:-1]
        chain = ["AGENTS.md"] if "AGENTS.md" in agents_mds else []
        for i in range(1, len(parts) + 1):
            cand = "/".join(parts[:i]) + "/AGENTS.md"
            if cand in agents_mds:
                chain.append(cand)
        total = sum(agents_mds[c] for c in chain)
        if total > 32 * 1024:
            report.warn("AGENTS.md chain (%s) totals %d bytes: Codex truncates past 32 KiB"
                        % (" -> ".join(chain), total))
    # Conflicting legacy root rule files (Zed reads only the first instruction file it finds)
    for legacy in (".rules", ".cursorrules", ".windsurfrules", ".clinerules", ".goosehints"):
        lpath = os.path.join(workspace, legacy)
        if os.path.isfile(lpath):
            ltxt = util.read_text(lpath, "") or ""
            if "AGENTS.md" not in ltxt:
                report.warn("Legacy root file %s sits beside AGENTS.md without pointing to it "
                            "(Zed and some tools read only the first rule file they find)" % legacy)
    tomls = set(e["path"] for e in entries if e["path"].endswith(".toml"))
    for path in sorted(tomls):
        text = util.read_text(os.path.join(workspace, *path.split("/")))
        if text is None:
            continue
        try:
            import tomllib  # Python 3.11+
            tomllib.loads(text)
        except ImportError:
            pass
        except Exception as exc:  # tomllib.TOMLDecodeError
            report.fail("%s is not valid TOML: %s" % (path, exc))


def check_skills(roster, report):
    for skill in roster.skills.values():
        for problem in roster_mod.validate_skill(skill):
            report.fail(problem)


def check_editor(facts, report, timeout=2.0):
    if not facts.get("editor_link"):
        report.ok("live editor link: not configured")
        return
    url = facts["editor"]["url"]
    try:
        from urllib import error, request
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "agentkit-doctor", "version": "1"}}}).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        tok = (os.environ.get("UAK_BRIDGE_TOKEN") or "").strip()
        if tok:
            headers["Authorization"] = "Bearer " + tok
        req = request.Request(url, data=body, headers=headers)
        with request.urlopen(req, timeout=timeout) as resp:
            resp.read(200)
        report.ok("editor MCP server answers at %s" % url)
    except error.HTTPError as exc:
        if exc.code in (401, 403):
            report.warn("editor MCP server at %s refused the token (HTTP %d: check UAK_BRIDGE_TOKEN)" % (url, exc.code))
        else:
            report.warn("editor MCP server at %s answered HTTP %d" % (url, exc.code))
    except Exception:
        report.warn("editor MCP server not reachable at %s (fine if the editor is closed; start it with `uak editor`)" % url)


def check_readonly_editor_mcp(facts, enabled, report):
    """Report opt-in --readonly-editor-mcp status (silent when off)."""
    if not facts.get("readonly_editor_mcp"):
        return
    if not facts.get("editor_link"):
        report.warn("read-only editor MCP (--readonly-editor-mcp) is on, but this project has no editor link")
        return
    from agentkit import adapters
    link = (facts.get("editor") or {}).get("link") or "none"
    takers = [a.name for a in enabled.values()
              if isinstance((a.get("agents") or {}).get("readonly_editor"), dict)
              and (a.get("agents") or {})["readonly_editor"].get("field")]
    what = ("Epic's read-only discovery tools only (call_tool stays denied)" if link == "native"
            else "AgentKitBridge's read-only tools")
    if takers:
        report.ok("read-only editor MCP (--readonly-editor-mcp): %s granted to %s" % (what, ", ".join(takers)))
    else:
        report.warn("read-only editor MCP (--readonly-editor-mcp) is on, but none of the enabled agents support "
                    "per-tool read-only editor MCP allowlists (Claude Code, Copilot, Gemini CLI, Devin, Kiro do)")


def _toml_unquote_path(raw):
    if len(raw) >= 2 and raw[0] == "'" and raw[-1] == "'":
        return raw[1:-1]
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        inner = raw[1:-1]
        return inner.replace("\\\\", "\\").replace('\\"', '"')
    return raw


def _codex_norm_path(path):
    import posixpath
    p = str(path or "").strip().replace("\\", "/")
    if not p:
        return ""
    if re.match(r"^//\?/unc/", p, re.I):
        p = "//" + p[8:]
    elif p.startswith("//?/"):
        p = p[4:]
    is_unc = p.startswith("//")
    if is_unc:
        p = "//" + posixpath.normpath(p[2:]).lstrip("/")
    else:
        p = posixpath.normpath(p)
    if util.IS_WINDOWS or sys.platform == "darwin" or re.match(r"^[A-Za-z]:(?:/|$)", p):
        p = p.lower()
    if p != "/":
        p = p.rstrip("/")
    return p


def _codex_strip_toml_comment(line):
    quote = ""
    esc = False
    for i, ch in enumerate(line):
        if quote:
            if quote == '"' and esc:
                esc = False
            elif quote == '"' and ch == "\\":
                esc = True
            elif ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#":
            return line[:i].strip()
    return line.strip()


def _codex_projects_from_toml(text):
    try:
        import tomllib
        doc = tomllib.loads(text)
        projs = doc.get("projects")
        if isinstance(projs, dict):
            return [(k, v.get("trust_level", "")) for k, v in projs.items()
                    if isinstance(k, str) and isinstance(v, dict)]
        return []
    except (ImportError, ValueError):
        pass
    out = []
    key_rx = r'("(?:[^"\\]|\\.)*"|\'[^\']*\')'
    section = None
    in_projects_table = False
    multi = ""
    for raw in text.splitlines():
        if multi:
            if multi in raw:
                idx = raw.find(multi) + 3
                rest = raw[idx:]
                multi = ""
                if not rest.strip():
                    continue
                raw = rest
            else:
                continue
        line = _codex_strip_toml_comment(raw)
        if not line:
            continue
        for delim in ('"""', "'''"):
            if line.count(delim) % 2 == 1:
                multi = delim
                break
        if multi:
            continue
        m = re.match(r"^\[\s*projects\s*\.\s*%s\s*\]$" % key_rx, line)
        if m:
            section, in_projects_table = _toml_unquote_path(m.group(1)), False
            continue
        if re.match(r"^\[\s*projects\s*\]$", line):
            section, in_projects_table = None, True
            continue
        if line.startswith("["):
            section, in_projects_table = None, False
            continue
        if section is not None:
            m = re.match(r"^trust_level\s*=\s*(?:\"([^\"]*)\"|'([^']*)')$", line)
            if m:
                out.append((section, m.group(1) if m.group(1) is not None else m.group(2)))
        elif in_projects_table:
            m = re.match(r"^%s\s*=\s*\{(.*)\}$" % key_rx, line)
            if m:
                body = re.sub(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'', lambda mm: mm.group(0), m.group(2))
                for part in re.split(r",(?=(?:[^\"']*[\"'][^\"']*[\"'])*[^\"']*$)", body):
                    pm = re.match(r"^\s*trust_level\s*=\s*(?:\"([^\"]*)\"|'([^']*)')\s*$", part)
                    if pm:
                        val = pm.group(1) if pm.group(1) is not None else pm.group(2)
                        out.append((_toml_unquote_path(m.group(1)), val))
    return out


def check_codex_trust(workspace, report):
    codex_home = (os.environ.get("CODEX_HOME") or "").strip() or os.path.join(util.home(), ".codex")
    cfg = os.path.join(codex_home, "config.toml")
    text = util.read_text(cfg, "") or ""
    norm = _codex_norm_path(workspace)
    best_len = -1
    trusted = False
    for raw_path, raw_level in _codex_projects_from_toml(text):
        tn = _codex_norm_path(raw_path)
        if not tn:
            continue
        if norm == tn or (tn == "/" and norm.startswith("/")) or norm.startswith(tn + "/"):
            is_tr = str(raw_level or "").strip().lower() == "trusted"
            if len(tn) > best_len:
                best_len = len(tn)
                trusted = is_tr
            elif len(tn) == best_len and not is_tr:
                trusted = False
    if trusted:
        report.ok("Codex trusts this project (project .codex/ config will load)")
    else:
        report.warn("Codex does not trust %s yet, so .codex/config.toml, .codex/agents and .codex/hooks.json are "
                    "ignored. Run `codex` in that folder and accept the trust prompt." % workspace)


def _find_agent_exe(adapter):
    cmds = (adapter.get("detect") or {}).get("commands", [])
    for c in cmds:
        hit = util.which(c)
        if hit:
            return hit
    if adapter.id == "antigravity":
        home = util.home()
        cands = [os.path.join(home, ".local", "bin", "agy.exe" if util.IS_WINDOWS else "agy"),
                 os.path.join(home, ".gemini", "bin", "agy.exe" if util.IS_WINDOWS else "agy")]
        if util.IS_WINDOWS:
            local_app = os.environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
            cands.insert(0, os.path.join(local_app, "agy", "bin", "agy.exe"))
        for cand in cands:
            if os.path.isfile(cand):
                return cand
    return None


def check_versions(enabled, report):
    kw = {"creationflags": 0x08000000} if util.IS_WINDOWS else {}
    for a in enabled.values():
        exe = _find_agent_exe(a)
        if not exe:
            continue
        try:
            out = subprocess.run([exe, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 timeout=8, **kw).stdout.decode("utf-8", "replace").strip().splitlines()
            ver = out[0] if out else "?"
        except (OSError, subprocess.SubprocessError):
            ver = "?"
        report.ok("%s installed (%s); adapter verified against %s" % (a.name, ver[:60], a.get("verified_against", "?")))


def engine_build(engine):
    """What the engine line calls the build: "source build", "launcher build", or, for an installed build made with
    server targets (engine.kind "source", but not a source build), the targets it has."""
    if engine.is_installed_build and engine.kind == "source":
        return "installed build with Server%s targets" % (" and Client" if engine.can_build("Client") else "")
    return "%s build" % engine.kind


def check_vcs(det, vcs, report):
    """Version-control state agents depend on: a valid Perforce login (agents cannot log in themselves)."""
    if det.vcs != "perforce" or vcs is None:
        return
    if vcs.offline:
        report.warn("Perforce not checked: %s" % vcs.offline_reason)
        return
    state, text = vcs.login_state(cwd=det.project.dir)
    if state == "ok":
        report.ok("Perforce login valid (%s)" % (text or "p4 login -s"))
    elif state == "expired":
        report.warn("Perforce login invalid or expired (%s): agents cannot check files out until you run `p4 login`"
                    % text)
    else:
        report.warn("Perforce login not checked: %s" % text)


def run_without_texts(det, workspace, entries, console, problem, vcs=None, more_notes=()):
    """7.1: the check when setup cannot build the texts (a mistake in a file of AgentKit/custom/, no Director
    role): that is the first finding, and the checks that need no texts follow (the engine, the files against the
    manifest, version control)."""
    report = Report()
    report.fail("%s Until then setup changes nothing, and the checks that read the texts (skills, hooks, editor "
                "link) were left out." % problem)
    e = det.engine
    if e is None:
        report.fail("Unreal Engine for this project was not found (EngineAssociation %r)" % det.project.association)
    else:
        report.ok("engine %s at %s (%s)" % (e.version, e.root, engine_build(e)))
    if not entries:
        report.warn("no manifest yet: run setup first")
    check_outputs(workspace, entries, report)
    check_vcs(det, vcs, report)
    for text in more_notes:
        report.warn(text)
    report.print(console)
    return report


def run(det, facts, enabled, roster, workspace, entries, console, vcs=None, link_notes=(), fine_notes=(),
        more_notes=()):
    """link_notes: what a setup run would say about the agents' MCP config (editorlink.port_notes and
    kept_connections: another port, Epic's proxy entry), shown here as warnings; the ones in fine_notes only say
    what was found (Epic's proxy on the right port) and are shown as ok. more_notes: further things a setup run
    would say that need the owner (hooks not installed or switched off, an agent that is not on this computer),
    shown as warnings."""
    report = Report()
    e = det.engine
    if e is None:
        report.fail("Unreal Engine for this project was not found (EngineAssociation %r)" % det.project.association)
    else:
        report.ok("engine %s at %s (%s)" % (e.version, e.root, engine_build(e)))
        if (e.major, e.minor) > CHECKED_ENGINE:
            report.warn(newer_engine_text(e.major, e.minor, facts["editor"]["link"]))
        if facts["editor"]["link"] == "bridge" and e.has_native_mcp:
            report.warn("this engine ships native Unreal MCP: re-run setup and switch the editor link to 'native'")
    if not entries:
        report.warn("no manifest yet: run setup first")
    check_outputs(workspace, entries, report)
    for text in detect.nested_workspace_warnings(det, workspace):
        report.warn(text)
    check_skills(roster, report)
    check_vcs(det, vcs, report)
    check_editor(facts, report)
    check_readonly_editor_mcp(facts, enabled, report)
    for text in link_notes:
        if text in fine_notes:
            report.ok(text)
        else:
            report.warn(text)
    for text in more_notes:
        report.warn(text)
    if "codex" in enabled:
        check_codex_trust(workspace, report)
    check_versions(enabled, report)
    report.print(console)
    return report
