"""Checks for the 5.4 review round 2 scale fixes in `uak impact` (worktree r2c): findings 27-33 and 11.
- equivalence: on a generated project of a few thousand packages (a C++ class family with many Blueprint children,
  maps and external actors placing them, data, materials, numbered and non-ASCII names, a redirector, a header with
  many members), the answers equal those of the code before this round (BASE_COMMIT), as text (with and without
  --all; without --all only a long class family heading may differ) and as JSON with --all;
- 27/28: exact needles share one pass; the family pass is built once per family (every member of one header);
- 29: the time budget covers the matching phase: targets not checked in time are named in an 'incomplete:' first
  line, and progress lines come from every slow phase; a tiny --max-seconds on a larger project gives an incomplete
  answer at once, not a hang;
- 30: --json puts 'incomplete' first and the targets last, and caps each list at 200 entries without --all
  ('not_listed', 'truncated');
- 31: a long class family heading is cut to the class, a count and the first few (--all lists them);
- 32: the cache file is ASCII JSON (a wide character in one name no longer widens the whole text), loads back the
  same, and impact builds no second copy of the names;
- 33: two runs that overlap keep each other's reads in the cache;
- 11: package reads get the first share of the budget before the text search, so a huge data file can never starve
  them; code lines past 1000 per target and file are counted, not kept; a cut text search says that only a larger
  --max-seconds helps.

Usage: python3 -I -B tools/test54_r2c.py <src_tree>
Prints 'ok   <check>' or 'FAIL <check>' per check and 'FAILURES: N' last; exits 1 when anything failed.
"""
import contextlib
import gzip
import importlib.util
import io
import json
import os
import random
import re
import shutil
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
TEMPLATE = os.path.join(FIXTURES, "proj_template")
BASE_COMMIT = "981fb8a"           # 5.4 after review rounds 1 and 2 (r2a, r2b): the answers this round must keep
FAILS = []


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


uak = load("uak_under_test_r2c", UAK)
mk = load("make_impact_fixtures_r2c", os.path.join(HERE, "make_impact_fixtures.py"))
WORK = testpaths.work_dir("test54_r2c_")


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


def cache_path(proj):
    return os.path.join(proj, "AgentKit", ".local", "impact-cache.json.gz")


def project(name):
    """The fixture template plus the impact_proj overlay."""
    root = os.path.join(WORK, name)
    testpaths.copy_fixture(TEMPLATE, root)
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


MEMBERS = ["Health", "MaxHealth", "Armor", "Speed", "Damage", "Ammo", "Mesh", "WeaponClass", "Stamina", "Score",
           "Shield", "JumpHeight", "Inventory", "TeamId", "Mana", "Accuracy", "Recoil", "FireRate", "Ammo_2", "Color"]
VOCAB = (["/Script/CoreUObject", "/Script/Engine", "/Script/UMG", "None", "Object", "Package", "Class",
          "SceneComponent", "StaticMeshComponent", "RootComponent", "BoolProperty", "FloatProperty", "IntProperty",
          "ObjectProperty", "StructProperty", "ArrayProperty", "Default__SceneComponent", "RelativeLocation",
          "RelativeRotation", "Vector", "Rotator", "Transform", "Texture2D", "Material", "MaterialInstanceConstant",
          "HealthBar", "SpeedBoost", "AmmoCount", "BP_敌人", "\U0001f4d8 temperature", "Ennemi_Élite",
          "Ability.Fire.Primary", "Ability.Fire", "GameplayTag", "TagName", "Rifle"]
         + ["Tok%d" % k for k in range(400)])


def generate(root, n=2500, headers=120, seed=7):
    """A generated project over the fixture: n packages (textures, meshes, materials, Blueprints with native
    parents of a few C++ classes, data tables, maps, external actors), C++ class chains and a big MyCharacter.h."""
    rnd = random.Random(seed)
    content = os.path.join(root, "Content")
    counts = {"tex": int(n * .3), "sm": int(n * .15), "mi": int(n * .1), "bp": int(n * .15), "dt": int(n * .01),
              "map": max(6, int(n * .004))}
    counts["ea"] = n - sum(counts.values())

    def put(mpath, data, ext=".uasset"):
        write(os.path.join(content, *mpath.split("/")[2:]) + ext, data)

    def names(own, base, k):
        out = [own] + base + rnd.sample(VOCAB, k) + [own.rsplit("/", 1)[1]]
        seen, uniq = set(), []
        for x in out:
            if x not in seen:
                seen.add(x)
                uniq.append(x)
        return uniq
    mats = ["/Game/Materials/F%02d/MI_Mat%d" % (i // 100, i) for i in range(counts["mi"])]
    bps = ["/Game/Blueprints/F%02d/BP_Thing%d" % (i // 100, i) for i in range(counts["bp"])]
    for i in range(counts["tex"]):
        own = "/Game/Textures/F%02d/T_Tex%d" % (i // 100, i)
        put(own, mk.package(names(own, ["Texture2D", "None"], 6)))
    for i, own in enumerate(mats):
        put(own, mk.package(names(own, ["MaterialInstanceConstant", "/Game/Textures/F00/T_Tex%d" % (i % 100)], 12)))
    for i in range(counts["sm"]):
        own = "/Game/Meshes/F%02d/SM_Mesh%d" % (i // 100, i)
        m = mats[i % len(mats)]
        put(own, mk.package(names(own, ["StaticMesh", m, m.rsplit("/", 1)[1]], 10)))
    gen = headers // 2
    for i, own in enumerate(bps):
        r = i % 10
        native = ("/Script/MyGame.MyCharacter" if r < 3 else "/Script/MyGame.Gen%d" % (i % gen) if r < 5 else
                  "/Script/Engine.Actor" if r < 9 else "/Script/UMG.UserWidget")
        mod, cls = native.rsplit(".", 1)
        extra = rnd.sample(MEMBERS, 3) + rnd.sample(VOCAB, 40)
        if i > 10 and i % 4 == 0:
            p = bps[rnd.randrange(i)]
            extra += [p, p.rsplit("/", 1)[1] + "_C"]
        put(own, mk.blueprint(own, (mod, cls), native, extra=extra))
    for i in range(counts["dt"]):
        own = "/Game/Data/DT_Table%d" % i
        put(own, mk.package(names(own, ["DataTable", "Row%d" % i, "Health", "Rifle"], 10)))
    maps = []
    for i in range(counts["map"]):
        own = "/Game/Maps/Map%d" % i
        maps.append(own)
        extra = []
        for _ in range(40):
            b = bps[rnd.randrange(len(bps))]
            extra += [b, b.rsplit("/", 1)[1] + "_C"]
        put(own, mk.world(own, extra=extra + rnd.sample(VOCAB, 20)), ".umap")
    for i in range(counts["ea"]):
        mp = maps[i % len(maps)]
        own = "/Game/__ExternalActors__/Maps/%s/%d/%02X/A%06d" % (mp.rsplit("/", 1)[1], i % 3, i % 64, i)
        b = bps[rnd.randrange(len(bps))]
        extra = [b, b.rsplit("/", 1)[1] + "_C", mp, "Health" if i % 5 == 0 else "Speed", "MyCharacter"
                 if i % 50 == 0 else "Tok1", "/Script/MyGame" if i % 100 == 0 else "Tok2"]
        put(own, mk.package(names(own, ["/Script/CoreUObject", "/Script/Engine", "None"] + extra, 6)))
    put("/Game/Old/BP_OldThing", mk.redirector("/Game/Old/BP_OldThing", bps[3], bps[3].rsplit("/", 1)[1]))
    put("/Game/Maps/OldRefs", mk.world("/Game/Maps/OldRefs", extra=["/Game/Old/BP_OldThing", "BP_OldThing_C"]),
        ".umap")
    put("/Game/Meshes/M_Rock_1", mk.package(["/Game/Meshes/M_Rock", "Material", "None"]))
    put("/Game/Meshes/SM_Rock", mk.package(["/Game/Meshes/SM_Rock", "/Game/Meshes/M_Rock", "M_Rock", "None"]))
    for i in range(headers):
        modname = "MyGame" if i < gen else "Mod%d" % (i % 5)
        base = "AMyCharacter" if i % 3 == 0 else ("AGen%d" % (i - 1) if i % 3 == 1 else "AActor")
        if i >= gen:
            base = "AActor"
        props = "".join("\tUPROPERTY(EditAnywhere)\n\tfloat %s%d;\n" % (MEMBERS[k % 10], k) for k in range(6))
        write(os.path.join(root, "Source", modname, "Public", "Gen%d.h" % i),
              '#pragma once\n#include "Gen%d.generated.h"\nUCLASS(Blueprintable)\nclass %s_API AGen%d : public %s\n'
              '{\n\tGENERATED_BODY()\npublic:\n%s\tUPROPERTY(EditAnywhere)\n\tfloat Health;\n\tUFUNCTION()\n'
              '\tvoid DoThing();\n};\n' % (i, modname.upper(), i, base, props))
        write(os.path.join(root, "Source", modname, "Private", "Gen%d.cpp" % i),
              '#include "Gen%d.h"\nvoid AGen%d::DoThing() { Health = 1.f; Speed1 = 2.f; }\n' % (i, i))
    for m in set("Mod%d" % (i % 5) for i in range(gen, headers)):
        write(os.path.join(root, "Source", m, m + ".Build.cs"), "public class X : ModuleRules {}\n")
    body = "\tUPROPERTY(Replicated) float Health;\n\tUFUNCTION(Server, Reliable) void ServerFire();\n" + "".join(
        ("\tUPROPERTY(EditAnywhere) float %s;\n" if k % 3 else "\tUFUNCTION(BlueprintCallable) void Set%s();\n") % m
        for k, m in enumerate(MEMBERS[1:]))
    write(os.path.join(root, "Source", "MyGame", "Public", "MyCharacter.h"),
          '#pragma once\n#include "GameFramework/Character.h"\n#include "MyCharacter.generated.h"\nUCLASS()\n'
          'class MYGAME_API AMyCharacter : public ACharacter {\n\tGENERATED_BODY()\n' + body + '};\n')
    write(os.path.join(root, "Config", "DefaultBig.ini"), "[/Script/MyGame.MyCharacter]\n"
          + "".join("Health%d=%d\n" % (k, k) for k in range(300)) + "[CoreRedirects]\n"
          + "".join('+ClassRedirects=(OldName="/Script/MyGame.Old%d",NewName="/Script/MyGame.Gen%d")\n' % (k, k)
                    for k in range(50)))
    return bps


def run(proj, *args, **kw):
    env = dict(os.environ, UAK_PROJECT_DIR=proj)
    t = time.time()
    p = subprocess.run([sys.executable, "-I", "-B", kw.get("uak", UAK), "impact"] + list(args), cwd=proj, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace"), time.time() - t


def run_json(proj, *args, **kw):
    rc, out, err, secs = run(proj, *(list(args) + ["--json"]), **kw)
    try:
        return rc, json.loads(out), err
    except ValueError:
        return rc, {"_raw": out[-1500:], "_err": err[-1500:]}, err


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


WARN_NAME = re.compile(r"packages name \S+ and no redirect line")    # a header's names: the member, not the file


def norm(text):
    return WARN_NAME.sub("packages name X and no redirect line", re.sub(r"; \d+\.\d s\. Hits", "; X s. Hits", text))


def norm_json(data):
    data["coverage"].pop("seconds", None)
    data["coverage"]["line"] = norm(data["coverage"]["line"])
    for t in data.get("targets", []):          # round 3 lists the code lines in label order
        if "code" in t:
            t["code"] = sorted(t["code"], key=lambda c: (c["file"], c["line"], c["label"]))
        if t.get("warnings"):
            t["warnings"] = [norm(w) for w in t["warnings"]]
    return data


FAMILY_LINE = re.compile(r" \(class family: [^\n]*\)$", re.M)


# ------------------------------------------------------------------------------------------------ equivalence
def t_equivalence():
    proj = project("equiv")
    generate(proj)
    # the fixture's [CoreRedirects] line sits in DefaultGame.ini, which round 3 labels the wrong file: move it to
    # DefaultEngine.ini, where both versions count it
    game = os.path.join(proj, "Config", "DefaultGame.ini")
    with open(game) as f:
        lines = f.read().split("\n")
    with open(game, "w") as f:
        f.write("\n".join(x for x in lines if "PropertyRedirects" not in x))
    with open(os.path.join(proj, "Config", "DefaultEngine.ini"), "a") as f:
        f.write("\n[CoreRedirects]\n" + "\n".join(x for x in lines if "PropertyRedirects" in x) + "\n")
    ref = os.path.join(WORK, "uak_base.py")
    p = subprocess.run(["git", "-C", SRC, "show", "%s:content/runtime/uak.py" % BASE_COMMIT],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0:
        testpaths.skip("test54_r2c equivalence: base commit %s is not in git here (needs the kit's git history)" % BASE_COMMIT)
        return proj
    write(ref, p.stdout)
    specs = [["AMyCharacter::Health"], ["AMyCharacter"], ["Health"], ["UUserWidget"], ["BP_Thing5"],
             ["/Game/Blueprints/F00/BP_Thing3"], ["Ability.Fire"], ["Source/MyGame/Public/MyCharacter.h"],
             ["Source/MyGame/Public/Gen3.h"], ["AMyCharacter::Speed"], ["AMyCharacter::Ammo_2"],
             ["AMyCharacter::ServerFire"], ["Content/Maps/Map1.umap"], ["/Game/Meshes/M_Rock_1"], ["Rifle"],
             ["AMyHero"], ["AGen0::Health"],
             ["AMyCharacter::Health", "UUserWidget", "BP_Thing7", "Ability.Fire", "/Game/Blueprints/BP_Hero"],
             ["AMyCharacter::Health", "--under", "/Game/Maps"], ["BP_敌人"], ["None"]]
    rc, data, err = run_json(proj, "Health")                  # the cache, built by the code under test
    check("equivalence: the generated project runs (%s packages)" % data.get("coverage", {}).get("packages"),
          rc == 0 and data["coverage"]["packages"] > 2000, err)
    text_same, family_only, json_same, diffs = 0, 0, 0, []
    for args in specs:
        for extra in ([], ["--all"]):
            a = run(proj, *(args + extra), uak=ref)
            b = run(proj, *(args + extra))
            if a[0] == b[0] and norm(a[1]) == norm(b[1]):
                text_same += 1
            elif not extra and FAMILY_LINE.sub("", norm(a[1])) == FAMILY_LINE.sub("", norm(b[1])):
                family_only += 1
            else:
                diffs.append(("text", args + extra, a[1][-600:], b[1][-600:]))
        a = run_json(proj, *(args + ["--all"]), uak=ref)
        b = run_json(proj, *(args + ["--all"]))
        if a[0] == b[0] and "_raw" not in a[1] and norm_json(a[1]) == norm_json(b[1]):
            json_same += 1
        else:
            diffs.append(("json", args, str(a[1])[:300], str(b[1])[:300]))
    check("equivalence: the same text answers as %s for %d target sets (with and without --all; %d differ only in "
          "a long class family heading)" % (BASE_COMMIT, len(specs), family_only), not diffs, diffs[:2])
    check("equivalence: the same JSON answers (--all) as %s" % BASE_COMMIT, json_same == len(specs), diffs[:2])
    check("equivalence: a long family heading is the only difference without --all", family_only >= 3, family_only)
    # cold runs too: every package read now ('in saved values' hits come only from those)
    same = True
    for args in (["AMyCharacter::Health"], ["Rifle", "Health"], ["Source/MyGame/Public/Gen3.h", "--all"]):
        outs = []
        for uk in (ref, UAK):
            os.remove(cache_path(proj))
            outs.append(norm(run(proj, *args, uak=uk)[1]))
        if FAMILY_LINE.sub("", outs[0]) != FAMILY_LINE.sub("", outs[1]):
            same = False
            diffs.append(("cold", args, outs[0][-500:], outs[1][-500:]))
    check("equivalence: cold runs (all packages read now) give the same answers", same, diffs[-1:])
    return proj


# ------------------------------------------------------------------------------------------------ 27/28/31: scale
def t_scale(proj):
    calls = {"split": 0, "family": 0}
    real_matches = uak.ImpactRun.family_matches

    def counting(self, t):
        before = len(self.family_index)
        got = real_matches(self, t)
        calls["family"] += len(self.family_index) - before
        return got
    real_scan = uak.impact_scan
    scans = []

    def scan(chunks, needles, progress=None):
        scans.append(sum(1 for r in needles.values() if r == "exact"))
        return real_scan(chunks, needles, progress)
    try:
        uak.ImpactRun.family_matches, uak.impact_scan = counting, scan
        with inproc(proj) as (out, err):
            rc = uak.main(["impact", "Source/MyGame/Public/MyCharacter.h", "--json"])
    finally:
        uak.ImpactRun.family_matches, uak.impact_scan = real_matches, real_scan
    data = json.loads(out.getvalue())
    members = [t for t in data["targets"] if t.get("from")]
    check("27: every exact needle (Blueprint children, family classes) is answered in the first scan; later scans "
          "have none", rc == 0 and scans and scans[0] > 50 and not any(scans[1:]), scans[:5])
    check("28: the family pass is built once for all %d targets of one header" % len(members),
          len(members) > 15 and calls["family"] == 1, calls)
    rc, out, err, secs = run(proj, "AMyCharacter::Health")
    head = [x for x in out.split("\n") if x.startswith("  linked assets (confirmed): ")]
    check("31: a long class family heading names the class, a count and the first few", head and re.search(
        r"\(class family: AMyCharacter and \d+ C\+\+ subclasses \(AGen\d+, AGen\d+, AGen\d+, \.\.\.; --all lists "
        r"them\)\)$", head[0]) and len(head[0]) < 200, head)
    rc, out, err, secs = run(proj, "AMyCharacter::Health", "--all")
    head = [x for x in out.split("\n") if x.startswith("  linked assets (confirmed): ")]
    check("31: --all lists the whole family", head and "AGen58" in head[0] and "C++ subclasses" not in head[0],
          head[:1])
    small = project("small")
    rc, out, err, secs = run(small, "AMyCharacter::Health")
    check("31: a short family is shown as before", "(class family: AMyCharacter, AMyHero)" in out, out[:600])


# ------------------------------------------------------------------------------------------------ 29: budget
def t_budget(proj):
    big = project("big")
    generate(big, n=20000, headers=400, seed=11)
    rc, out, err, secs = run(big, "AMyCharacter::Health", "Source/MyGame/Public/MyCharacter.h", "UUserWidget",
                             "--max-seconds", "0.3")
    first = out.split("\n", 1)[0]
    check("29: a tiny --max-seconds on a larger cold project (20,000 packages): an 'incomplete:' first line naming "
          "the time budget, at once (%.1f s)" % secs,
          rc == 0 and first.startswith("incomplete: ") and "time budget" in first and secs < 20, (secs, first))
    rc, out, err, secs = run(big, "AMyCharacter::Health", "Source/MyGame/Public/MyCharacter.h", "UUserWidget",
                             "--max-seconds", "0.3")
    first = out.split("\n", 1)[0]
    check("29: run again: it goes on from the cache, still within the budget (%.1f s)" % secs,
          rc == 0 and first.startswith("incomplete: ") and secs < 20, (secs, first))
    shutil.rmtree(big, ignore_errors=True)
    # matching cut by the budget: slow checks (patched), many targets
    real_confirm = uak.ImpactRun.confirm

    def slow(self, t):
        time.sleep(0.15)
        return real_confirm(self, t)
    old_progress = uak.IMPACT_PROGRESS_SECONDS
    try:
        uak.ImpactRun.confirm = slow
        uak.IMPACT_PROGRESS_SECONDS = 0
        with inproc(proj) as (out, err):
            rc = uak.main(["impact", "Source/MyGame/Public/MyCharacter.h", "--max-seconds", "1.5"])
        with inproc(proj) as (out2, err2):
            rc2 = uak.main(["impact", "Source/MyGame/Public/MyCharacter.h", "--max-seconds", "1.5", "--json"])
    finally:
        uak.ImpactRun.confirm = real_confirm
        uak.IMPACT_PROGRESS_SECONDS = old_progress
    text = out.getvalue()
    first = text.split("\n", 1)[0]
    m = re.match(r"incomplete: (\d+) of (\d+) targets not checked against the packages \(time budget\): give them "
                 r"in a separate call, or raise --max-seconds\. ", first)
    check("29: targets the budget left unchecked: named in the 'incomplete:' first line",
          rc == 0 and m and 0 < int(m.group(1)) < int(m.group(2)), first)
    check("29: an unchecked target's summary says so (never 'none found')",
          "assets not checked (time budget)" in text and text.count("assets not checked") == int(m.group(1) if m else -1),
          text[:1500])
    check("29: the coverage line repeats it", any(x.startswith("incomplete: ") and "not checked against" in x
                                                 and "coverage: " in x for x in text.split("\n")))
    data = json.loads(out2.getvalue())
    unchecked = [t for t in data["targets"] if "assets not checked (time budget)" in t.get("notes", [])]
    check("29: JSON: incomplete is true and unchecked targets carry the note, with no asset lists",
          rc2 == 0 and data["incomplete"] is True and unchecked and all(not t["linked"] and not t["name_only"]
                                                                         for t in unchecked), data.get("coverage"))
    errs = err.getvalue()
    check("29: progress lines from the walk, the exact pass and the target checks",
          all(("uak impact: %s" % w) in errs for w in ("files listed", "package chunks matched",
                                                        "targets checked", "source files read")), errs[:800])
    with inproc(proj) as (out, err):
        rc = uak.main(["impact", "AMyCharacter::Health", "--max-seconds", "0.00001"])
    check("29: one target is always checked (a single-target answer keeps its lists)", rc == 0
          and "assets not checked" not in out.getvalue() and "linked assets (confirmed): " in out.getvalue(),
          out.getvalue()[:600])


# ------------------------------------------------------------------------------------------------ 30: JSON
def t_json(proj):
    rc, data, err = run_json(proj, "Tok1")
    keys = list(data)
    t = data["targets"][0] if data.get("targets") else {}
    check("30: JSON order: ok, incomplete first, the targets last", keys[:2] == ["ok", "incomplete"]
          and keys[-1] == "targets" and keys.index("coverage") < keys.index("targets"), keys)
    check("30: without --all each list stops at 200 entries; 'not_listed' counts the rest and 'truncated' is set",
          len(t.get("name_only", [])) == 200 and t.get("not_listed", {}).get("name_only", 0) > 0
          and data.get("truncated") is True, (len(t.get("name_only", [])), t.get("not_listed"), keys))
    rc, full, err = run_json(proj, "Tok1", "--all")
    ft = full["targets"][0]
    check("30: --all lists every entry (and no not_listed, no truncated)",
          len(ft["name_only"]) == 200 + t.get("not_listed", {}).get("name_only", -1) and "not_listed" not in ft
          and "truncated" not in full, (len(ft["name_only"]), t.get("not_listed")))
    rc, out, err, secs = run(proj, "Tok1", "--json")
    check("30: the head of the JSON output carries the incomplete flag", '"incomplete": false' in out[:60], out[:80])
    rc, data, err = run_json(proj, "Ability.Fire")
    check("30: a short answer has no not_listed and no truncated key", "truncated" not in data
          and "not_listed" not in data["targets"][0], list(data))


# ------------------------------------------------------------------------------------------------ 32: memory
def t_cache_ascii(proj):
    raw = gzip.decompress(open(cache_path(proj), "rb").read())
    check("32: the cache file is ASCII JSON", all(b < 128 for b in raw), raw[:100])
    got, state = uak.impact_cache_load(cache_path(proj))
    wide = [rel for rel, e in got.items() if "\U0001f4d8 temperature" in e[3]]
    check("32: wide names load back as they were", state == "loaded" and wide, state)
    seen = []
    real = uak.impact_chunks

    def chunks(names, size=4 * 1024 * 1024):
        got = real(names, size)
        seen.append(all(c[0][k] is names[c[1] + k] for c in got for k in range(len(c[0]))))
        return got
    try:
        uak.impact_chunks = chunks
        with inproc(proj) as (out, err):
            uak.main(["impact", "Health"])
    finally:
        uak.impact_chunks = real
    check("32: the scan uses the cached names themselves (no joined copy)", seen == [True], seen)


# ------------------------------------------------------------------------------------------------ real packages
def t_real():
    """The same answers as BASE_COMMIT on real editor packages (UE 4.26 to 5.7; data only, nothing there runs)."""
    dl = testpaths.REAL_PACKAGES
    ref = os.path.join(WORK, "uak_base.py")
    if not os.path.isdir(dl) or not os.path.isfile(ref):
        testpaths.skip("test54_r2c real-package comparison: no real packages (set UAK_REAL_PACKAGES) or no base uak from git")
        return
    import glob
    rs = os.path.join(dl, "uasset-rs", "assets")
    targets = ["/Game/SimpleRefs/SimpleRefsSoftRef", "ACharacter", "SimpleRefsGraphRef", "AActor", "DirectCycleA",
               "/Game/IndirectCycle/IndirectCycleB", "APlayerCameraManager", "None", "AMyCharacter::Health"]
    versions = sorted(os.listdir(rs))
    diffs = []
    for ver in versions:
        proj = project("real_" + ver)
        for path in glob.glob(os.path.join(rs, ver, "*", "*.uasset")):
            dst = os.path.join(proj, "Content", os.path.relpath(path, os.path.join(rs, ver)))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(path, dst)
        for path in glob.glob(os.path.join(dl, "uassetapi", "UAssetAPI.Tests", "TestAssets", "TestEditorUE5_7",
                                           "Blueprints", "*.uasset")):
            dst = os.path.join(proj, "Content", "FirstPerson", "Blueprints", os.path.basename(path))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(path, dst)
        run(proj, "Health")
        for extra in ([], ["--all"]):
            a, b = run(proj, *(targets + extra), uak=ref), run(proj, *(targets + extra))
            if a[0] != b[0] or norm(a[1]) != norm(b[1]):
                diffs.append((ver, extra, a[1][-400:], b[1][-400:]))
        a, b = run_json(proj, *(targets + ["--all"]), uak=ref), run_json(proj, *(targets + ["--all"]))
        if "_raw" in a[1] or norm_json(a[1]) != norm_json(b[1]):
            diffs.append((ver, "json", str(a[1])[:300], str(b[1])[:300]))
        shutil.rmtree(proj, ignore_errors=True)
    check("equivalence: real packages (%s): the same text and JSON answers as %s for %d targets in one call"
          % (", ".join(versions), BASE_COMMIT, len(targets)), not diffs and len(versions) >= 9, diffs[:2])


# ------------------------------------------------------------------------------------------------ 33: overlapping runs
def t_overlap():
    proj = project("overlap")
    generate(proj, n=600, headers=20, seed=3)

    def make(*args):
        a = uak.build_parser().parse_args(["impact"] + list(args))
        uak._UPLUGIN_INDEX.clear()
        return uak.ImpactRun(uak.Project(proj), a)

    def upto_cache(r):
        for step in (r.roots, r.walk, r.scope, r.declarations, r.resolve_targets, r.load_cache):
            step()

    def finish(r):                          # the rest of ImpactRun.run up to the cache save
        r.read_packages(r.read_deadline)
        r.search_text()
        r.save_cache()
    old = os.environ.get("UAK_PROJECT_DIR")
    os.environ["UAK_PROJECT_DIR"] = proj
    try:
        a = make("Health", "--under", "/Game/Blueprints")
        b = make("Health", "--under", "/Game/Maps")
        upto_cache(a)
        upto_cache(b)                       # both loaded no cache
        finish(b)                  # b saves first
        finish(a)                  # a saves last: b's reads are kept
        cached = uak.impact_cache_load(cache_path(proj))[0]
        mine = set(pk[0] for pk in a.packages if pk[2].startswith("/Game/Blueprints/"))
        theirs = set(pk[0] for pk in b.packages if pk[2].startswith("/Game/Maps/")
                     or pk[2].startswith("/Game/__ExternalActors__/Maps/"))
        check("33: the run that saves last keeps the other run's reads", mine <= set(cached) and theirs
              <= set(cached) and a.cache_size == len(cached), (len(mine), len(theirs), len(cached)))
        # an entry the other run saved for a file that changed after that run listed it: not taken
        d = make("Health", "--under", "/Game/Meshes")
        os.remove(cache_path(proj))
        upto_cache(d)                      # d lists the mesh as it is now
        mesh = [pk for pk in d.packages if pk[2].startswith("/Game/Meshes/F00/")][0]
        st = os.stat(mesh[1])
        os.utime(mesh[1], ns=(st.st_atime_ns, st.st_mtime_ns + 7 * 10 ** 9))
        e = make("Health", "--under", "/Game/Textures")
        upto_cache(e)                      # e lists it with its new time
        finish(d)                  # d saves the mesh with the time it listed
        finish(e)                  # e merges d's entries, but not that one
        cached = uak.impact_cache_load(cache_path(proj))[0]
        check("33: an entry that no longer matches the saving run's walk is not merged",
              mesh[0] not in cached and any(r.startswith("Content/Meshes/") for r in cached), mesh[0])
    finally:
        if old is None:
            os.environ.pop("UAK_PROJECT_DIR", None)
        else:
            os.environ["UAK_PROJECT_DIR"] = old


# ------------------------------------------------------------------------------------------------ 11: text
def t_text(proj):
    rows = "".join("Row%d,Rifle,%d\n" % (k, k) for k in range(2500))
    write(os.path.join(proj, "Data", "Big.csv"), "Name,Weapon,Damage\n" + rows)
    rc, out, err, secs = run(proj, "Rifle")
    m = re.search(r"code, config, data and notes: (\d+) lines", out)
    check("11: past 1000 lines per target and file, lines are counted and the count stays whole",
          m and int(m.group(1)) >= 2500 and "    ... and 1500 more lines in Data/Big.csv (counted after its first "
          "1000; --all keeps them all)" in out, out[:900])
    rc, data, err = run_json(proj, "Rifle")
    t = data["targets"][0]
    check("11: JSON: code stops at 200 entries, not_listed counts the rest (kept and counted)",
          len(t["code"]) == 200 and t["not_listed"]["code"] == int(m.group(1) if m else 0) - 200, t.get("not_listed"))
    rc, out, err, secs = run(proj, "Rifle", "--all")
    m2 = re.search(r"code, config, data and notes: (\d+) lines", out)
    check("11: --all keeps every line", m2 and m and m2.group(1) == m.group(1) and "more lines in" not in out,
          (m2 and m2.group(1), m and m.group(1)))
    os.remove(os.path.join(proj, "Data", "Big.csv"))
    # a slow text search (patched) on a cold cache: packages are read first, the text search is cut
    real_blocks = uak.ImpactRun.text_blocks

    def slow(self, rel, path):
        time.sleep(0.01)
        return real_blocks(self, rel, path)
    os.remove(cache_path(proj))
    try:
        uak.ImpactRun.text_blocks = slow
        with inproc(proj) as (out, err):
            rc = uak.main(["impact", "Rifle", "--max-seconds", "2", "--json"])
        data = json.loads(out.getvalue())
        with inproc(proj) as (out2, err2):
            rc2 = uak.main(["impact", "Rifle", "--max-seconds", "2"])
    finally:
        uak.ImpactRun.text_blocks = real_blocks
    cov = data["coverage"]
    check("11: a slow text search cannot starve package reads: they get their share first, the text search is cut",
          cov["text_not_searched"] > 0 and cov["read_now"] == cov["packages"] and cov["time_budget"] == 0, cov)
    text = out2.getvalue()
    check("11: with every package cached, a cut text search says only a larger --max-seconds helps",
          "not searched in 2 s: " in text and "only a larger --max-seconds helps" in text
          and "not reached in" not in text, text[-900:])


def main():
    print("uak under test: %s" % UAK)
    t0 = time.time()
    proj = None
    for fn in (t_equivalence, t_real, t_scale, t_budget, t_json, t_cache_ascii, t_overlap, t_text):
        try:
            if fn in (t_equivalence, t_real, t_overlap):
                got = fn()
                proj = got if fn is t_equivalence else proj
            elif proj is None:
                check("%s needs the generated project" % fn.__name__, False)
            else:
                fn(proj)
        except Exception as e:                      # a crash in one group fails it, the others still run
            import traceback
            traceback.print_exc()
            check("%s ran without an exception" % fn.__name__, False, repr(e))
    print("time: %.1f s" % (time.time() - t0))
    if FAILS:
        print("work folder kept: %s" % WORK)
    else:
        shutil.rmtree(WORK, ignore_errors=True)
    print("FAILURES: %d" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
