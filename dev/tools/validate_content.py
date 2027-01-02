"""Render every role, rule and skill of SRC_TREE in strict mode (unknown template variables and bad conditions
raise) for four project types, plus the first one again with the agents opened one folder above the project.
Usage: python3 -I tools/validate_content.py SRC_TREE
Also renders the instruction templates (AGENTS.root.md etc.) through generate.build for each combo and checks the
root AGENTS.md budget."""
import os
import shutil
import sys
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(HERE)            # testpaths.py sits next to this script (appended: the standard library wins)
import testpaths  # noqa: E402
src_tree = testpaths.src_tree(sys.argv)
sys.path.insert(0, os.path.join(src_tree, "src"))
from agentkit import detect, profile, roster, generate, adapters  # noqa: E402,F401

PARENT = testpaths.work_dir("validate_")          # in the tests' scratch folder
PROJ = os.path.join(PARENT, "MyGame")
testpaths.copy_fixture(os.path.join(testpaths.FIXTURES, "proj_template"), PROJ)
E57 = os.path.join(testpaths.FIXTURES, "UE_5.7")
E58 = os.path.join(testpaths.FIXTURES, "UE_5.8")
E59 = os.path.join(PARENT, "UE_5.9")
shutil.copytree(E58, E59)
with open(os.path.join(E59, "Engine", "Build", "Build.version"), "w", encoding="utf-8") as _f:
    _f.write('{"MajorVersion": 5, "MinorVersion": 9, "PatchVersion": 0, "Changelist": 0, '
             '"CompatibleChangelist": 0, "IsLicenseeVersion": 0, "IsPromotedBuild": 1, "BranchName": "++UE5+Release-5.9"}\n')

COMBOS = [
    ("57-bridge-hybrid-multi-perforce", E57, {"editor_link": "bridge", "editor_consent": True, "lang": "hybrid",
                                            "game_mode": "multi", "net_topology": "both", "net_backend": "eos",
                                            "features": ["gas", "ai", "ui", "tech_art", "world", "enhanced_input",
                                                         "commonui", "mass", "pcg", "niagara", "metasounds",
                                                         "statetree", "animation", "game_features", "localization",
                                                         "sequencer", "xr", "mobile"],
                                            "autonomy": "ask", "delegation": "strict", "hooks": True}, "perforce"),
    ("58-native-bp-single-git", E58, {"editor_link": "native", "editor_consent": True, "lang": "bp",
                                     "game_mode": "single", "autonomy": "balanced", "delegation": "flexible",
                                     "hooks": True}, "git"),
    ("59-native-hybrid-multi-git", E59, {"editor_link": "native", "editor_consent": True, "lang": "hybrid",
                                         "game_mode": "multi", "net_topology": "dedicated", "net_backend": "eos",
                                         "features": ["gas", "ai", "ui", "world"], "autonomy": "balanced",
                                         "delegation": "strict", "hooks": True, "graph_plugin": True}, "git"),
    ("57-none-cpp-coop-plastic", E57, {"editor_link": "none", "lang": "cpp", "game_mode": "local_coop",
                                      "autonomy": "autonomous", "delegation": "strict", "hooks": False}, "plastic"),
    ("57-bridge-bp-sponline-none", E57, {"editor_link": "bridge", "editor_consent": True, "lang": "bp",
                                        "game_mode": "single_online", "net_backend": "steam", "autonomy": "balanced",
                                        "delegation": "flexible", "hooks": True, "bridge_activation": "uplugin"},
     "none"),
]
# combo 1 again with the agents opened one folder above the project (every path carries a project prefix), which
# is the hardest case for the root AGENTS.md budget: generate.build(strict=True) raises BudgetError when it cannot fit
COMBOS.append(("57-bridge-hybrid-multi-perforce-parent", E57, dict(COMBOS[0][2], workspace=".."), "perforce"))
PARENT_PROJ = os.path.join(PARENT, "agents_folder")
testpaths.copy_fixture(os.path.join(testpaths.FIXTURES, "proj_template"),
                       os.path.join(PARENT_PROJ, "MyGameProjectFolder2"))

registry = adapters.load_registry()
problems = 0
for name, engine, extra, vcs in COMBOS:
    proj = os.path.join(PARENT_PROJ, "MyGameProjectFolder2") if extra.get("workspace") == ".." else PROJ
    project = detect.Project(os.path.join(proj, "MyGame.uproject"), "game")
    det = detect.detect(project, engine)
    det.vcs = vcs
    det.vcs_root = (PARENT_PROJ if proj != PROJ else PROJ) if vcs != "none" else ""
    if proj != PROJ:
        det.workspace = PARENT_PROJ
    answers = profile.default_answers(det)
    answers.update(extra)
    answers["agents"] = list(registry)
    enabled = OrderedDict((a, registry[a]) for a in answers["agents"])
    meta = [OrderedDict([("id", a.id), ("name", a.name)]) for a in enabled.values()]
    facts = profile.build_facts(det, answers, meta)
    try:
        result = generate.build(det, answers, facts, enabled, None, strict=True)
        n_roles = len(result.roster.roles)
        print("ok   %-34s roles=%d rules=%d skills=%d outputs=%d warnings=%d" % (
            name, n_roles, len(result.roster.rules), len(result.roster.skills), len(result.outputs),
            len(result.roster.warnings)))
        for w in result.roster.warnings:
            print("     warning: " + w)
    except Exception as exc:  # noqa: BLE001
        problems += 1
        import traceback
        print("FAIL %s: %s: %s" % (name, type(exc).__name__, exc))
        traceback.print_exc()

# Two-pass scope-aware AST check across kit Python source files (catches undefined globals like typos in constants).
import ast  # noqa: E402
import build_uak  # noqa: E402
_py_targets = [
    os.path.join(src_tree, "content", "runtime", "overlay.py"),
    os.path.join(src_tree, "content", "runtime", "uak_start.py"),
]
for _sub in (os.path.join(src_tree, "src", "agentkit"),
             os.path.join(src_tree, "content", "bridge_plugin", "Content", "Python", "agentkit_bridge")):
    if os.path.isdir(_sub):
        for _fn in sorted(os.listdir(_sub)):
            if _fn.endswith(".py"):
                _py_targets.append(os.path.join(_sub, _fn))
_ast_errs = 0
for _py in _py_targets:
    if not os.path.isfile(_py):
        continue
    _rel = os.path.relpath(_py, src_tree).replace(os.sep, "/")
    try:
        with open(_py, "r", encoding="utf-8") as _fh:
            _tree = ast.parse(_fh.read(), filename=_rel)
        _undef = build_uak.undefined_names(_tree, extra_globals=("__uak_entry__", "__uak_start__"))
    except SyntaxError as _exc:
        _undef = [(_exc.lineno or 0, "SyntaxError: %s" % _exc.msg)]
    if _undef:
        problems += 1
        _ast_errs += 1
        print("FAIL ast-check %s: %s" % (_rel, ", ".join("%s (line %d)" % (n, ln) for ln, n in _undef[:10])))
if not _ast_errs:
    print("ok   ast-check (%d kit Python files, 0 undefined names)" % len(_py_targets))

if problems:
    print("work folder kept: %s" % PARENT)
else:
    shutil.rmtree(PARENT, ignore_errors=True)
print("FAILURES: %d" % problems)
sys.exit(1 if problems else 0)
