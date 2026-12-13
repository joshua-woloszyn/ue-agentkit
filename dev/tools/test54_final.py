"""Checks of the last 5.4 follow-ups: the cache lock (runs at once keep each other's reads, a stale lock is taken over),
a target cut by the time budget keeps its redirect-line labels, and the text-budget hint after a run that read packages.

Usage: python3 -I -B tools/test54_final.py <src_tree>; prints 'ok'/'FAIL' per check and 'FAILURES: N' last.
"""
import contextlib
import gzip
import importlib.util
import io
import json
import os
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
FAILS = []


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mk = load("make_impact_fixtures_final", os.path.join(HERE, "make_impact_fixtures.py"))
WORK = testpaths.work_dir("impact_final_")


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond or not detail else "\n     " + str(detail)[:1500]))
    if not cond:
        FAILS.append(name)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)


def project(name):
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


def cache_entries(proj):
    with gzip.open(os.path.join(proj, "AgentKit", ".local", "impact-cache.json.gz"), "rb") as f:
        return json.loads(f.read().decode("utf-8"))["packages"]


def run(proj, *args):
    env = dict(os.environ, UAK_PROJECT_DIR=proj)
    p = subprocess.run([sys.executable, "-I", "-B", UAK, "impact"] + list(args), cwd=proj, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    return p.returncode, p.stdout, p.stderr


def t_concurrent():
    proj = project("conc")
    folders = ["A", "B", "C", "D"]
    for f in folders:
        for k in range(400):
            own = "/Game/%s/BP_%s%03d" % (f, f, k)
            write(os.path.join(proj, "Content", f, "BP_%s%03d.uasset" % (f, k)),
                  mk.blueprint(own, ("/Script/MyGame", "MyCharacter"), "/Script/MyGame.MyCharacter",
                               extra=("Health",)))
    env = dict(os.environ, UAK_PROJECT_DIR=proj)
    lost = 0
    for trial in range(3):
        cp = os.path.join(proj, "AgentKit", ".local", "impact-cache.json.gz")
        if os.path.exists(cp):
            os.remove(cp)
        procs = [subprocess.Popen([sys.executable, "-I", "-B", UAK, "impact", "Health", "--under", "/Game/" + f],
                                  cwd=proj, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                 for f in folders]
        for p in procs:
            p.wait()
        got = cache_entries(proj)
        for f in folders:
            n = sum(1 for k in got if k.startswith("Content/%s/" % f))
            if n != 400:
                lost += 1
    check("four runs at once (one per --under folder) keep every run's reads, 3 trials", lost == 0, lost)
    check("no lock file is left behind", not os.path.exists(os.path.join(proj, "AgentKit", ".local",
                                                                          "impact-cache.json.gz.lock")))


def t_lock_new_folder():
    """The first save in a project whose AgentKit/.local/ does not exist yet (a teammate's fresh sync in shared mode,
    or runs started before setup made it) takes the lock too: 5.4-5.6 could not create the lock file there, so runs
    at once saved without it and one run's reads could be lost (test54_final's four-runs check failed now and then)."""
    uak = load("uak_lock_check", UAK)
    folder = os.path.join(WORK, "lock_new", "AgentKit", ".local")
    lock = os.path.join(folder, "impact-cache.json.gz.lock")
    got = uak._impact_lock(lock, wait=0.5)
    check("the cache lock is taken in an AgentKit/.local/ that does not exist yet", got and os.path.isfile(lock),
          (got, os.path.isdir(folder)))


def t_stale_lock():
    proj = project("stale")
    lock = os.path.join(proj, "AgentKit", ".local", "impact-cache.json.gz.lock")
    write(lock, "")
    old = time.time() - 120
    os.utime(lock, (old, old))
    t0 = time.time()
    rc, out, err = run(proj, "Rifle")
    check("a stale lock (a run that died) is taken over at once and the cache is saved",
          rc == 0 and time.time() - t0 < 8 and "(built now)" in out and not os.path.exists(lock), (rc, out[-400:]))
    write(lock, "")                                   # a fresh lock held by "another run" that never ends
    cp = os.path.join(proj, "AgentKit", ".local", "impact-cache.json.gz")
    os.remove(cp)
    uak = load("uak_final_lock", UAK)
    t0 = time.time()
    got = uak._impact_lock(lock, wait=0.3)
    check("a live lock is waited for, then the save goes ahead without it", got is False and time.time() - t0 >= 0.3)
    os.remove(lock)


def t_unchecked_redirect():
    proj = project("unchecked")
    with open(os.path.join(proj, "Config", "DefaultGame.ini"), "a") as f:
        f.write('\n[CoreRedirects]\n+PropertyRedirects=(OldName="/Script/MyGame.Pickup.Health",'
                'NewName="/Script/MyGame.Pickup.HitPoints")\n')
    uak = load("uak_final_unchecked", UAK)
    real_confirm = uak.ImpactRun.confirm

    def slow_confirm(self, t):
        time.sleep(1.3)
        return real_confirm(self, t)
    uak.ImpactRun.confirm = slow_confirm
    os.environ["UAK_PROJECT_DIR"] = proj
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try:
            uak.main(["impact", "BP_Hero", "AMyCharacter::Health", "--max-seconds", "1"])
        except SystemExit:
            pass
    text = out.getvalue()
    part = text.split("Target Health", 1)[-1]
    check("a target cut by the time budget is said to be unchecked", "not checked" in text, text[:600])
    check("its redirect line for another class still reads (not from it)",
          "redirect line (not from it): Config/DefaultGame.ini" in part
          and "redirect line: Config/DefaultGame.ini" not in part, part[:900])


def t_text_hint():
    uak = load("uak_final_hint", UAK)
    src = open(UAK, encoding="utf-8").read()
    check("text-budget hint: re-run advice after a run that read packages",
          "the packages read now are cached, so the text" in src and "so only a" in src)


t_lock_new_folder()
t_concurrent()
t_stale_lock()
t_unchecked_redirect()
t_text_hint()
if FAILS:
    print("work folder kept: %s" % WORK)
else:
    shutil.rmtree(WORK, ignore_errors=True)
print("FAILURES: %d" % len(FAILS))
sys.exit(1 if FAILS else 0)
