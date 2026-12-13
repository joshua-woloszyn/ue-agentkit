"""Checks for the 5.4 review fixes in what `uak impact` answers (worktree w3):
- redirect lines: only the old side of a redirect is a 'redirect line' (and silences the warning); a line that names
  the target as the new name, inside a longer path, for another class's member, or as part of another tag is a
  'redirect line (not from it)' and does not;
- --under: a map folder (or a map) includes its __ExternalActors__/__ExternalObjects__; a repeated --under exits 2;
  with --under, packages outside the folder that have no current cache entry make the answer incomplete;
- a partial answer starts with its 'incomplete: ...' line (and the coverage line repeats it); JSON agrees;
- the answer code dedupe leaves the output as it was (compared with the 5.4 base when git has it).

Usage: python3 -I -B tools/test54_w3.py <src_tree>
Prints 'ok   <check>' or 'FAIL <check>' per check and 'FAILURES: N' last; exits 1 when anything failed.
"""
import gzip
import importlib.util
import json
import os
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
BASE_COMMIT = "81c2496"           # 5.4 before the review fixes: the output the dedupe must keep
FAILS = []


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


uak = load("uak_under_test_w3", UAK)
mk = load("make_impact_fixtures_w3", os.path.join(HERE, "make_impact_fixtures.py"))
WORK = testpaths.work_dir("test54_w3_")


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


def run(proj, *args, **kw):
    env = dict(os.environ, UAK_PROJECT_DIR=proj)
    p = subprocess.run([sys.executable, "-I", "-B", kw.get("uak", UAK), "impact"] + list(args), cwd=proj, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def run_json(proj, *args):
    rc, out, err = run(proj, *(list(args) + ["--json"]))
    try:
        return rc, json.loads(out), err
    except ValueError:
        return rc, {"_raw": out, "_err": err}, err


def target(data, k=0):
    return data.get("targets", [{}])[k] if data.get("targets") else {}


def labels(t, key="linked"):
    return dict((x["path"], x.get("label", "")) for x in t.get(key, []))


def codes(t):
    return [(c["label"], c["file"], c["line"]) for c in t.get("code", [])]


INI = "Config/DefaultGame.ini"
ENGINE_INI = "Config/DefaultEngine.ini"
BASE_INI = None


def set_ini(proj, extra_lines, keep_base=True):
    """DefaultEngine.ini: the template's lines plus extra lines under [CoreRedirects] (UE reads redirects from the
    Engine files, not from DefaultGame.ini, which keeps the fixture's Stamina->Health and Shoot->Fire lines)."""
    global BASE_INI
    path = os.path.join(proj, ENGINE_INI)
    if BASE_INI is None:
        with open(path) as f:
            BASE_INI = f.read()
    text = (BASE_INI if keep_base else "") + "\n[CoreRedirects]\n" + "\n".join(extra_lines) + "\n"
    with open(path, "w") as f:
        f.write(text)


# ------------------------------------------------------------------------------------------------ unit: old side
def t_redirect_unit():
    own = uak._impact_redirect_owner
    prop = '+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Stamina",NewName="/Script/MyGame.MyCharacter.Health")'
    check("unit: the new name of a redirect is not its old side", own(prop, "health") == [], own(prop, "health"))
    check("unit: the old member name gives its owner class", own(prop, "stamina") == ["mycharacter"])
    check("unit: a class inside a member path is not the old side", own(prop, "mycharacter") == [])
    cls = '+ClassRedirects=(OldName="/Script/MyGame.MyCharacter",NewName="/Script/MyGame.MyNewCharacter")'
    check("unit: a class redirect's last segment is the old class", own(cls, "mycharacter") == ["mygame"])
    tag = '+GameplayTagRedirects=(OldTagName="Cooldown.Ability.Fire",NewTagName="Cooldown.Ability.Attack")'
    check("unit: a tag that is only a suffix of the old tag is not the old side", own(tag, "ability.fire") == [])
    tag2 = '+GameplayTagRedirects=(OldTagName="Ability.Fire",NewTagName="Ability.Attack")'
    check("unit: a tag redirect from the tag itself", own(tag2, "ability.fire") == [""])
    check("unit: a child tag's redirect is not the parent's", own(
        '+GameplayTagRedirects=(OldTagName="Ability.Fire.Primary",NewTagName="Ability.Attack.Primary")',
        "ability.fire") == [])
    enum = '+EnumRedirects=(OldName="/Script/MyGame.EWeapon",ValueChanges=(("EWeapon::Rifle","EWeapon::Carbine")))'
    check("unit: ValueChanges: the first value of a pair is the old side",
          own(enum, "rifle") == ["eweapon"] and own(enum, "carbine") == [], (own(enum, "rifle"), own(enum, "carbine")))
    pkg = '+PackageRedirects=(OldName="/Game/Old/BP_Old",NewName="/Game/New/BP_New")'
    check("unit: a package redirect from a path (and not from its new path)",
          own(pkg, "/game/old/bp_old") == [""] and own(pkg, "/game/new/bp_new") == [])
    bpcls = '+ClassRedirects=(OldName="/Game/Old/BP_Old.BP_Old_C",NewName="/Game/New/BP_New.BP_New_C")'
    check("unit: a path followed by its object name is the old side", own(bpcls, "/game/old/bp_old") == [""])
    tagged = '+TaggedPropertyRedirects=(ClassName="MyCharacter",OldPropertyName="Health",NewPropertyName="Vitality")'
    check("unit: TaggedPropertyRedirects: the owner comes from ClassName", own(tagged, "health") == ["mycharacter"]
          and own(tagged, "vitality") == [])
    check("unit: a bare old name has no owner", own('+PropertyRedirects=(OldName="Health",NewName="Vitality")',
                                                    "health") == [""])
    check("unit: a name that only ends the same is not the old side",
          own('+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.MaxHealth",NewName="X.Y")', "health") == [])
    old_health = '+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Health",NewName="/Script/MyGame.MyCharacter.V")'
    check("unit: a Class.Member term on the old side gives its class", own(old_health, "mycharacter.health")
          == ["mycharacter"] and own(old_health, "health") == ["mycharacter"])
    check("unit: a bare name is not the old side of a tag redirect ending with it",
          own('+GameplayTagRedirects=(OldTagName="Ability.Fire",NewTagName="Ability.Attack")', "fire") == [])
    lab = uak._impact_code_label
    check("unit: labels", lab(INI, prop, "", "stamina", ".ini", {}) == "redirect line"
          and lab(INI, prop, "", "health", ".ini", {}) == "redirect line (not from it)"
          and "redirect line (not from it)" in uak.IMPACT_CODE_LABELS)


# ------------------------------------------------------------------------------------------------ redirect labels
def t_redirect_answers():
    proj = project("redir")
    rc, data, err = run_json(proj, "AMyCharacter::Health")
    t = target(data)
    check("fixture as shipped: the Stamina->Health line is 'redirect line (not from it)' for Health",
          ("redirect line (not from it)", INI, 5) in codes(t) and not any(c[0] == "redirect line" for c in codes(t)),
          codes(t))
    check("fixture as shipped: Health is only the new name, so the CoreRedirects warning is printed",
          len(t.get("warnings", [])) == 1 and "no redirect line has it as the old name" in t["warnings"][0]
          and "[CoreRedirects]" in t["warnings"][0], t.get("warnings"))
    rc, out, err = run(proj, "AMyCharacter::Health")
    check("text: the label and the warning print", "    redirect line (not from it): Config/DefaultGame.ini:5: "
          "+PropertyRedirects=" in out and "  warning: packages name AMyCharacter::Health and no redirect line has it "
          "as the old name" in out, out)

    set_ini(proj, ['+PropertyRedirects=(OldName="/Script/MyGame.MyCharacter.Health",'
                   'NewName="/Script/MyGame.MyCharacter.Vitality")'])
    rc, data, err = run_json(proj, "AMyCharacter::Health")
    t = target(data)
    check("old side: a redirect from MyCharacter.Health is a 'redirect line' and silences the warning",
          any(c[0] == "redirect line" for c in codes(t)) and not t["warnings"], (codes(t), t.get("warnings")))
    rc, data, err = run_json(proj, "Health")
    check("old side: the bare name Health (one declaring class) agrees", not target(data)["warnings"]
          and any(c[0] == "redirect line" for c in codes(target(data))), codes(target(data)))

    set_ini(proj, ['+PropertyRedirects=(OldName="/Script/MyGame.Pickup.Health",NewName="/Script/MyGame.Pickup.Vitality")'])
    rc, data, err = run_json(proj, "AMyCharacter::Health")
    t = target(data)
    check("other class: a redirect from Pickup.Health is no redirect for AMyCharacter::Health",
          not any(c[0] == "redirect line" for c in codes(t)) and len(t["warnings"]) == 1, (codes(t), t["warnings"]))
    rc, data, err = run_json(proj, "Health")
    check("other class: the bare name Health (declared only in MyCharacter) agrees",
          len(target(data)["warnings"]) == 1, codes(target(data)))

    set_ini(proj, ['+PropertyRedirects=(OldName="/Script/MyGame.MyHero.Health",NewName="/Script/MyGame.MyHero.Vitality")'])
    rc, data, err = run_json(proj, "AMyCharacter::Health")
    check("family: a redirect owned only by the subclass MyHero does not count for AMyCharacter::Health",
          ("redirect line (subclass only: UE does not apply it to the class itself)", ENGINE_INI, 8)
          in codes(target(data)) and len(target(data)["warnings"]) == 1, codes(target(data)))

    set_ini(proj, ['+TaggedPropertyRedirects=(ClassName="MyCharacter",OldPropertyName="Health",'
                   'NewPropertyName="Vitality")'])
    rc, data, err = run_json(proj, "AMyCharacter::Health")
    check("TaggedPropertyRedirects with ClassName=MyCharacter counts", not target(data)["warnings"],
          codes(target(data)))
    set_ini(proj, ['+TaggedPropertyRedirects=(ClassName="Pickup",OldPropertyName="Health",NewPropertyName="Vitality")'])
    rc, data, err = run_json(proj, "AMyCharacter::Health")
    check("TaggedPropertyRedirects with another ClassName does not count", len(target(data)["warnings"]) == 1,
          codes(target(data)))

    # a long line (over the 160 characters the answer keeps), new name first: the owner is read from the whole line
    long_mod = "MyGame"
    newp = "/Script/%s.MyCharacter.%s" % (long_mod, "AVeryLongReplacementPropertyNameForTheHealthValue" * 2)
    set_ini(proj, ['+PropertyRedirects=(NewName="%s",OldName="/Script/MyGame.MyCharacter.Health")' % newp])
    rc, data, err = run_json(proj, "AMyCharacter::Health")
    t = target(data)
    red = [c for c in t["code"] if c["label"] == "redirect line"]
    check("long line: a redirect whose old side is past 160 characters still counts",
          red and red[0]["text"].endswith("...") and not t["warnings"], (codes(t), t["warnings"]))

    # a class: a member path that only contains the class is not a redirect from the class
    set_ini(proj, [], keep_base=True)
    rc, data, err = run_json(proj, "AMyCharacter")
    t = target(data)
    check("class: a member redirect naming MyCharacter.Stamina is not a redirect from the class (warning stays)",
          not any(c[0] == "redirect line" for c in codes(t)) and len(t["warnings"]) == 1, (codes(t), t["warnings"]))
    set_ini(proj, ['+ClassRedirects=(OldName="/Script/MyGame.MyCharacter",NewName="/Script/MyGame.MyNewCharacter")'])
    rc, data, err = run_json(proj, "AMyCharacter")
    t = target(data)
    check("class: a class redirect from MyCharacter counts", any(c[0] == "redirect line" for c in codes(t))
          and not t["warnings"], (codes(t), t["warnings"]))

    # tags
    set_ini(proj, ['+GameplayTagRedirects=(OldTagName="Cooldown.Ability.Fire",NewTagName="Cooldown.Ability.Attack")'])
    rc, data, err = run_json(proj, "Ability.Fire")
    t = target(data)
    check("tag: the Shoot->Fire line (Fire is the new name) and a Cooldown.Ability.Fire line do not count",
          not any(c[0] == "redirect line" for c in codes(t)) and len(t["warnings"]) == 1
          and "GameplayTagRedirects" in t["warnings"][0], (codes(t), t["warnings"]))
    set_ini(proj, ['[/Script/Engine.Engine]',
                   '+GameplayTagRedirects=(OldTagName="Ability.Fire",NewTagName="Ability.Attack")',
                   '+GameplayTagRedirects=(OldTagName="Ability.Fire.Primary",NewTagName="Ability.Attack.Primary")'])
    rc, data, err = run_json(proj, "Ability.Fire")
    t = target(data)
    check("tag: a redirect from Ability.Fire (and one per child tag packages name) counts",
          any(c[0] == "redirect line" for c in codes(t)) and not t["warnings"], (codes(t), t["warnings"]))
    rc, data, err = run_json(proj, "Ability.Shoot")
    t = target(data)
    check("tag: the old tag (Ability.Shoot) lists the shipped line, which sits in DefaultGame.ini, as the wrong file",
          ("redirect line (wrong file: UE does not read it)", INI, 9) in codes(t), codes(t))


# ------------------------------------------------------------------------------------------------ --under
def cache_path(proj):
    return os.path.join(proj, "AgentKit", ".local", "impact-cache.json.gz")


def t_under():
    proj = project("under")
    rc, data, err = run_json(proj, "AMyCharacter::Health")            # fills the cache
    full = labels(target(data))
    rc, data, err = run_json(proj, "AMyCharacter::Health", "BP_HeroChild", "--under", "/Game/Maps")
    t0, t1 = target(data, 0), target(data, 1)
    ext0 = [x for x in t0["linked"] if "__ExternalActors__" in x["path"]]
    ext1 = [x for x in t1["linked"] if "__ExternalActors__" in x["path"]]
    check("--under /Game/Maps includes the map's external actors (instance of BP_HeroChild that sets Health)",
          len(ext0) == 1 and ext0[0].get("map") == "/Game/Maps/Arena" and "names Health" in ext0[0]["label"]
          and len(ext1) == 1 and data["coverage"]["packages"] == 3, (t0["linked"], t1["linked"], data["coverage"]))
    check("--under with a warm cache: complete, nothing outside unknown",
          not data["incomplete"] and data["coverage"]["outside_not_cached"] == 0, data["coverage"])
    rc, data, err = run_json(proj, "AMyCharacter::Health", "--under", "/Game/Maps/Arena")
    check("--under a map path: the map and its external actors",
          data["coverage"]["packages"] == 2 and set(labels(target(data))) == {
              "/Game/Maps/Arena", "/Game/__ExternalActors__/Maps/Arena/0/AB/KD8RF2VZ1M0Q"}, (data["coverage"],
                                                                                            labels(target(data))))
    check("--under: the same rows as the full run for that map", all(full.get(k) == v for k, v in
                                                                     labels(target(data)).items()), (full, data))
    rc, out, err = run(proj, "Health", "--under", "/Game/Blueprints", "--under", "/Game/Maps")
    check("--under given twice exits 2 and says one folder per run", rc == 2 and "--under" in err
          and "one folder per run" in err and out == "", (rc, out, err))
    rc, out, err = run(proj, "Health", "--under", "/Game/Maps", "--help")
    check("help: --under says one folder per run and that a map folder includes its external actors",
          rc == 0 and "one folder per run" in out and "__ExternalActors__" in out, out[-600:])

    # cold cache: Blueprint children outside the folder are unknown, so the answer is incomplete and says why
    os.remove(cache_path(proj))
    rc, data, err = run_json(proj, "AMyCharacter::Health", "--under", "/Game/Maps")
    check("cold cache + --under: incomplete, 7 packages outside (maps and external actors do not count)",
          data["incomplete"] and data["coverage"]["outside_not_cached"] == 7
          and "incomplete: 7 packages outside /Game/Maps are not in the cache" in data["coverage"]["line"],
          data["coverage"])
    os.remove(cache_path(proj))
    rc, out, err = run(proj, "AMyCharacter::Health", "--under", "/Game/Maps")
    first = out.split("\n", 1)[0]
    check("cold cache + --under: the first line says so and what to do",
          first.startswith("incomplete: 7 packages outside /Game/Maps") and "run once without --under" in first
          and "Blueprint children" in first, first)
    rc, data, err = run_json(proj, "Ability.Fire", "--under", "/Game/Maps")
    check("--under with no class target: packages outside do not make it incomplete",
          not data["incomplete"] and data["coverage"]["outside_not_cached"] == 0, data["coverage"])
    rc, data, err = run_json(proj, "AMyCharacter::Health")              # full run: fills the cache
    bp = os.path.join(proj, "Content", "Blueprints", "BP_Hero.uasset")
    st = os.stat(bp)
    os.utime(bp, ns=(st.st_atime_ns, st.st_mtime_ns + 5 * 10 ** 9))    # as if it was just saved
    rc, data, err = run_json(proj, "AMyCharacter::Health", "--under", "/Game/Maps")
    check("a Blueprint outside the folder saved since the cache read it: incomplete (1 package)",
          data["incomplete"] and data["coverage"]["outside_not_cached"] == 1
          and "incomplete: 1 package outside /Game/Maps is not in the cache" in data["coverage"]["line"],
          data["coverage"])


# ------------------------------------------------------------------------------------------------ incomplete first
def t_incomplete_first():
    proj = project("partial")
    rc, out, err = run(proj, "AMyCharacter::Health", "--max-seconds", "0.00001")
    lines = out.rstrip("\n").split("\n")
    cov = [x for x in lines if "coverage: " in x]
    check("partial: the first line starts with 'incomplete:' and names the time budget",
          rc == 0 and lines[0].startswith("incomplete: ") and "time budget" in lines[0]
          and "Partial answer" in lines[0], lines[:3])
    check("partial: the coverage line still starts with the same 'incomplete:' sentences",
          len(cov) == 1 and cov[0].startswith("incomplete: ") and lines[0].startswith(cov[0].split("coverage: ")[0]),
          (lines[0], cov))
    check("partial: the targets come after the first line", len(lines) > 1 and lines[1].startswith("Target "),
          lines[:3])
    rc, data, err = run_json(proj, "AMyCharacter::Health", "--max-seconds", "0.00001")
    check("partial: JSON incomplete agrees with the text", data.get("incomplete") is True
          and data["coverage"]["line"].startswith("incomplete: "), data.get("coverage"))
    rc, out, err = run(proj, "AMyCharacter::Health")
    rc2, out2, err2 = run(proj, "AMyCharacter::Health")
    check("complete: the answer starts with 'Target' and has no 'incomplete:'",
          out2.startswith("Target ") and "incomplete:" not in out2, out2[:300])


# ------------------------------------------------------------------------------------------------ dedupe: same output
def t_dedupe():
    run_ = uak.ImpactRun.__new__(uak.ImpactRun)
    run_.packages = [(None, None, p, 0, 0, False) for p in (
        "/Game/X", "/Game/A/X", "/Game/A/B/C/X", "/Feat/X", "/Feat/A/X", "/Game/__ExternalActors__/Maps/A/0/X")]
    run_.not_read = list(range(len(run_.packages)))

    def old(indices):
        groups = {}
        for i in indices:
            parts = run_.packages[i][2].split("/")
            key = "/".join(parts[:3]) if len(parts) > 3 else "/".join(parts[:-1])
            groups[key] = groups.get(key, 0) + 1
        return sorted(groups.items(), key=lambda kv: (-kv[1], kv[0]))
    check("dedupe: not_reached groups like before", run_.not_reached() == old(run_.not_read), run_.not_reached())

    proj = project("dedupe")
    for k in range(14):
        write(os.path.join(proj, "Content/Env/A%d/SM_Rock%d.uasset" % (k % 3, k)),
              mk.package(["/Game/Env/A%d/SM_Rock%d" % (k % 3, k), "None", "StaticMesh", "Rock"],
                         saved=mk.fstring("Pebble")))
    write(os.path.join(proj, "Config/DefaultRocks.ini"),
          "[/Script/MyGame.Rocks]\n" + "".join("Rock%d=Rock\n" % k for k in range(13)))
    names = ["/Game/Data/DA_Uses", "None"] + ["/Game/Env/U%d" % k for k in range(45)]
    write(os.path.join(proj, "Content/Data/DA_Uses.uasset"), mk.package(names))
    ref = os.path.join(WORK, "uak_base.py")
    p = subprocess.run(["git", "-C", SRC, "show", "%s:content/runtime/uak.py" % BASE_COMMIT],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    rc, out, err = run(proj, "Rock", "Pebble", "Content/Data/DA_Uses.uasset")
    check("caps: '... N more' lines for code (per label), name matches, saved values and uses",
          re.search(r"\n    \.\.\. 3 more [a-z ]+ lines \(--all shows them\)\n", out) and out.count("    ... 4 more (--all shows them)")
          == 2 and "    ... 5 more (--all shows them)" in out, out)
    if p.returncode != 0:
        testpaths.skip("test54_w3 output comparison: base commit %s is not in git here (needs the kit's git history)" % BASE_COMMIT)
        return
    write(ref, p.stdout)

    def fresh(*args, **kw):                        # every run reads every package (saved values need that)
        if os.path.exists(cache_path(proj)):
            os.remove(cache_path(proj))
        return run(proj, *args, **kw)

    def same(*args):
        a = fresh(*args)[1]
        b = fresh(*args, uak=ref)[1]
        strip = lambda s: re.sub(r"; \d+\.\d s\. Hits", "; X s. Hits", s)
        return strip(a) == strip(b), (a, b)
    for args in (("Rock",), ("Rock", "--all"), ("Pebble",), ("Content/Data/DA_Uses.uasset",),
                 ("Content/Data/DA_Uses.uasset", "--all"), ("/Game/Blueprints/BP_Hero",), ("Rifle",),
                 ("Source/MyGame/Public/MyHero.h",)):
        ok, detail = same(*args)
        check("dedupe: same text answer as 5.4 base for %s" % " ".join(args), ok, detail)
    a = json.loads(fresh("Pebble", "Rock", "--json")[1])
    b = json.loads(fresh("Pebble", "Rock", "--json", uak=ref)[1])
    for d in (a, b):
        d["coverage"].pop("seconds", None)
        d["coverage"]["line"] = re.sub(r"; \d+\.\d s\.", "; X s.", d["coverage"]["line"])
    extra = set(a["coverage"]) - set(b["coverage"])
    a["coverage"].pop("outside_not_cached", None)
    check("dedupe: same JSON answer as 5.4 base (plus coverage.outside_not_cached)", a == b
          and extra == {"outside_not_cached"}, (extra, a, b))
    rc, out, err = fresh("Rock", "--max-seconds", "0.00001")
    rc, out2, err = fresh("Rock", "--max-seconds", "0.00001", uak=ref)
    strip = lambda s: re.sub(r"\d+\.\d s\.", "X s.", s)
    check("partial: the only change is the first line (the rest as in 5.4 base)",
          strip("\n".join(out.split("\n")[1:])) == strip(out2) and out.startswith("incomplete: "), (out, out2))


def main():
    print("uak under test: %s" % UAK)
    t0 = time.time()
    for fn in (t_redirect_unit, t_redirect_answers, t_under, t_incomplete_first, t_dedupe):
        try:
            fn()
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
