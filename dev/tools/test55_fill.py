"""Checks of 5.5 `uak impact --fill`: filling the impact map (the package cache) ahead of time, in one command.

Covers: fill from empty, then a lookup reads nothing; a second fill reads nothing; changed, new and deleted packages;
--rebuild (and a cut rebuild continued without it); --under; --json; usage errors and no project; a time budget cut
on a few thousand packages and the next run going on; a run killed after a periodic save keeps what it saved;
progress lines; busy packages; --dry-run; no project file changed; a stale lock; a lookup running at the same time.

Usage: python3 -I -B tools/test55_fill.py <src_tree>; prints 'ok'/'FAIL' per check and 'FAILURES: N' last.
"""
import gzip
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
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
FAILS = []
CACHE_REL = os.path.join("AgentKit", ".local", "impact-cache.json.gz")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mk = load("make_impact_fixtures_fill", os.path.join(HERE, "make_impact_fixtures.py"))
WORK = testpaths.work_dir("test55_fill_")


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond or not detail else "\n     " + str(detail)[:1500]))
    if not cond:
        FAILS.append(name)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)


def project(name, extra=0):
    """The template with the impact_proj overlay (10 packages), plus `extra` generated Blueprints under /Game/Gen."""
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
    for k in range(extra):
        own = "/Game/Gen/F%02d/BP_Gen%04d" % (k // 250, k)
        write(os.path.join(root, "Content", "Gen", "F%02d" % (k // 250), "BP_Gen%04d.uasset" % k),
              mk.blueprint(own, ("/Script/MyGame", "MyCharacter"), "/Script/MyGame.MyCharacter",
                           extra=("Health", "Gen%d" % k)))
    return root


def cache_path(proj):
    return os.path.join(proj, CACHE_REL)


def cache_entries(proj):
    with gzip.open(cache_path(proj), "rb") as f:
        return json.loads(f.read().decode("utf-8"))["packages"]


def run(proj, *args):
    env = dict(os.environ, UAK_PROJECT_DIR=proj)
    p = subprocess.run([sys.executable, "-I", "-B", UAK, "impact"] + list(args), cwd=proj, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    return p.returncode, p.stdout, p.stderr


# A run of uak with test settings: slower package reads, shorter save and progress intervals, chosen busy files.
PATCHED = r"""
import importlib.util, os, sys, time
spec = importlib.util.spec_from_file_location("uak", sys.argv[1]); m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
slow = float(os.environ.get("T55_SLOW", "0"))
busy = [x for x in os.environ.get("T55_BUSY", "").split("|") if x]
if os.environ.get("T55_SAVE"):
    m.IMPACT_FILL_SAVE_SECONDS = float(os.environ["T55_SAVE"])
if os.environ.get("T55_PROGRESS"):
    m.IMPACT_PROGRESS_SECONDS = float(os.environ["T55_PROGRESS"])
real = m._impact_read_package
def read(path, own):
    if slow:
        time.sleep(slow)
    if any(path.replace("\\", "/").endswith(b) for b in busy):
        return "busy", "", "", b"", (0, 0)
    return real(path, own)
m._impact_read_package = read
sys.exit(m.main(sys.argv[2:]))
"""


def patched_cmd(proj, args, **kw):
    env = dict(os.environ, UAK_PROJECT_DIR=proj)
    for key, value in kw.items():
        env["T55_" + key.upper()] = str(value)
    return [sys.executable, "-I", "-B", "-c", PATCHED, UAK, "impact"] + list(args), env


def run_patched(proj, *args, **kw):
    cmd, env = patched_cmd(proj, args, **kw)
    p = subprocess.run(cmd, cwd=proj, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    return p.returncode, p.stdout, p.stderr


def tree_digest(proj):
    """md5 of every file outside AgentKit/.local."""
    out = {}
    local = os.path.join(proj, "AgentKit", ".local")
    for dirpath, dirs, files in os.walk(proj):
        if os.path.abspath(dirpath).startswith(os.path.abspath(local)):
            continue
        for f in files:
            path = os.path.join(dirpath, f)
            with open(path, "rb") as fh:
                out[os.path.relpath(path, proj)] = hashlib.md5(fh.read()).hexdigest()
    return out


COMPLETE_RX = re.compile(r"^impact map complete: (\d+) packages? \((\d+) read now, (\d+) from the cache\)\. "
                         r"Cache: AgentKit/\.local/impact-cache\.json\.gz, [\d.]+ (?:MB|KB)\.$")
LEFT_RX = re.compile(r"^impact map: (\d+) of (\d+) packages current; (\d+) left \(time budget\)\. "
                     r"Run the same command again to continue\.$")


def first(out):
    return out.splitlines()[0] if out.strip() else ""


# ------------------------------------------------------------------------------------------------ basics
def t_basics():
    proj = project("basic")
    before = tree_digest(proj)
    rc, out, err = run(proj, "--fill")
    m = COMPLETE_RX.match(first(out))
    check("fill from empty: complete, every package read now", rc == 0 and m is not None
          and m.groups() == ("10", "10", "0"), (rc, out, err))
    check("fill from empty: the cache holds every package", len(cache_entries(proj)) == 10)
    check("fill: the opening stderr line says what is to read",
          "uak impact --fill: 10 packages, 0 current, 10 to read (time budget 480 s)" in err
          and "impact map" not in err, err)
    rc, out, err = run(proj, "AMyCharacter::Health")
    check("after a fill a lookup reads no package", rc == 0 and "(10 from the cache, 0 read now)" in out
          and "cache: AgentKit/.local/impact-cache.json.gz, 10 packages (unchanged)" in out, out[-800:])
    mtime = os.stat(cache_path(proj)).st_mtime_ns
    time.sleep(0.05)
    rc, out, err = run(proj, "--fill")
    m = COMPLETE_RX.match(first(out))
    check("a second fill reads nothing and leaves the cache file as it was",
          rc == 0 and m is not None and m.groups() == ("10", "0", "10")
          and os.stat(cache_path(proj)).st_mtime_ns == mtime, (out, err))

    # changed, new and deleted packages
    time.sleep(0.02)
    with open(os.path.join(proj, "Content", "Data", "DT_Weapons.uasset"), "ab") as f:
        f.write(b"x")
    shutil.copy2(os.path.join(proj, "Content", "Meshes", "SM_Box.uasset"),
                 os.path.join(proj, "Content", "Meshes", "SM_Box2.uasset"))
    os.remove(os.path.join(proj, "Content", "Maps", "OldArena.umap"))
    rc, out, err = run(proj, "--fill")
    m = COMPLETE_RX.match(first(out))
    got = cache_entries(proj)
    check("changed and new packages are read, the rest come from the cache",
          rc == 0 and m is not None and m.groups() == ("10", "2", "8"), out)
    check("the deleted package leaves the cache, the new one is in it",
          "Content/Maps/OldArena.umap" not in got and "Content/Meshes/SM_Box2.uasset" in got and len(got) == 10,
          sorted(got))
    size = os.path.getsize(os.path.join(proj, "Content", "Data", "DT_Weapons.uasset"))
    check("the changed package's entry has its new size", got["Content/Data/DT_Weapons.uasset"][0] == size)

    # --rebuild
    rc, out, err = run(proj, "--fill", "--rebuild")
    m = COMPLETE_RX.match(first(out))
    check("--rebuild reads every package again", rc == 0 and m is not None and m.groups() == ("10", "10", "0"), out)
    check("after --rebuild every package is in the cache", len(cache_entries(proj)) == 10)

    # --json
    rc, out, err = run(proj, "--fill", "--json")
    try:
        d = json.loads(out)
    except ValueError:
        d = {}
    check("--json: the same facts", rc == 0 and d.get("ok") is True and d.get("complete") is True
          and d.get("packages") == 10 and d.get("current") == 10 and d.get("read_now") == 0
          and d.get("from_cache") == 10 and d.get("left") == 0 and d.get("busy") == 0
          and d.get("cache", {}).get("path") == "AgentKit/.local/impact-cache.json.gz"
          and d.get("cache", {}).get("packages") == 10 and d.get("cache", {}).get("bytes", 0) > 0
          and COMPLETE_RX.match(d.get("line", "")) is not None and d.get("notes") == [], out[:1500])

    # --dry-run reads and saves nothing
    os.remove(cache_path(proj))
    rc, out, err = run(proj, "--fill", "--dry-run")
    check("--dry-run: says what is to read, reads and saves nothing",
          rc == 0 and first(out) == "impact map: 0 of 10 packages current; 10 to read (--dry-run: nothing read or "
                                    "saved)." and not os.path.exists(cache_path(proj)), (out, err))

    after = tree_digest(proj)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    expected = ["Content/Data/DT_Weapons.uasset", "Content/Maps/OldArena.umap", "Content/Meshes/SM_Box2.uasset"]
    check("fill changes no project file (only the cache under AgentKit/.local)",
          changed == [os.path.join(*e.split("/")) for e in expected], changed)
    check("no lock file is left behind", not os.path.exists(cache_path(proj) + ".lock"))


# ------------------------------------------------------------------------------------------------ --under
def t_under():
    proj = project("under")
    rc, out, err = run(proj, "--fill", "--under", "/Game/Maps")
    m = re.match(r"^impact map complete: 3 packages under /Game/Maps \(3 read now, 0 from the cache\)\.", first(out))
    got = cache_entries(proj)
    check("--under fills only that folder (a map folder with its external actors)",
          rc == 0 and m is not None and len(got) == 3
          and all(k.startswith(("Content/Maps/", "Content/__ExternalActors__/Maps/")) for k in got), (out, sorted(got)))
    rc, out, err = run(proj, "--fill")
    m = COMPLETE_RX.match(first(out))
    check("a fill without --under then reads only the rest", rc == 0 and m is not None
          and m.groups() == ("10", "7", "3"), out)


# ------------------------------------------------------------------------------------------------ usage
def t_usage():
    proj = project("usage")
    for args, what in ((["--fill", "AMyCharacter::Health"], "a TARGET with --fill"),
                       (["--rebuild", "Health"], "--rebuild without --fill"),
                       (["--rebuild"], "--rebuild alone"),
                       ([], "no TARGET and no --fill"),
                       (["--fill", "--max-seconds", "0"], "--fill --max-seconds 0"),
                       (["--fill", "--under", "/Game/NoSuchFolder"], "--fill --under a missing folder")):
        rc, out, err = run(proj, *args)
        check("usage error, exit 2: %s" % what, rc == 2 and "uak: error:" in err, (rc, out, err))
    rc, out, err = run(proj, "--fill", "Health", "--json")
    try:
        d = json.loads(out)
    except ValueError:
        d = {}
    check("usage error with --json: ok false, exit_code 2", rc == 2 and d.get("ok") is False
          and d.get("exit_code") == 2, out)
    empty = os.path.join(WORK, "no_project")
    os.makedirs(empty)
    rc, out, err = run(empty, "--fill")
    check("no project: exit 3", rc == 3, (rc, err))
    check("nothing was written by the usage errors", not os.path.exists(cache_path(proj)))
    uak = load("uak_fill_defaults", UAK)
    fill = uak.ImpactRun(uak.Project(proj), uak.build_parser().parse_args(["impact", "--fill"]))
    look = uak.ImpactRun(uak.Project(proj), uak.build_parser().parse_args(["impact", "Health"]))
    own = uak.ImpactRun(uak.Project(proj), uak.build_parser().parse_args(["impact", "--fill", "--max-seconds", "30"]))
    check("default budget: 480 s for --fill, 45 s for a lookup; --max-seconds overrides",
          fill.max_seconds == 480 and look.max_seconds == 45 and own.max_seconds == 30)


# ------------------------------------------------------------------------------------------------ budget and kill
def t_budget():
    proj = project("budget", extra=3000)
    total = 3010
    rc, out, err = run_patched(proj, "--fill", "--max-seconds", "2", slow=0.002)
    m = LEFT_RX.match(first(out))
    k1 = int(m.group(1)) if m else -1
    got = cache_entries(proj) if os.path.exists(cache_path(proj)) else {}
    check("a tiny budget on 3010 packages: 'Run the same command again to continue', exit 0",
          rc == 0 and m is not None and int(m.group(2)) == total and 0 < k1 < total
          and int(m.group(3)) == total - k1, (rc, out, err[-600:]))
    check("what it read is saved", len(got) == k1, (len(got), k1))
    rc, out, err = run_patched(proj, "--fill", "--max-seconds", "2", "--json", slow=0.002)
    try:
        d = json.loads(out)
    except ValueError:
        d = {}
    check("the next run goes on where the last stopped (--json: complete false, left, from_cache)",
          rc == 0 and d.get("complete") is False and d.get("from_cache") == k1 and d.get("read_now", 0) > 0
          and d.get("left") == total - k1 - d.get("read_now", 0)
          and "Run the same command again to continue." in d.get("line", ""), out[:800])
    runs = 0
    while runs < 40:
        runs += 1
        rc, out, err = run(proj, "--fill", "--max-seconds", "1")
        if COMPLETE_RX.match(first(out)) or rc != 0:
            break
    check("repeating it completes the map (%d more runs)" % runs, rc == 0 and COMPLETE_RX.match(first(out))
          is not None and len(cache_entries(proj)) == total, (rc, out))
    rc, out, err = run(proj, "Health", "--max-seconds", "60")
    check("then a lookup reads no package", "(%d from the cache, 0 read now)" % total in out, out[-600:])

    # nothing read at all: the listing took the whole budget, and a re-run would not help
    os.remove(cache_path(proj))
    rc, out, err = run(proj, "--fill", "--max-seconds", "0.000001")
    check("a budget the listing uses up: says to raise --max-seconds, not to run the same command again",
          rc == 0 and "went to listing the files and loading the map. Raise --max-seconds" in first(out)
          and "Run the same command again" not in out, out)


def t_kill():
    proj = project("kill", extra=3000)
    cmd, env = patched_cmd(proj, ["--fill"], slow=0.004, save=0.5, progress=0.3)
    p = subprocess.Popen(cmd, cwd=proj, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    end = time.time() + 30
    while time.time() < end and not os.path.exists(cache_path(proj)) and p.poll() is None:
        time.sleep(0.05)
    time.sleep(0.3)
    alive = p.poll() is None
    p.send_signal(signal.SIGKILL)
    out, err = p.communicate()
    err = err.decode("utf-8", "replace")
    try:
        got = cache_entries(proj)
    except Exception as e:     # noqa: BLE001
        got = {}
        err += " cache unreadable: %r" % e
    check("a fill killed (SIGKILL) after a periodic save keeps what that save held",
          alive and 0 < len(got) < 3010, (alive, len(got), err[-600:]))
    check("progress lines on stderr: 'uak impact --fill: N of M packages read' (only the answer starts 'impact map')",
          re.search(r"uak impact --fill: \d+ of 3010 packages read \(\d+ s\)", err) is not None, err[-600:])
    lock = cache_path(proj) + ".lock"
    if os.path.exists(lock):          # killed during a save: make the lock stale, as an hour later
        old = time.time() - 120
        os.utime(lock, (old, old))
    rc, out, err = run(proj, "--fill", "--json")
    try:
        d = json.loads(out)
    except ValueError:
        d = {}
    check("the next fill takes the saved entries from the cache and reads only the rest",
          rc == 0 and d.get("complete") is True and d.get("from_cache") == len(got)
          and d.get("read_now") == 3010 - len(got), (len(got), out[:600]))


def t_rebuild_cut():
    proj = project("rebuild", extra=3000)
    rc, out, err = run(proj, "--fill")
    check("rebuild setup: a full map", COMPLETE_RX.match(first(out)) is not None, out)
    rc, out, err = run_patched(proj, "--fill", "--rebuild", "--max-seconds", "2", slow=0.002, save=0.5)
    m = re.match(r"^impact map: (\d+) of 3010 packages current; (\d+) left \(time budget\)\. Run the same command "
                 r"without --rebuild to continue \(with --rebuild it starts over\)\.$", first(out))
    got = cache_entries(proj)
    check("a rebuild cut by its budget says to continue without --rebuild",
          rc == 0 and m is not None, (out, err[-400:]))
    check("its cache holds only what it read again (the old entries are replaced)",
          m is not None and len(got) == int(m.group(1)), (len(got), out))
    rc, out, err = run(proj, "--fill", "--json")
    try:
        d = json.loads(out)
    except ValueError:
        d = {}
    check("continued without --rebuild, it reads only the rest",
          rc == 0 and d.get("complete") is True and d.get("from_cache") == len(got)
          and d.get("read_now") == 3010 - len(got), out[:600])

    # another run's save of the old entries does not bring them back into a rebuild
    uak = load("uak_fill_merge", UAK)
    old_env = os.environ.get("UAK_PROJECT_DIR")
    os.environ["UAK_PROJECT_DIR"] = proj
    try:
        full = cache_entries(proj)
        r = uak.ImpactRun(uak.Project(proj), uak.build_parser().parse_args(["impact", "--fill", "--rebuild"]))
        r.roots()
        r.walk()
        r.scope()
        r.targets = []
        r.load_cache(True)
        # read five packages again, then "another run" saves the full old map, then the rebuild saves
        five = r.todo[:5]
        for job, result in uak._impact_read_many(five, time.time() + 60):
            i = job[0]
            r.reached.add(i)
            r.read_now.add(i)
            pk = r.packages[i]
            r.new_cache[pk[0]] = [pk[3], pk[4], result[0], result[1].lower(), result[2], 0]
            r.cache_changed = True
        time.sleep(0.02)
        uak.impact_cache_save(r.cache_path, full)
        r.write_cache(r.not_reread())
        got = cache_entries(proj)
    finally:
        if old_env is None:
            os.environ.pop("UAK_PROJECT_DIR", None)
        else:
            os.environ["UAK_PROJECT_DIR"] = old_env
    check("a rebuild's save does not take back another run's entries for packages it has not read again",
          len(got) == 5 and set(got) == set(r.packages[j[0]][0] for j in five), len(got))


# ------------------------------------------------------------------------------------------------ busy, lock, overlap
def t_busy():
    proj = project("busy")
    rc, out, err = run_patched(proj, "--fill", busy="Content/Meshes/SM_Box.uasset")
    lines = out.splitlines()
    check("a busy package: not complete, says so and what happens to it",
          rc == 0 and lines and lines[0] == "impact map: 9 of 10 packages current; the rest cannot be read now "
                                            "(below)." and any(l.startswith("1 busy") and "tries them again" in l
                                                               for l in lines[1:]), out)
    rc, out, err = run(proj, "--fill")
    m = COMPLETE_RX.match(first(out))
    check("the next fill reads the package that was busy", rc == 0 and m is not None
          and m.groups() == ("10", "1", "9"), out)
    write(os.path.join(proj, "Content", "Lfs", "T_Pointer.uasset"), mk.LFS_POINTER)
    rc, out, err = run(proj, "--fill")
    check("a not-a-package file is in the map and named on a line of its own",
          COMPLETE_RX.match(first(out)) is not None and "1 not a package (LFS pointer or empty file)" in out, out)


def t_stale_lock():
    proj = project("stale")
    lock = cache_path(proj) + ".lock"
    write(lock, "")
    old = time.time() - 120
    os.utime(lock, (old, old))
    t0 = time.time()
    rc, out, err = run(proj, "--fill")
    check("a stale lock (a run that died) is taken over and the map is saved",
          rc == 0 and COMPLETE_RX.match(first(out)) is not None and time.time() - t0 < 8
          and not os.path.exists(lock) and len(cache_entries(proj)) == 10, (rc, out))


def t_folders_and_temps():
    proj = project("folders")
    run(proj, "--fill")
    os.makedirs(os.path.join(proj, "Source", "Vendor", "Locked"))
    os.makedirs(os.path.join(proj, "Content", "Locked"))
    script = r"""
import os, sys, importlib.util
real = os.scandir
def scandir(path="."):
    p = str(path).replace("\\", "/")
    if any(p.endswith(x) for x in sys.argv[2].split(",")):
        raise PermissionError(13, "Permission denied")
    return real(path)
os.scandir = scandir
spec = importlib.util.spec_from_file_location("uak", sys.argv[1]); m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
sys.exit(m.main(sys.argv[3:]))
"""
    env = dict(os.environ, UAK_PROJECT_DIR=proj)

    def blocked_run(blocked, *args):
        p = subprocess.run([sys.executable, "-I", "-B", "-c", script, UAK, blocked, "impact"] + list(args), cwd=proj,
                           env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        return p.returncode, p.stdout, p.stderr
    rc, out, err = blocked_run("Source/Vendor/Locked", "--fill")
    check("folders: a folder outside Content that cannot be listed does not keep the map from complete",
          rc == 0 and first(out).startswith("impact map complete"), (rc, out, err[-400:]))
    rc, out, err = blocked_run("Content/Locked", "--fill", "--under", "/Game/Blueprints")
    check("folders: a Content folder outside --under does not keep that folder's fill from complete",
          rc == 0 and first(out).startswith("impact map complete"), (rc, out, err[-400:]))
    rc, out, err = blocked_run("Content/Locked,Source/Vendor/Locked", "--fill")
    check("folders: a Content folder that cannot be listed keeps it incomplete and is named (not the Source one)",
          rc == 0 and not first(out).startswith("impact map complete") and "Content/Locked" in out
          and "Source/Vendor" not in out, (rc, out, err[-400:]))
    local = os.path.join(proj, "AgentKit", ".local")
    old = os.path.join(local, "impact-cache.json.gz.tmp999999")
    fresh = os.path.join(local, "impact-cache.json.gz.tmp999998")
    for path in (old, fresh):
        write(path, b"partial")
    stamp = time.time() - 3600
    os.utime(old, (stamp, stamp))
    dt = os.path.join(proj, "Content", "Data", "DT_Weapons.uasset")
    with open(dt, "rb") as f:
        data = f.read()
    write(dt, data + b"x")
    rc, out, err = run(proj, "--fill")
    check("temps: a save removes a temp file left by a killed run, and keeps a recent one",
          rc == 0 and not os.path.exists(old) and os.path.exists(fresh), (os.listdir(local), out))

def t_overlap():
    proj = project("overlap", extra=2000)
    cmd, env = patched_cmd(proj, ["--fill", "--under", "/Game/Gen"], slow=0.002, save=0.5)
    p = subprocess.Popen(cmd, cwd=proj, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         universal_newlines=True)
    time.sleep(1.0)
    rc2, out2, err2 = run(proj, "Health", "--under", "/Game/Maps", "--max-seconds", "60")
    fill_running = p.poll() is None
    out1, err1 = p.communicate()
    got = cache_entries(proj)
    check("a lookup during a fill (another folder) runs and answers", rc2 == 0 and fill_running
          and "(0 from the cache, 3 read now)" in out2, (fill_running, out2[-600:]))
    check("the fill finishes complete while the lookup ran", p.returncode == 0
          and re.match(r"^impact map complete: 2000 packages under /Game/Gen \(2000 read now, 0 from the cache\)",
                       first(out1)) is not None, (out1, err1[-400:]))
    check("both runs' reads are kept (lock and merge): the fill's 2000 and the lookup's 3",
          len(got) == 2003 and sum(1 for k in got if k.startswith("Content/Gen/")) == 2000, len(got))
    check("no lock file is left behind", not os.path.exists(cache_path(proj) + ".lock"))
    rc, out, err = run(proj, "--fill")
    check("a fill after both reads only the 7 packages neither read", COMPLETE_RX.match(first(out)) is not None
          and "(7 read now, 2003 from the cache)" in first(out), out)


t_basics()
t_under()
t_usage()
t_budget()
t_kill()
t_rebuild_cut()
t_busy()
t_stale_lock()
t_overlap()
t_folders_and_temps()
if FAILS:
    print("work folder kept: %s" % WORK)
else:
    shutil.rmtree(WORK, ignore_errors=True)
print("FAILURES: %d" % len(FAILS))
sys.exit(1 if FAILS else 0)
