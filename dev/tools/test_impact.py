"""Checks of `uak impact` (UE AgentKit 5.4): package reader, search, family confirmation, redirectors, code and config
labels, time budget, --under, the impact cache and the output shape.

Usage: python3 -I -B tools/test_impact.py <src_tree>   (tools/run_tests.sh runs every test)
Prints 'ok   <check>' or 'FAIL <check>' per check and 'FAILURES: N' last; exits 1 when anything failed.
Real editor packages come from the folder UAK_REAL_PACKAGES names (data only: nothing there is executed);
the checks that need them print a SKIP line otherwise. Synthetic packages come from make_impact_fixtures.py.
"""
import contextlib
import glob
import gzip
import importlib.util
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(HERE)            # testpaths.py sits next to this script (appended: the standard library wins)
import testpaths  # noqa: E402
FIXTURES = testpaths.FIXTURES
SRC = testpaths.src_tree(sys.argv)
UAK = os.path.join(SRC, "content", "runtime", "uak.py")
DL = testpaths.REAL_PACKAGES
TEMPLATE = os.path.join(FIXTURES, "proj_template")
FAILS = []


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


uak = load("uak_under_test", UAK)
mk = load("make_impact_fixtures", os.path.join(HERE, "make_impact_fixtures.py"))
WORK = testpaths.work_dir("impact_test_")


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond or not detail else "\n     " + str(detail)[:1500]))
    if not cond:
        FAILS.append(name)


def note(text):
    print("note " + text)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)


def project(name, overlay=True):
    """A copy of the template project, with the impact_proj overlay (generated fresh into the work folder)."""
    root = os.path.join(WORK, name)
    testpaths.copy_fixture(TEMPLATE, root)
    if overlay:
        over = os.path.join(WORK, "_overlay")
        if not os.path.isdir(over):
            mk.build(over)
        for dirpath, _, files in os.walk(over):
            for f in files:
                if f == "README.md" and dirpath == over:
                    continue
                src = os.path.join(dirpath, f)
                dst = os.path.join(root, os.path.relpath(src, over))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
    return root


def run(proj, *args):
    """uak impact in a child process: (exit code, stdout, stderr)."""
    env = dict(os.environ, UAK_PROJECT_DIR=proj)
    p = subprocess.run([sys.executable, "-I", "-B", UAK, "impact"] + list(args), cwd=proj, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def run_json(proj, *args):
    rc, out, err = run(proj, *(list(args) + ["--json"]))
    try:
        return rc, json.loads(out), err
    except ValueError:
        return rc, {"_raw": out}, err


@contextlib.contextmanager
def inproc(proj):
    """Run uak.main in this process (for monkeypatched checks); yields (stdout, stderr) buffers."""
    old_env = os.environ.get("UAK_PROJECT_DIR")
    os.environ["UAK_PROJECT_DIR"] = proj
    uak._UPLUGIN_INDEX.clear()
    out, err = io.StringIO(), io.StringIO()
    old = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = out, err
    try:
        yield out, err
    finally:
        sys.stdout, sys.stderr = old
        if old_env is None:
            os.environ.pop("UAK_PROJECT_DIR", None)
        else:
            os.environ["UAK_PROJECT_DIR"] = old_env


def cache_of(proj):
    path = os.path.join(proj, "AgentKit", ".local", "impact-cache.json.gz")
    with gzip.open(path, "rb") as f:
        return json.loads(f.read().decode("utf-8"))


def target(data, index=0):
    return data["targets"][index]


def labels(t, key="linked"):
    return dict((x["path"], x.get("label", "")) for x in t[key])


# ------------------------------------------------------------------------------------------------ summary parsing
def t_summary():
    names = ["/Game/A/B", "None", "Health", "BP_Thing_C"]
    for layout in ("4.26", "5.4", "5.6"):
        b = mk.package(names, layout=layout, native="/Script/MyGame.MyCharacter")
        info = uak._impact_summary(b)
        ok = info is not None and info[1] == len(names) and info[2] is True
        text, end = uak._impact_walk_names(b, info[0], info[1], info[2]) if ok else ("", 0)
        check("summary: layout %s parses (name count, hashes, header size)" % layout,
              ok and text.split("\n") == names and info[3] > end, info)
    b = mk.package(names, layout="5.6")
    check("summary: 5.6 layout (saved hash before TotalHeaderSize) gives the right header size",
          uak._impact_summary(b)[3] == len(b) - 256, uak._impact_summary(b))
    b = mk.package(names, unversioned=True, flags=0x80000000)
    check("summary: unversioned (cooked) package parses with both layouts tried", uak._impact_summary(b) is not None)
    check("summary: refuses a file without the package tag", uak._impact_summary(b"\0" * 100) is None)
    check("summary: refuses an LFS pointer", uak._impact_summary(mk.LFS_POINTER) is None)
    check("summary: refuses an unknown legacy version (-5)",
          uak._impact_summary(mk.package(names, legacy=-5)) is None)
    bad = bytearray(mk.package(names))
    info = uak._impact_summary(bytes(bad))
    struct.pack_into("<i", bad, info[0], 99999)        # first name entry length nonsense
    check("summary: refuses a name table whose first entry is not valid", uak._impact_summary(bytes(bad)) is None)
    short = mk.package(names)[:40]
    check("summary: refuses a truncated summary", uak._impact_summary(short) is None)
    b = mk.package(names)
    info = uak._impact_summary(b)
    try:
        uak._impact_walk_names(b[:info[0] + 10], info[0], info[1], info[2])
        check("walk: a name table cut short raises IndexError", False)
    except IndexError:
        check("walk: a name table cut short raises IndexError", True)
    bad = bytearray(b)
    bad[info[0] + 4 + len(names[0])] = ord("x")          # terminator of the first entry
    try:
        uak._impact_walk_names(bytes(bad), info[0], info[1], info[2])
        check("walk: a missing terminator raises ValueError", False)
    except ValueError:
        check("walk: a missing terminator raises ValueError", True)
    many = ["/Game/Big/DT_Big"] + ["RowName_%05d_with_padding_to_make_it_long" % k for k in range(3000)]
    path = os.path.join(WORK, "unit", "Big.uasset")
    write(path, mk.package(many))
    how, text, native, low, span = uak._impact_read_package(path, "/Game/Big/DT_Big")
    check("reader: a name table past 64 KB is read to its end",
          how == "names" and text.endswith(many[-1]) and span[1] > 65536, (how, span))


# ------------------------------------------------------------------------------------------------ reader edge cases
def t_reader():
    d = os.path.join(WORK, "unit")
    cases = {
        "empty": (b"", "notpkg"),
        "lfs": (mk.LFS_POINTER, "notpkg"),
        "unknown": (mk.package(["/Game/U/Unknown", "SecretName", "None"], legacy=-5), "unparsed"),
        "truncated": (mk.package(["/Game/T/Trunc"] + ["N%04d" % k for k in range(4000)])[:30000], "unparsed"),
        "cooked": (mk.package(["/Game/C/Cooked", "None", "Cooked"], unversioned=True, flags=0x80000000), "names"),
        "suspect": (mk.package(["/Game/Somewhere/Else", "None", "Moved"], saved=mk.fstring("HiddenSaved")),
                    "suspect"),
    }
    own = {"empty": "/Game/E/E", "lfs": "/Game/L/L", "unknown": "/Game/U/Unknown", "truncated": "/Game/T/Trunc",
           "cooked": "/Game/C/Cooked", "suspect": "/Game/S/Suspect"}
    for name, (data, want) in sorted(cases.items()):
        path = os.path.join(d, name + ".uasset")
        write(path, data)
        how, text, native, low, span = uak._impact_read_package(path, own[name])
        check("reader: %s file reads as %s" % (name, want), how == want, how)
        if name == "unknown":
            check("reader: unknown layout falls back to length-prefixed strings in the first 1 MB",
                  "secretname" in text.lower().split("\n"), text[:200])
        if name == "suspect":
            check("reader: suspect package also searches the first 1 MB (saved strings added as names)",
                  "HiddenSaved" in text.split("\n") and len(low) == len(data), (text, len(low)))
    path = os.path.join(d, "missing.uasset")
    check("reader: a file that cannot be opened counts as busy", uak._impact_read_package(path, "/Game/X")[0] == "busy")
    # native parent in the header tail: inside the first read, past 64 KB, and past 256 KB
    for pad, label in ((1000, "inside the first 64 KB"), (100000, "past 64 KB (tail read)"),
                       (400000, "in a header over 256 KB")):
        path = os.path.join(d, "BP_Tail%d.uasset" % pad)
        write(path, mk.blueprint("/Game/D/BP_Tail%d" % pad, ("/Script/MyGame", "MyCharacter"),
                                 "/Script/MyGame.MyCharacter", header_pad=pad))
        how, text, native, low, span = uak._impact_read_package(path, "/Game/D/BP_Tail%d" % pad)
        check("reader: native parent found %s" % label, native == "/Script/MyGame.MyCharacter", (how, native))
    path = os.path.join(d, "NotBP.uasset")
    write(path, mk.package(["/Game/D/NotBP", "None", "StaticMesh"], native="/Script/MyGame.MyCharacter"))
    check("reader: no native parent recorded for a package that is not a Blueprint",
          uak._impact_read_package(path, "/Game/D/NotBP")[2] == "")
    # numbered own path passes the self-test (stored as base + number)
    path = os.path.join(d, "M_Cube_1.uasset")
    write(path, mk.package(["/Game/Meshes/M_Cube", "None", "M_Cube"]))
    check("reader: self-test accepts a numbered own path stored as its base",
          uak._impact_read_package(path, "/Game/Meshes/M_Cube_1")[0] == "names")
    write(path, mk.package(["/Game/Meshes/M_Cube_01", "None"]))
    check("reader: self-test does not split a leading-zero number (M_Cube_01 stays whole)",
          uak._impact_read_package(path, "/Game/Meshes/M_Cube_01")[0] == "names"
          and uak._impact_numbered_base("M_Cube_01") is None)
    check("numbered rule: _N without a leading zero, or exactly _0",
          uak._impact_numbered_base("M_Cube_1") == "M_Cube" and uak._impact_numbered_base("Wave_0") == "Wave"
          and uak._impact_numbered_base("Wave_00") is None and uak._impact_numbered_base("Wave_") is None)
    # UTF-16 names
    path = os.path.join(d, "Utf16.uasset")
    write(path, mk.package(["/Game/I18n/Utf16", "BP_Ennemi_\u00c9lite", "BP_\u654c\u4eba", "DT_\u00d6lfass", "None"],
                           saved=mk.fstring("BP_\u5141\u8bb8")))
    how, text, native, low, span = uak._impact_read_package(path, "/Game/I18n/Utf16")
    check("reader: UTF-16 name entries decode (accented and CJK names)",
          how == "names" and "bp_\u654c\u4eba" in text.lower().split("\n") and "dt_\u00f6lfass" in text.lower(),
          text)
    nb = uak._impact_bytes("BP_\u5141\u8bb8")[0]
    check("reader: a UTF-16 search term matches saved UTF-16 bytes (encoded first, then lowered as bytes)",
          low.find(nb, span[1]) != -1)
    # cloud-only and long paths
    class St(object):
        st_file_attributes = 0x400000
    check("cloud-only: OneDrive placeholder attributes are recognised", uak._impact_cloud_only(St()))
    St.st_file_attributes = 0x20
    check("cloud-only: a normal file is not cloud-only", not uak._impact_cloud_only(St()))
    old = uak.IS_WINDOWS
    try:
        uak.IS_WINDOWS = True
        long_path = "C:\\Proj\\Content\\" + "Deep\\" * 60 + "BP_X.uasset"
        check("long paths: Windows paths near MAX_PATH get the \\\\?\\ prefix",
              uak._impact_long_path(long_path).startswith("\\\\?\\"))
        check("long paths: short paths are left alone", uak._impact_long_path("C:\\P\\a.uasset") == "C:\\P\\a.uasset")
    finally:
        uak.IS_WINDOWS = old


# ------------------------------------------------------------------------------------------------ Windows share open
def t_windows_open():
    path = os.path.join(WORK, "unit", "share.uasset")
    write(path, b"\xc1\x83\x2a\x9e" + b"payload")
    calls = {}

    def create(p, access, share, sec, disposition, flags, template):
        calls.update(path=p, access=access, share=share, disposition=disposition, flags=flags)
        return calls.get("ret", 1234)

    def close(h):
        calls["closed"] = h

    def osfhandle(h, flags):
        if calls.get("fail_fd"):
            raise OSError("no fd")
        return os.open(path, os.O_RDONLY)

    saved = list(uak._IMPACT_WIN)
    try:
        uak._IMPACT_WIN[:] = [create, close, osfhandle, lambda: 32, -1]
        with uak._impact_open_shared(path) as f:
            data = f.read()
        check("windows open: CreateFileW asks GENERIC_READ, shares read+write+delete, OPEN_EXISTING",
              calls["access"] == 0x80000000 and calls["share"] == 0x7 and calls["disposition"] == 3, calls)
        check("windows open: the handle becomes a normal file object", data.endswith(b"payload"))
        calls["ret"] = -1
        try:
            uak._impact_open_shared(path)
            check("windows open: an invalid handle raises OSError (counted as busy)", False)
        except OSError:
            check("windows open: an invalid handle raises OSError (counted as busy)", True)
        calls["ret"], calls["fail_fd"] = 99, True
        try:
            uak._impact_open_shared(path)
        except OSError:
            pass
        check("windows open: the handle is closed when open_osfhandle fails", calls.get("closed") == 99)
    finally:
        uak._IMPACT_WIN[:] = saved
    check("windows open: the ctypes loader exists (imported lazily, Windows only)",
          callable(uak._impact_win_api) and (uak.IS_WINDOWS or not uak._IMPACT_WIN))


# ------------------------------------------------------------------------------------------------ classification
def t_classify():
    pk = ["/game/a/user1\nhealth\nmaxhealth\nability.fire.primary\nm_cube\neweapon::rifle",
          "/game/a/user2\n/game/simplerefs/softref.softref_c\n/game/x/y:sub\n'/game/q/r'",
          "/game/a/user3\nhealthbar\nability.fireball"]
    chunks = uak.impact_chunks(pk, size=10)            # one chunk per package: exercises chunk boundaries
    found = uak.impact_scan(chunks, {"health": "name", "ability.fire": "tag", "m_cube": "exact",
                                     "eweapon::rifle": "exact", "/game/simplerefs/softref": "path",
                                     "/game/x/y": "path", "/game/q/r": "path", "/game/a/user": "path"})
    check("classify: exact entry", found["health"].get(0) == "exact", found["health"])
    check("classify: contains (part of a longer name)", found["health"].get(2) == "contains", found["health"])
    check("classify: child tag", found["ability.fire"].get(0) == "child", found["ability.fire"])
    check("classify: a tag prefix that is not a child tag is only 'contains'", found["ability.fire"].get(2) ==
          "contains", found["ability.fire"])
    check("classify: numbered base as a whole entry", found["m_cube"] == {0: "exact"}, found["m_cube"])
    check("classify: enum value Class::Member as a whole entry", found["eweapon::rifle"] == {0: "exact"})
    check("classify: a one-name soft path 'path.Object' counts as exact (4.26-5.0)",
          found["/game/simplerefs/softref"] == {1: "exact"}, found["/game/simplerefs/softref"])
    check("classify: 'path:Sub' and a quoted path count as exact",
          found["/game/x/y"] == {1: "exact"} and found["/game/q/r"] == {1: "exact"})
    check("classify: a longer path is only 'contains'", set(found["/game/a/user"].values()) == {"contains"})


# ------------------------------------------------------------------------------------------------ fixture project
def t_fixture_project():
    proj = project("fixture")
    rc, data, err = run_json(proj, "AMyCharacter::Health")
    t = target(data)
    linked = labels(t)
    check("family: exit 0 and JSON output", rc == 0 and data.get("ok") is True, (rc, err, data)[:3])
    check("family: C++ subclass chain found from Source (AMyCharacter, AMyHero)",
          t.get("family") == ["AMyCharacter", "AMyHero"], t.get("family"))
    check("family: Blueprint child that names the member is 'names Health (sets or uses it)'",
          linked.get("/Game/Blueprints/BP_Hero", "").startswith("names Health (sets or uses it)"), linked)
    check("family: Blueprint grandchild (child of a Blueprint) is confirmed and 'inherits'",
          linked.get("/Game/Blueprints/BP_HeroChild", "").startswith("inherits it"), linked)
    check("family: Blueprint child of a C++ subclass, in a nested Game Feature plugin (/Feat)",
          "native parent MyHero" in linked.get("/Feat/BP_FeatHero", ""), linked)
    check("family: map instance of a confirmed Blueprint", linked.get("/Game/Maps/Arena", "").startswith(
        "instance of BP_Hero"), linked)
    ext = [x for x in t["linked"] if "__ExternalActors__" in x["path"]]
    check("family: external actor instance grouped under its map",
          len(ext) == 1 and ext[0].get("map") == "/Game/Maps/Arena" and "names Health" in ext[0]["label"], ext)
    codes = set(c["label"] for c in t["code"])
    for want in ("declaration", "DOREPLIFETIME", "ini key", "redirect line (not from it)", "note"):
        check("code labels: %s" % want, want in codes, sorted(codes))
    check("warning: the Stamina->Health line (Health is only the new name) does not silence it", len(t["warnings"]) == 1 and "no redirect line has it as the old name" in t["warnings"][0], t["warnings"])
    rc, out, err = run(proj, "AMyCharacter::Health")
    check("text: external actors print as one line under the map",
          "/Game/Maps/Arena (1 external actor package): instance of BP_HeroChild" in out, out)

    rc, data, err = run_json(proj, "AMyCharacter")
    t = target(data)
    check("class target: children at any depth and instances",
          set(labels(t)) >= {"/Feat/BP_FeatHero", "/Game/Blueprints/BP_Hero", "/Game/Blueprints/BP_HeroChild",
                             "/Game/Maps/Arena"}, labels(t))
    check("class target: declared in MyCharacter.h", t["declared"] and t["declared"][0]["file"]
          == "Source/MyGame/Public/MyCharacter.h", t["declared"])
    rc, data3, err = run_json(proj, "ACharacter")
    check("engine class: ACharacter (not declared) still gets the project's C++ subclasses and their Blueprints",
          target(data3)["family"] == ["ACharacter", "AMyCharacter", "AMyHero"]
          and "/Game/Blueprints/BP_HeroChild" in labels(target(data3)) and "/Feat/BP_FeatHero" in labels(target(data3)),
          target(data3))
    rc, data2, err = run_json(proj, "MyCharacter")
    check("prefix: the reflected name MyCharacter resolves to the declared class AMyCharacter",
          target(data2)["kind"] == "class" and target(data2).get("family") == t.get("family"))
    rc, data, err = run_json(proj, "/Game/Blueprints/BP_Hero")
    t = target(data)
    lk = labels(t)
    check("redirector: the ObjectRedirector to the target is listed",
          lk.get("/Game/Old/BP_OldHero", "").startswith("redirector to it"), lk)
    check("redirector: a package naming the old path is 'via redirector at <old path>: fix up redirectors first'",
          lk.get("/Game/Maps/OldArena") == "via redirector at /Game/Old/BP_OldHero: fix up redirectors first", lk)
    check("path target: a Blueprint child and a map reference it",
          lk.get("/Game/Blueprints/BP_HeroChild") == "references it" and lk.get("/Game/Maps/Arena")
          == "references it", lk)
    texts = [(c["label"], c["file"]) for c in t["code"]]
    check("text search: quoted paths in C++ and ini match ('/Game/...' with lookarounds)",
          ("other use", "Source/MyGame/Private/MyCharacter.cpp") in texts
          and ("ini value", "Config/DefaultGame.ini") in texts, texts)
    rc, data, err = run_json(proj, "/Game/Old/BP_OldHero")
    check("redirector: a target that is itself a redirector says so",
          any("itself a redirector" in n for n in target(data)["notes"]), target(data)["notes"])
    rc, data, err = run_json(proj, "BP_Hero")
    t = target(data)
    check("bare asset name: its package path and BP_Hero_C are searched too",
          any("is also a package" in n for n in t["notes"]) and "/Game/Blueprints/BP_HeroChild" in labels(t), t)
    rc, data, err = run_json(proj, "/Game/Meshes/M_Cube_1")
    t = target(data)
    check("numbered: /Game/Meshes/M_Cube_1 finds SM_Box as 'it or a numbered sibling'",
          labels(t, "name_only").get("/Game/Meshes/SM_Box", "").endswith("(it or a numbered sibling)"), t)
    rc, data, err = run_json(proj, "Rifle")
    t = target(data)
    check("row: DataTable package names the row and the Find in Blueprints check is set",
          "/Game/Data/DT_Weapons" in labels(t, "name_only") and t["check_in_editor"], t)
    rc, data, err = run_json(proj, "Ability.Fire")
    t = target(data)
    codes = set(c["label"] for c in t["code"])
    check("tag: child tag in a package, tag definitions (ini, UE_DEFINE_GAMEPLAY_TAG), GameplayTagRedirects line",
          labels(t).get("/Game/Blueprints/BP_Hero") == "names a child tag" and "tag definition" in codes
          and "redirect line (not from it)" in codes and t["check_in_editor"], (labels(t), codes))
    rc, data, err = run_json(proj, "Content/Blueprints/BP_Hero.uasset")
    t = target(data)
    check("content file: mount path, links, and what it uses from its own name table",
          t["display"] == "/Game/Blueprints/BP_Hero" and "/Script/MyGame" in t["uses"]
          and any("native parent class: /Script/MyGame.MyCharacter" in n for n in t["notes"]), t)
    rc, out, err = run(proj, "Source/MyGame/Public/MyCharacter.h")
    check("source file: one summary line per reflected name",
          "Target Source/MyGame/Public/MyCharacter.h (3 names)" in out and "  Health (property of MyCharacter):" in out
          and "  ServerFire (function of MyCharacter):" in out, out)
    rc, out, err = run(proj, "Source/MyGame/Public/MyCharacter.h", "--all")
    check("source file: --all prints full sections per name", "Target Health (property of MyCharacter) (from" in out
          and "linked assets (confirmed)" in out, out[:600])
    rc, data, err = run_json(proj, "Source/MyGame/Private/MyCharacter.cpp")
    check("source file: a .cpp without reflected names uses its header",
          any("using its header" in n for n in target(data)["notes"]), target(data))
    rc, data, err = run_json(proj, "AMyCharacter::ServerFire")
    t = target(data)
    check("function member: children that do not name it 'inherit it (does not name it)' and no warning",
          all(v.startswith("inherits it (does not name it)") for k, v in labels(t).items() if "BP_" in k)
          and not t["warnings"], t)


# ------------------------------------------------------------------------------------------------ labels and warnings
def t_labels_and_warning():
    proj = project("labels")
    write(os.path.join(proj, "Source/MyGame/Private/Tests/HeroTest.cpp"),
          '#include "Misc/AutomationTest.h"\nIMPLEMENT_SIMPLE_AUTOMATION_TEST(FHeroTest, "Project.Hero", 0)\n'
          'bool FHeroTest::RunTest(const FString& P) { return Armor > 0; }\n')
    write(os.path.join(proj, "Content/Data/DA_Armor.uasset"),
          mk.package(["/Game/Data/DA_Armor", "Armor", "IntProperty", "None", "/Script/MyGame", "MyHero"]))
    write(os.path.join(proj, "Content/Data/DA_Other.uasset"),
          mk.package(["/Game/Data/DA_Other", "AIMoveTo", "None"]))
    write(os.path.join(proj, "Content/Data/DA_IMove.uasset"),
          mk.package(["/Game/Data/DA_IMove", "IMoveTo", "None"]))
    write(os.path.join(proj, "Content/Data/DA_I18n.uasset"),
          mk.package(["/Game/Data/DA_I18n", "BP_Ennemi_\u00c9lite", "BP_\u654c\u4eba", "None"],
                     saved=mk.fstring("BP_\u5141\u8bb8")))
    write(os.path.join(proj, "Content/Data/DA_Enum.uasset"),
          mk.package(["/Game/Data/DA_Enum", "EWeapon::Rifle", "EWeapon", "None", "/Script/MyGame"]))
    rc, data, err = run_json(proj, "AMyHero::Armor")
    t = target(data)
    codes = set(c["label"] for c in t["code"])
    check("code labels: test (automation test file)", "test" in codes, sorted(codes))
    check("code labels: declaration of the UPROPERTY", "declaration" in codes, sorted(codes))
    check("warning: a reflected name packages name, with no redirect line, gets the CoreRedirects warning",
          len(t["warnings"]) == 1 and "[CoreRedirects]" in t["warnings"][0], t["warnings"])
    check("member: a package naming the member and its class is linked ('names Armor and its class')",
          labels(t).get("/Game/Data/DA_Armor") == "names Armor and its class", labels(t))
    rc, data, err = run_json(proj, "AIMoveTo")
    t = target(data)
    check("prefix: AIMoveTo is not declared, so it stays whole (a package naming only IMoveTo is no match)",
          list(labels(t, "name_only")) == ["/Game/Data/DA_Other"] and t["kind"] == "name"
          and "/Game/Data/DA_IMove" not in json.dumps(t), t)
    os.remove(os.path.join(proj, "AgentKit", ".local", "impact-cache.json.gz"))   # saved values: read now only
    rc, data, err = run_json(proj, "BP_\u654c\u4eba", "bp_ennemi_\u00e9lite", "BP_\u5141\u8bb8")
    check("UTF-16: a CJK name matches its UTF-16 entry", "/Game/Data/DA_I18n" in labels(target(data, 0), "name_only"))
    check("UTF-16: an accented name matches case-insensitively",
          "/Game/Data/DA_I18n" in labels(target(data, 1), "name_only"))
    check("UTF-16: a name only in saved bytes is 'in saved values' (packages read now)",
          [x["path"] for x in target(data, 2)["saved_values"]] == ["/Game/Data/DA_I18n"], target(data, 2))
    rc, data, err = run_json(proj, "BP_\u5141\u8bb8")
    check("saved values: a run from the cache does not claim them, and the coverage line says why",
          not target(data)["saved_values"] and "Hits in saved values only cover the 0 packages read now"
          in data["coverage"]["line"], data["coverage"]["line"])
    rc, data, err = run_json(proj, "EWeapon::Rifle")
    check("enum: Class::Member found as an enum value entry",
          labels(target(data)).get("/Game/Data/DA_Enum") == "names the enum value EWeapon::Rifle", target(data))
    # a name that is both a struct's reflected name and a property: the property, unless the C++ name is given
    write(os.path.join(proj, "Source/MyGame/Public/HealthTypes.h"),
          '#pragma once\n#include "HealthTypes.generated.h"\nUSTRUCT(BlueprintType)\nstruct MYGAME_API FHealth\n{\n'
          '\tGENERATED_BODY()\n\tUPROPERTY(EditAnywhere) float Value = 0.f;\n};\n')
    write(os.path.join(proj, "Content/Data/DA_Struct.uasset"),
          mk.package(["/Game/Data/DA_Struct", "Health", "StructProperty", "None", "/Script/MyGame"]))
    rc, data, err = run_json(proj, "Health", "FHealth")
    check("ambiguous name: Health resolves to the property and notes the struct FHealth",
          target(data, 0)["kind"] == "property" and any("FHealth" in n for n in target(data, 0)["notes"]),
          target(data, 0))
    check("struct: FHealth is a struct target; a package naming it and its module 'uses it'",
          target(data, 1)["kind"] == "struct" and labels(target(data, 1)).get("/Game/Data/DA_Struct")
          == "uses it (names it and /Script/MyGame)", target(data, 1))
    rc, data, err = run_json(proj, "/Script/MyGame.MyCharacter", "/Script/Engine.Character")
    check("/Script path: a project class resolves to its declaration and family",
          target(data, 0)["kind"] == "class" and target(data, 0)["family"] == ["AMyCharacter", "AMyHero"],
          target(data, 0))
    check("/Script path: an engine class becomes a class target with its module",
          target(data, 1)["display"] == "Character (class /Script/Engine.Character)", target(data, 1))
    write(os.path.join(proj, "Engine/Build/Build.version"), '{"MajorVersion": 5}\n')
    write(os.path.join(proj, "Engine/Source/Runtime/Core/Public/Health.h"), 'int Health;\n')
    rc, out, err = run(proj, "Health")
    check("walk: an engine tree inside the project folder is skipped (and said so)",
          "Engine/Source" not in out and "the engine folder" in out, out[-600:])
    rc, data, err = run_json(proj, "Health", "Ability.Fire", "/Game/Blueprints/BP_Hero")
    check("several targets share one pass (one coverage, three targets)",
          len(data["targets"]) == 3 and data["coverage"]["read_now"] + data["coverage"]["from_cache"] > 0)


# ------------------------------------------------------------------------------------------------ cache
def t_cache():
    proj = project("cache")
    cpath = os.path.join(proj, "AgentKit", ".local", "impact-cache.json.gz")
    local_before = set(os.listdir(os.path.join(proj, "AgentKit"))) if os.path.isdir(os.path.join(proj, "AgentKit")) \
        else set()
    rc, data, err = run_json(proj, "Health")
    n = data["coverage"]["packages"]
    check("cache: first run builds it (all packages read now)", data["cache"]["state"] == "none"
          and data["cache"]["written"] and data["coverage"]["read_now"] == n and os.path.isfile(cpath), data["cache"])
    c = cache_of(proj)
    entry = c["packages"].get("Content/Blueprints/BP_Hero.uasset")
    check("cache: gzip JSON with format, reader and per-package [size, mtime ns, how, names, native, redirector]",
          c["format"] == uak.IMPACT_CACHE_FORMAT and c["reader"] == uak.IMPACT_READER_VERSION
          and isinstance(entry, list) and len(entry) == 6 and entry[2] == "names"
          and entry[4] == "/Script/MyGame.MyCharacter" and "health" in entry[3].split("\n"), entry)
    check("cache: the ObjectRedirector is flagged", c["packages"]["Content/Old/BP_OldHero.uasset"][5] == 1)
    files = sorted(os.listdir(os.path.join(proj, "AgentKit", ".local")))
    check("cache: impact writes only its cache (no other file in AgentKit)", files == ["impact-cache.json.gz"]
          and set(os.listdir(os.path.join(proj, "AgentKit"))) - local_before <= {".local", "custom"}, files)
    rc, data, err = run_json(proj, "Health")
    check("cache: second run reads nothing (all from the cache) and does not rewrite it",
          data["coverage"]["from_cache"] == n and data["coverage"]["read_now"] == 0 and not data["cache"]["written"],
          data["coverage"])
    # change one package (size changes), and touch another (same size, new mtime)
    bp = os.path.join(proj, "Content/Blueprints/BP_Hero.uasset")
    write(bp, mk.blueprint("/Game/Blueprints/BP_Hero", ("/Script/MyGame", "MyCharacter"),
                           "/Script/MyGame.MyCharacter", extra=["Health", "Stamina", "FloatProperty"]))
    arena = os.path.join(proj, "Content/Maps/Arena.umap")
    st = os.stat(arena)
    os.utime(arena, ns=(st.st_atime_ns, st.st_mtime_ns + 5000000000))
    rc, data, err = run_json(proj, "Stamina")
    check("cache: only changed files are read again (size or mtime differ)",
          data["coverage"]["read_now"] == 2 and data["coverage"]["from_cache"] == n - 2 and data["cache"]["written"],
          data["coverage"])
    check("cache: the changed package's new names are found", "/Game/Blueprints/BP_Hero" in
          labels(target(data), "linked") or "/Game/Blueprints/BP_Hero" in labels(target(data), "name_only"),
          target(data))
    os.remove(os.path.join(proj, "Content/Meshes/SM_Box.uasset"))
    rc, data, err = run_json(proj, "Health")
    check("cache: a deleted file drops out of the cache", "Content/Meshes/SM_Box.uasset" not in
          cache_of(proj)["packages"] and data["coverage"]["packages"] == n - 1 and data["cache"]["written"])
    # damaged, truncated, other format, other reader
    for label, payload in (("damaged (not gzip)", b"garbage, not a cache"),
                           ("truncated gzip", open(cpath, "rb").read()[:100])):
        write(cpath, payload)
        rc, data, err = run_json(proj, "Health")
        check("cache: %s is ignored and rebuilt (said so)" % label,
              rc == 0 and data["cache"]["state"] == "damaged" and data["coverage"]["read_now"] == n - 1
              and "rebuilt: the old cache file was damaged" in data["cache"]["line"], data["cache"])
    good = cache_of(proj)
    for label, change in (("format version", {"format": 0}), ("reader version", {"reader": 999})):
        obj = dict(good)
        obj.update(change)
        with gzip.open(cpath, "wb") as f:
            f.write(json.dumps(obj).encode("utf-8"))
        rc, data, err = run_json(proj, "Health")
        check("cache: a different %s is ignored and rebuilt (said so)" % label,
              data["cache"]["state"] == "other reader" and data["coverage"]["read_now"] == n - 1
              and "different package reader" in data["cache"]["line"], data["cache"])
    obj = dict(good)
    obj["packages"] = dict(good["packages"])
    obj["packages"]["Content/Blueprints/BP_Hero.uasset"] = ["bad", 1]
    with gzip.open(cpath, "wb") as f:
        f.write(json.dumps(obj).encode("utf-8"))
    rc, data, err = run_json(proj, "Health")
    check("cache: a malformed entry is read again, the rest reused",
          data["coverage"]["read_now"] == 1 and data["coverage"]["from_cache"] == n - 2, data["coverage"])
    # atomic write: a failing rename leaves the old cache intact and no temporary file behind
    before = open(cpath, "rb").read()
    write(bp, mk.blueprint("/Game/Blueprints/BP_Hero", ("/Script/MyGame", "MyCharacter"),
                           "/Script/MyGame.MyCharacter", extra=["Health", "Mana"]))
    real_replace, real_sleep = uak.os.replace, uak.time.sleep
    calls = []

    def failing(a, b):
        calls.append(a)
        raise OSError(13, "locked")
    try:
        uak.os.replace, uak.time.sleep = failing, lambda s: None
        with inproc(proj) as (out, err):
            rc = uak.main(["impact", "Mana"])
    finally:
        uak.os.replace, uak.time.sleep = real_replace, real_sleep
    leftovers = [f for f in os.listdir(os.path.dirname(cpath)) if ".tmp" in f]
    check("cache: atomic write (rename retried, old cache untouched, no temporary file left, run still answers)",
          rc == 0 and len(calls) == 20 and open(cpath, "rb").read() == before and not leftovers
          and "not saved" in out.getvalue(), (rc, len(calls), leftovers, out.getvalue()[-300:]))
    rc, data, err = run_json(proj, "Mana")
    check("cache: the next run saves it", data["cache"]["written"] and data["coverage"]["read_now"] == 1)
    # --dry-run never writes; --under keeps entries outside its folder
    os.remove(cpath)
    rc, out, err = run(proj, "Health", "--dry-run")
    check("cache: --dry-run answers and writes no cache", rc == 0 and not os.path.exists(cpath)
          and "not saved (--dry-run)" in out, out[-400:])
    rc, data, err = run_json(proj, "Health")
    rc, data, err = run_json(proj, "Health", "--under", "/Game/Blueprints")
    check("--under: only that folder is read or matched (coverage says so)",
          data["coverage"]["under"] == "/Game/Blueprints" and data["coverage"]["packages"] == 2
          and "under /Game/Blueprints" in data["coverage"]["line"], data["coverage"])
    check("--under: cache entries outside the folder are kept", len(cache_of(proj)["packages"]) == n - 1)
    rc, data, err = run_json(proj, "Health", "--under", os.path.join(proj, "Content", "Maps"))
    check("--under: a file system folder under Content is accepted", data["coverage"].get("under") == "/Game/Maps",
          data["coverage"])


# ------------------------------------------------------------------------------------------------ budget, busy, errors
def t_budget():
    proj = project("budget", overlay=False)
    for k in range(60):
        write(os.path.join(proj, "Content/Env/Area%d/SM_Rock%d.uasset" % (k % 3, k)),
              mk.package(["/Game/Env/Area%d/SM_Rock%d" % (k % 3, k), "None", "StaticMesh", "Rock"]))
    for k in range(10):
        write(os.path.join(proj, "Content/__ExternalActors__/Maps/Big/0/A%d/X%d.uasset" % (k, k)),
              mk.package(["/Game/__ExternalActors__/Maps/Big/0/A%d/X%d" % (k, k), "None", "Rock"]))
    real = uak._impact_read_package

    def slow(path, own):
        time.sleep(0.02)
        return real(path, own)
    old_progress = uak.IMPACT_PROGRESS_SECONDS
    try:
        uak._impact_read_package = slow
        uak.IMPACT_PROGRESS_SECONDS = 0
        with inproc(proj) as (out, err):
            rc = uak.main(["impact", "Rock", "--max-seconds", "0.5"])
    finally:
        uak._impact_read_package = real
        uak.IMPACT_PROGRESS_SECONDS = old_progress
    text = out.getvalue()
    m = re.search(r"incomplete: (\d+) not read \((\d+) time budget\)", text)
    check("budget: a partial answer starts its coverage with 'incomplete: N not read (N time budget)'",
          rc == 0 and m and 0 < int(m.group(1)) < 70, text[-900:])
    check("budget: names the folders it did not reach (external actors last) and suggests --under",
          "not reached in 0 s:" in text and "/Game/__ExternalActors__ (10)" in text and "--under" in text, text[-600:])
    check("budget: progress lines go to stderr", "uak impact: packages read" in err.getvalue(), err.getvalue()[:300])
    rc, data, err2 = run_json(proj, "Rock")
    check("budget: the next run continues from the cache (what was read is kept)",
          data["coverage"]["from_cache"] > 0 and data["coverage"]["read_now"] > 0 and not data["incomplete"],
          data["coverage"])
    # busy file and folder error (monkeypatched: this check may run as root)
    real_open = uak._impact_open
    real_scandir = uak.os.scandir

    def busy_open(path):
        if path.endswith("SM_Rock7.uasset"):
            raise OSError(32, "sharing violation")
        return real_open(path)

    def broken_scandir(path):
        if path.endswith("Area2"):
            raise OSError(13, "Permission denied")
        return real_scandir(path)
    write(os.path.join(proj, "Content/Env/Area0/SM_Rock0.uasset"),
          mk.package(["/Game/Env/Area0/SM_Rock0", "None", "StaticMesh", "Rock", "Changed"]))
    write(os.path.join(proj, "Content/Env/Area1/SM_Rock7.uasset"),
          mk.package(["/Game/Env/Area1/SM_Rock7", "None", "Rock", "Changed"]))
    write(os.path.join(proj, "Content/Env/LFS.uasset"), mk.LFS_POINTER)
    try:
        uak._impact_open, uak.os.scandir = busy_open, broken_scandir
        with inproc(proj) as (out, err):
            rc = uak.main(["impact", "Rock"])
    finally:
        uak._impact_open, uak.os.scandir = real_open, real_scandir
    text = out.getvalue()
    check("busy: a package that cannot be opened counts as busy and makes the answer incomplete",
          rc == 0 and re.search(r"incomplete: 2 not read \(1 busy, 1 not a package \(LFS pointer or empty\)\)", text),
          text[-900:])
    check("folder errors: a folder that cannot be listed is counted and named",
          "incomplete: 1 folder could not be listed" in text or "incomplete: 1 folders could not be listed" in text,
          text[-900:])


# ------------------------------------------------------------------------------------------------ usage and output
def t_usage_and_output():
    proj = project("usage")
    for args, label in ((["Source/Nope.h"], "a missing source file"), (["Health", "--under", "/Nope/X"],
                        "an --under outside the content roots"), (["Health", "--max-seconds", "0"],
                        "--max-seconds 0"), ([], "no target"), (["Some/Folder/thing.txt"], "a path that is no target")):
        rc, out, err = run(proj, *args)
        check("usage: %s exits 2" % label, rc == 2, (rc, out[-200:], err[-300:]))
    rc, out, err = run(proj, "Health")
    lines = out.rstrip("\n").split("\n")
    check("output: exit 0 and the answer's shape (Target, coverage, cache, then the fixed footer)",
          rc == 0 and lines[0].startswith("Target ") and any(x.startswith("coverage: ") for x in lines)
          and lines[-2].startswith("cache: ") and lines[-1].startswith("impact cannot see:"), out)
    check("output: never says 'safe'", not re.search(r"\bsafe\b", out, re.I))
    check("output: stdout only (stderr empty when nothing is slow)", err == "", err)
    rc, data, err = run_json(proj, "Health")
    keys = {"ok", "targets", "coverage", "incomplete", "not_reached", "cache", "cannot_see"}
    tkeys = {"target", "kind", "display", "notes", "declared", "code", "linked", "name_only", "contains",
             "saved_values", "uses", "warnings", "check_in_editor", "family"}
    check("--json: one JSON object with the documented keys", rc == 0 and set(data) == keys
          and set(target(data)) == tkeys, (set(data) ^ keys, set(target(data)) ^ tkeys))
    rc, out, err = run(proj, "NoSuchNameAnywhere")
    check("output: nothing found says 'none found by name'", "linked assets (confirmed): none found by name" in out
          and "code, config, data and notes: none found by name" in out, out)
    env = dict(os.environ, UAK_PROJECT_DIR=proj)
    p = subprocess.run([sys.executable, "-I", "-B", UAK, "impact", "Source/MyGame/Public/MyCharacter.h",
                        "Content/Blueprints/BP_Hero.uasset", "--under", "Content/Blueprints", "--json"], cwd=WORK,
                       env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    data = json.loads(p.stdout.decode("utf-8")) if p.returncode == 0 else {}
    check("file targets: project-relative paths work from another folder",
          p.returncode == 0 and target(data, 0)["kind"] == "source" and data["targets"][-1]["display"]
          == "/Game/Blueprints/BP_Hero" and data["coverage"]["under"] == "/Game/Blueprints", (p.returncode,
                                                                                            p.stderr[-300:]))
    cpath = os.path.join(proj, "AgentKit", ".local", "impact-cache.json.gz")
    before = open(cpath, "rb").read()
    uak._UPLUGIN_INDEX.clear()
    probe = uak.impact_probe(uak.Project(proj), max_seconds=5, max_packages=4)
    check("probe (for uak report): reads a capped number of packages fresh, leaves the cache alone",
          probe["read"] == 4 and probe["packages"] == 10 and probe["how"].get("names") == 4
          and probe["per_second"] > 0 and open(cpath, "rb").read() == before, probe)
    rc, out, err = run(proj, "--help")
    check("help: documents the exact form", rc == 0 and "--under /Game/Folder" in out and "--max-seconds N" in out
          and "--all" in out, out[:400])


# ------------------------------------------------------------------------------------------------ threads
def t_threads():
    proj = project("threads", overlay=True)
    old = uak.IMPACT_THREADS
    try:
        uak.IMPACT_THREADS = 4
        with inproc(proj) as (out, err):
            rc = uak.main(["impact", "AMyCharacter::Health", "--json"])
        data = json.loads(out.getvalue())
    finally:
        uak.IMPACT_THREADS = old
    rc2, data2, err2 = run_json(project("threads1"), "AMyCharacter::Health")
    strip = lambda d: [(x["path"], x["label"]) for x in target(d)["linked"]]
    check("threads: 4 reader threads (the Windows path) give the same answer as one", rc == 0 and strip(data) ==
          strip(data2) and data["coverage"]["read_now"] == data2["coverage"]["read_now"], (strip(data), strip(data2)))


# ------------------------------------------------------------------------------------------------ real packages
def real_packages():
    """(path, own path, engine label) for the editor-saved packages in the downloaded test assets."""
    out = []
    rs = os.path.join(DL, "uasset-rs", "assets")
    for path in sorted(glob.glob(os.path.join(rs, "*", "*", "*.uasset"))):
        rel = os.path.relpath(path, rs).replace("\\", "/").split("/")
        out.append((path, "/Game/%s/%s" % (rel[1], rel[2][:-7]), rel[0]))
    api = os.path.join(DL, "uassetapi", "UAssetAPI.Tests", "TestAssets")
    own = {"TestEditorAssets/TestActorBP": "/Game/TestActorBP", "TestEditorAssets/TestMaterial": "/Game/TestMaterial",
           "TestEditorAssets/TestSoundClass": "/Game/audio/classes/TestSoundClass"}
    for path in sorted(glob.glob(os.path.join(api, "TestEditorUE5_7", "Blueprints", "*.uasset"))):
        out.append((path, "/Game/FirstPerson/Blueprints/" + os.path.basename(path)[:-7], "UE57"))
    for key, mpath in sorted(own.items()):
        path = os.path.join(api, key + ".uasset")
        if os.path.isfile(path):
            out.append((path, mpath, "UE427"))
    return out


def t_real():
    if not os.path.isdir(DL):
        testpaths.skip("test_impact real-package checks: no real packages (set UAK_REAL_PACKAGES)")
        return
    pkgs = real_packages()
    versions = sorted(set(v for _, _, v in pkgs))
    bad, bps, natives, truth = [], 0, 0, 0
    for path, own, ver in pkgs:
        how, text, native, low, span = uak._impact_read_package(path, own)
        if how != "names":
            bad.append((path, how))
        with open(path, "rb") as f:
            whole = f.read()
        if b"BlueprintGeneratedClass\x00" in whole[span[0]:span[1]]:
            bps += 1
            truth += 1 if re.search(rb"NativeParentClass\x00", whole) else 0
            natives += 1 if native else 0
    check("real: %d editor packages from %s parse by name table and pass the self-test" % (len(pkgs),
          ", ".join(versions)), not bad and len(pkgs) >= 85, bad)
    check("real: native parent read from the header tail for every Blueprint (%d of %d)" % (natives, bps),
          bps >= 80 and natives == bps == truth, (natives, bps, truth))
    big = [p for p in pkgs if p[0].endswith("BP_FirstPersonCharacter.uasset")]
    if big:
        how, text, native, low, span = uak._impact_read_package(big[0][0], big[0][1])
        check("real: a 5.7 Blueprint whose header is over 64 KB gets its native parent by the tail read",
              native == "/Script/Engine.Character" and uak._impact_summary(open(big[0][0], "rb").read(65536))[3]
              > 65536, native)
    cooked = [p for p in glob.glob(os.path.join(DL, "uassetapi", "**", "*.u*"), recursive=True)
              if p.endswith((".uasset", ".umap")) and os.path.exists(os.path.splitext(p)[0] + ".uexp")]
    hows = {}
    for path in cooked:
        how = uak._impact_read_package(path, "/Game/X")[0]
        hows[how] = hows.get(how, 0) + 1
    check("real: %d cooked packages (not editor saves) read without errors: %s" % (len(cooked), hows),
          "busy" not in hows and sum(hows.values()) == len(cooked))
    # project-level runs on real packages: a 4.26 project and a 5.6/5.7 project
    for ver in ("UE426", "UE56"):
        proj = project("real_" + ver, overlay=False)
        for path in glob.glob(os.path.join(DL, "uasset-rs", "assets", ver, "*", "*.uasset")):
            rel = os.path.relpath(path, os.path.join(DL, "uasset-rs", "assets", ver))
            dst = os.path.join(proj, "Content", rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(path, dst)
        for path in glob.glob(os.path.join(DL, "uassetapi", "UAssetAPI.Tests", "TestAssets", "TestEditorUE5_7",
                                           "Blueprints", "*.uasset")):
            dst = os.path.join(proj, "Content", "FirstPerson", "Blueprints", os.path.basename(path))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(path, dst)
        rc, data, err = run_json(proj, "/Game/SimpleRefs/SimpleRefsSoftRef", "ACharacter", "SimpleRefsGraphRef")
        soft = labels(target(data, 0))
        check("real %s: the soft reference to SimpleRefsSoftRef is found in SimpleRefsRoot%s" % (
            ver, " (one-name 'path.Object_C' entry)" if ver == "UE426" else ""),
            soft.get("/Game/SimpleRefs/SimpleRefsRoot") == "references it", soft)
        fam = labels(target(data, 1))
        check("real %s: ACharacter (an engine class) finds BP_FirstPersonCharacter by its native parent" % ver,
              fam.get("/Game/FirstPerson/Blueprints/BP_FirstPersonCharacter", "").startswith("Blueprint child"), fam)
        check("real %s: a bare asset name finds the package that references it" % ver,
              "/Game/SimpleRefs/SimpleRefsRoot" in labels(target(data, 2)), target(data, 2))
        check("real %s: every package read by name table, nothing suspect" % ver,
              data["coverage"]["suspect"] == 0 and data["coverage"]["unparsed"] == 0
              and data["coverage"]["names"] == data["coverage"]["packages"], data["coverage"])


def measure():
    """Throughput on the real packages: the reader alone, then cold and warm project runs (one project per engine
    version, packages at their real paths so the self-test passes), and the cache size per package."""
    if not os.path.isdir(DL):
        return
    pkgs = real_packages()
    t = time.time()
    rounds = 20
    for _ in range(rounds):
        for path, own, _ in pkgs:
            uak._impact_read_package(path, own)
    dt = time.time() - t
    note("measure: reader on %d real packages x %d: %.0f packages/s (page cache warm, one thread)" % (
        len(pkgs), rounds, len(pkgs) * rounds / dt))
    totals = {"n": 0, "cold": 0.0, "warm": 0.0, "bytes": 0, "suspect": 0}
    by_version = {}
    for path, own, ver in pkgs:
        by_version.setdefault(ver, []).append((path, own))
    for ver, items in sorted(by_version.items()):
        proj = project("measure_" + ver, overlay=False)
        for path, own in items:
            dst = os.path.join(proj, "Content", *(own.split("/")[2:])) + ".uasset"
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(path, dst)
        rc, cold, err = run_json(proj, "ACharacter")
        rc, warm, err = run_json(proj, "ACharacter")
        totals["n"] += cold["coverage"]["packages"]
        totals["cold"] += cold["coverage"]["seconds"]
        totals["warm"] += warm["coverage"]["seconds"]
        totals["suspect"] += cold["coverage"]["suspect"]
        totals["bytes"] += os.path.getsize(os.path.join(proj, "AgentKit", ".local", "impact-cache.json.gz"))
    n = totals["n"]
    note("measure: %d real packages in %d projects (suspect %d): cold %.3f s in impact (%.0f packages/s), warm "
         "%.3f s (%.0f packages/s); cache %d bytes in all (%.0f bytes/package, gzip header included)" % (
             n, len(by_version), totals["suspect"], totals["cold"], n / max(totals["cold"], 1e-6), totals["warm"],
             n / max(totals["warm"], 1e-6), totals["bytes"], totals["bytes"] / float(max(n, 1))))


def main():
    print("uak under test: %s" % UAK)
    for fn in (t_summary, t_reader, t_windows_open, t_classify, t_fixture_project, t_labels_and_warning, t_cache,
               t_budget, t_usage_and_output, t_threads, t_real):
        try:
            fn()
        except Exception:                     # a crashing group is one failure, the rest still run
            import traceback
            check("%s ran without an exception" % fn.__name__, False, traceback.format_exc())
    if "--measure" in sys.argv:
        measure()
    print("FAILURES: %d" % len(FAILS))
    if not FAILS:
        shutil.rmtree(WORK, ignore_errors=True)
    else:
        print("work folder kept: %s" % WORK)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
