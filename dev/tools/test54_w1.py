"""Checks for the 5.4 review fixes in the package reader and the cache (worktree w1):
- the Windows reader setup (CreateFileW through ctypes) is race-free with 4 reader threads and ctypes not yet imported;
- a 4.26 Blueprint whose native parent sits more than 256 KB before the header end (large Find-in-Blueprints data) still
  gets it, and maps do not pay for that search;
- impact_cache_load closes the cache file before it decompresses and parses it;
- a Blueprint read as 'unparsed' still gets its native parent, and one without it marks the answer incomplete.

Usage: python3 -I -B tools/test54_w1.py <src_tree>
Prints 'ok   <check>' or 'FAIL <check>' per check and 'FAILURES: N' last; exits 1 when anything failed.
Real packages from UAK_REAL_PACKAGES are read as data only (nothing there is executed); SKIP lines without it.
"""
import gzip
import importlib.util
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile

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


uak = load("uak_under_test_w1", UAK)
mk = load("make_impact_fixtures_w1", os.path.join(HERE, "make_impact_fixtures.py"))
WORK = testpaths.work_dir("test54_w1_")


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


def i32(b, p):
    return struct.unpack_from("<i", b, p)[0]


# ------------------------------------------------------------------------------------------------ Windows setup race
CHILD = r'''
import importlib.abc, importlib.machinery, importlib.util, json, os, sys, threading, time, types
uak_path, pkg_dir, mode = sys.argv[1:4]
spec = importlib.util.spec_from_file_location("uak_win_sim", uak_path)
uak = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uak)
out = {"preloaded": "ctypes" in sys.modules}

# fake Windows pieces: msvcrt.open_osfhandle and kernel32 through ctypes.WinDLL, put into the real ctypes when it is
# first imported (so the import itself, which lets other threads run, happens as it does on Windows)
ms = types.ModuleType("msvcrt")
ms.open_osfhandle = lambda handle, flags: handle - 100000
sys.modules["msvcrt"] = ms


class Fn(object):
    def __init__(self, f):
        self.f = f

    def __call__(self, *a):
        return self.f(*a)


def create(p, *a):
    if p.startswith("\\\\?\\"):            # uak's long-path prefix (paths of 240 characters or more): Windows drops it
        p = p[4:]
    try:
        return os.open(p, os.O_RDONLY) + 100000
    except OSError:
        return -1


class WinDLL(object):
    def __init__(self, name, use_last_error=False):
        self.CreateFileW = Fn(create)
        self.CloseHandle = Fn(lambda h: os.close(h - 100000))


imported_on_main = []


class Hook(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name != "ctypes":
            return None
        sys.meta_path.remove(self)
        sp = importlib.machinery.PathFinder.find_spec(name, path)
        orig = sp.loader.exec_module

        def ex(m):
            imported_on_main.append(threading.current_thread() is threading.main_thread())
            orig(m)
            m.WinDLL = WinDLL
            m.get_last_error = lambda: 0
        sp.loader.exec_module = ex
        return sp


sys.meta_path.insert(0, Hook())
uak.IS_WINDOWS = True
uak.IMPACT_THREADS = 4
jobs = [(k, os.path.join(pkg_dir, f), "/Game/W/" + f[:-7]) for k, f in enumerate(sorted(os.listdir(pkg_dir)))]
if mode == "pool":
    hows = {}
    for job, res in uak._impact_read_many(jobs, time.time() + 60):
        hows[res[0]] = hows.get(res[0], 0) + 1
    out["hows"] = hows
else:                       # four threads ask for the setup at the same moment
    barrier = threading.Barrier(4)
    got = []

    def work():
        barrier.wait()
        try:
            api = uak._impact_win_api()
            got.append(len(api))
        except Exception as e:
            got.append(repr(e))
    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    out["got"] = got
out["win"] = len(uak._IMPACT_WIN)
out["imported_on_main"] = imported_on_main
out["main_read"] = uak._impact_read_package(jobs[0][1], jobs[0][2])[0]
print(json.dumps(out))
'''


def t_windows_race():
    pkg_dir = os.path.join(WORK, "winrace", "pkgs")
    for k in range(48):
        write(os.path.join(pkg_dir, "P%02d.uasset" % k), mk.package(["/Game/W/P%02d" % k, "None", "Thing%d" % k]))
    child = os.path.join(WORK, "winrace", "child.py")
    write(child, CHILD)
    runs = []
    for mode in ("pool", "pool", "pool", "direct", "direct"):
        p = subprocess.run([sys.executable, "-I", "-B", child, UAK, pkg_dir, mode], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE)
        try:
            runs.append((mode, json.loads(p.stdout.decode("utf-8").strip().splitlines()[-1])))
        except (ValueError, IndexError):
            runs.append((mode, {"error": p.stderr.decode("utf-8", "replace")[-1200:]}))
    if any(r.get("preloaded") for _, r in runs):
        note("ctypes was already imported after loading uak.py: the race window is not simulated")
    pool = [r for m, r in runs if m == "pool"]
    direct = [r for m, r in runs if m == "direct"]
    check("windows race: 4 reader threads, ctypes not yet imported: no package reads as busy (3 fresh processes)",
          all(r.get("hows") == {"names": 48} and not r.get("preloaded") for r in pool), pool)
    check("windows race: the setup holds exactly five values after the threaded read",
          all(r.get("win") == 5 for r in pool), [r.get("win") for r in pool])
    check("windows race: the setup runs on the main thread before the reader threads start",
          all(r.get("imported_on_main") == [True] for r in pool), [r.get("imported_on_main") for r in pool])
    check("windows race: a later main-thread read still opens (the content-target 'uses' read)",
          all(r.get("main_read") == "names" for r in pool + direct), [r.get("main_read") for r in pool + direct])
    check("windows race: four threads asking for the setup at once all get the same five values",
          all(r.get("got") == [5, 5, 5, 5] and r.get("win") == 5 for r in direct), direct)


# ------------------------------------------------------------------------------------------------ 4.26 native parent
FIB_CHAR = "Ă"           # the 4.26 Find-in-Blueprints data holds characters above 0x7F: stored as UTF-16


def bp426(own, native, fib_chars, names_extra=(), ext_class=True):
    """A 4.26-layout Blueprint header whose registry tags hold NativeParentClass once, followed by FiBData of
    fib_chars UTF-16 characters (as 4.26 writes them), then the header ends."""
    stem = own.rsplit("/", 1)[1]
    names = [own, "/Script/CoreUObject", "/Script/Engine", "/Script/MyGame", "Blueprint", "BlueprintGeneratedClass",
             "Class", "Default__%s_C" % stem, "MyCharacter", "None", "Object", "Package", "ParentClass", stem,
             "SKEL_%s_C" % stem] + ([stem + "_C"] if ext_class else []) + list(names_extra)
    b = mk.package(names, layout="4.26")
    size_at = 4 + 12 + 4 + 4 + 20 * 3          # tag, legacy/UE3/UE4, licensee, custom version count and entries
    header = i32(b, size_at)
    assert uak._impact_summary(b)[3] == header
    value = "Class'%s'" % native
    tags = (struct.pack("<i", 5) + mk.fstring("ParentClass") + mk.fstring(value)
            + mk.fstring("NativeParentClass") + mk.fstring(value) + mk.fstring("IsDataOnly") + mk.fstring("False")
            + mk.fstring("FiBData") + mk.fstring(FIB_CHAR * fib_chars)
            + mk.fstring("NativeComponents") + mk.fstring("1"))
    head = bytearray(b[:header] + tags + b"\0" * 64)
    struct.pack_into("<i", head, size_at, len(head))
    return bytes(head) + b"\0" * 512


class Counting(object):
    """A file wrapper that counts the bytes read through it."""
    total = 0

    def __init__(self, f):
        self.f = f

    def read(self, n=-1):
        data = self.f.read(n)
        Counting.total += len(data)
        return data

    def seek(self, *a):
        return self.f.seek(*a)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.f.close()


def read_counted(path, own):
    real = uak._impact_open
    Counting.total = 0
    uak._impact_open = lambda p: Counting(real(p))
    try:
        result = uak._impact_read_package(path, own)
    finally:
        uak._impact_open = real
    return result, Counting.total


def t_native_426():
    d = os.path.join(WORK, "n426")
    want = "/Script/MyGame.MyCharacter"
    for fib, label in ((5000, "small FiB data (header 10 KB)"), (100000, "FiB data 200 KB (tag inside the last 256 KB)"),
                       (140000, "FiB data 280 KB (tag past the last 256 KB)"),
                       (1000000, "FiB data 2 MB (tag far past the last 256 KB)")):
        path = os.path.join(d, "BP_Big%d.uasset" % fib)
        write(path, bp426("/Game/Big/BP_Big%d" % fib, want, fib))
        how, text, native, low, span = uak._impact_read_package(path, "/Game/Big/BP_Big%d" % fib)
        check("4.26 native parent: found with %s" % label, how == "names" and native == want, (how, native))
    # a map with the same bytes (maps define <Map>_C for the level Blueprint) does not get the wide search
    path = os.path.join(d, "BP_Big140000.umap")
    write(path, bp426("/Game/Big/BP_Big140000", want, 140000))
    (how, text, native, low, span), nread = read_counted(path, "/Game/Big/BP_Big140000")
    check("4.26 native parent: a map is not searched past the header tail (no Blueprint asset there)",
          how == "names" and native == "" and nread <= uak.IMPACT_FIRST_READ + uak.IMPACT_TAIL_READ
          + uak.IMPACT_TAIL_MAX, (how, native, nread))
    # a package that only uses a Blueprint class (no <name>_C of its own) is not searched past the tail either
    path = os.path.join(d, "DA_UsesBP.uasset")
    write(path, bp426("/Game/Big/DA_UsesBP", want, 140000, ext_class=False))
    (how, text, native, low, span), nread = read_counted(path, "/Game/Big/DA_UsesBP")
    check("4.26 native parent: a package without its own generated class is not searched past the tail",
          native == "" and nread <= uak.IMPACT_FIRST_READ + uak.IMPACT_TAIL_READ + uak.IMPACT_TAIL_MAX,
          (native, nread))
    path = os.path.join(d, "BP_Big140000.uasset")
    (how, text, native, low, span), nread = read_counted(path, "/Game/Big/BP_Big140000")
    check("4.26 native parent: the wide search is one read from the end of the name table",
          native == want and nread <= uak.IMPACT_FIRST_READ + uak.IMPACT_TAIL_READ + uak.IMPACT_TAIL_MAX
          + 140000 * 2 + 4096, nread)
    check("cache: the reader version changed, so caches holding the old empty native parents are rebuilt",
          uak.IMPACT_READER_VERSION >= 2, uak.IMPACT_READER_VERSION)
    # the real 4.26 Blueprint with its FiBData made longer (data only: the downloaded file is read, never run)
    real = os.path.join(DL, "uasset-rs", "assets", "UE426", "SimpleRefs", "SimpleRefsRoot.uasset")
    if not os.path.isfile(real):
        testpaths.skip("test54_w1 real 4.26 check: %s is missing (set UAK_REAL_PACKAGES)" % real)
        return
    with open(real, "rb") as f:
        b = bytearray(f.read())
    header = uak._impact_summary(bytes(b))[3]
    count = i32(b, 20)
    size_at = 24 + 20 * count
    key = b.find(b"FiBData\x00")
    at = key + len(b"FiBData\x00")
    n = i32(b, at)
    ok = i32(b, size_at) == header and key != -1 and n < 0 and b.count(b"NativeParentClass\x00") == 1
    if not ok:
        check("real 4.26: SimpleRefsRoot has the expected layout (one NativeParentClass before UTF-16 FiBData)",
              False, (header, key, n))
        return
    end = at + 4 - 2 * n
    old_chars = -n - 1
    add = 150000 - old_chars
    body = b[at + 4:end - 2]
    longer = body + (body[:2] * add)
    new = b[:at] + struct.pack("<i", -(len(longer) // 2 + 1)) + longer + b"\0\0" + b[end:]
    new = bytearray(new)
    struct.pack_into("<i", new, size_at, header + 2 * add)
    path = os.path.join(d, "SimpleRefsRoot.uasset")
    write(path, bytes(new))
    how, text, native, low, span = uak._impact_read_package(path, "/Game/SimpleRefs/SimpleRefsRoot")
    check("real 4.26: SimpleRefsRoot with 150k characters of FiBData (header %d KB) keeps its native parent" % (
        (header + 2 * add) // 1024), how == "names" and native == "/Script/CoreUObject.Object", (how, native))


# ------------------------------------------------------------------------------------------------ cache load
def open_fds_on(path):
    real = os.path.realpath(path)
    n = 0
    for fd in os.listdir("/proc/self/fd"):
        try:
            if os.readlink(os.path.join("/proc/self/fd", fd)) == real:
                n += 1
        except OSError:
            pass
    return n


def t_cache_load():
    d = os.path.join(WORK, "cache")
    path = os.path.join(d, "impact-cache.json.gz")
    packages = {"Content/A.uasset": [10, 20, "names", "/game/a\nnone", "", 0],
                "Content/B.uasset": [11, 21, "names", "/game/b\nnone\nbp_b_c", "/Script/MyGame.MyCharacter", 0]}
    check("cache: missing file loads as 'none'", uak.impact_cache_load(path) == ({}, "none"))
    uak.impact_cache_save(path, packages)
    if not os.path.isdir("/proc/self/fd"):
        testpaths.skip("test54_w1 open-file check: /proc/self/fd is missing (Linux only)")
    else:
        seen = []
        real_json = uak.json

        class Shim(object):
            def __getattr__(self, name):
                return getattr(real_json, name)

            def loads(self, s, *a, **k):
                seen.append(open_fds_on(path))
                return real_json.loads(s, *a, **k)
        uak.json = Shim()
        try:
            got, state = uak.impact_cache_load(path)
        finally:
            uak.json = real_json
        check("cache load: the file is closed before the cache is parsed (a save elsewhere is not blocked)",
              seen == [0] and state == "loaded" and got == packages, (seen, state))
    got, state = uak.impact_cache_load(path)
    check("cache load: a saved cache loads back unchanged", state == "loaded" and got == packages, state)
    with open(path, "rb") as f:
        whole = f.read()
    for label, data in (("truncated gzip", whole[:len(whole) // 2]), ("not gzip", b"not a cache"),
                        ("gzip but not JSON", gzip.compress(b"{not json"))):
        write(path, data)
        check("cache load: %s is 'damaged'" % label, uak.impact_cache_load(path) == ({}, "damaged"))


# ------------------------------------------------------------------------------------------------ unparsed Blueprints
def t_unparsed_reader():
    d = os.path.join(WORK, "unparsed")
    want = "/Script/MyGame.MyCharacter"
    path = os.path.join(d, "BP_OddChild.uasset")
    write(path, mk.blueprint("/Game/Odd/BP_OddChild", ("/Script/MyGame", "MyCharacter"), want, legacy=-13))
    how, text, native, low, span = uak._impact_read_package(path, "/Game/Odd/BP_OddChild")
    check("unparsed: a Blueprint in an unrecognised layout still gets its native parent", how == "unparsed"
          and native == want, (how, native))
    path = os.path.join(d, "NotBP.uasset")
    write(path, mk.package(["/Game/Odd/NotBP", "None", "StaticMesh"], native=want, legacy=-13))
    how, text, native, low, span = uak._impact_read_package(path, "/Game/Odd/NotBP")
    check("unparsed: no native parent for a package that is not a Blueprint", how == "unparsed" and native == "",
          (how, native))
    path = os.path.join(d, "Odd.umap")
    write(path, mk.blueprint("/Game/Odd/Odd", ("/Script/MyGame", "MyCharacter"), want, legacy=-13))
    check("unparsed: no native parent for a map", uak._impact_read_package(path, "/Game/Odd/Odd")[2] == "")
    pk_bp = ("Content/Odd/BP_X.uasset", "", "/Game/Odd/BP_X", 1, 1, False)
    entry = [1, 1, "unparsed", "/game/odd/bp_x\nblueprintgeneratedclass\nbp_x_c\nnone", "", 0]
    check("unparsed count: an unparsed Blueprint without a native parent is counted",
          uak._impact_unparsed_blueprint(pk_bp, entry))
    check("unparsed count: not counted with a native parent, as a map, when parsed, or without its own _C",
          not uak._impact_unparsed_blueprint(pk_bp, entry[:4] + [want, 0])
          and not uak._impact_unparsed_blueprint(pk_bp[:5] + (True,), entry)
          and not uak._impact_unparsed_blueprint(pk_bp, [1, 1, "names"] + entry[3:])
          and not uak._impact_unparsed_blueprint(pk_bp, entry[:3] + ["/game/odd/bp_x\nblueprintgeneratedclass\nbp_y_c",
                                                                     "", 0])
          and not uak._impact_unparsed_blueprint(pk_bp, None))


# ------------------------------------------------------------------------------------------------ project runs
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


def run_json(proj, *args):
    env = dict(os.environ, UAK_PROJECT_DIR=proj)
    p = subprocess.run([sys.executable, "-I", "-B", UAK, "impact"] + list(args) + ["--json"], cwd=proj, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        return p.returncode, json.loads(p.stdout.decode("utf-8", "replace"))
    except ValueError:
        return p.returncode, {"_raw": p.stdout.decode("utf-8", "replace")[-1500:],
                              "_err": p.stderr.decode("utf-8", "replace")[-1500:]}


def linked(data, index=0):
    try:
        return dict((x["path"], x.get("label", "")) for x in data["targets"][index]["linked"])
    except (KeyError, IndexError, TypeError):
        return {"_data": data}


def t_project():
    proj = project("proj")
    want = "/Script/MyGame.MyCharacter"
    write(os.path.join(proj, "Content", "Big", "BP_Big.uasset"), bp426("/Game/Big/BP_Big", want, 140000))
    write(os.path.join(proj, "Content", "Big", "BigArena.umap"),
          mk.world("/Game/Big/BigArena", extra=["/Game/Big/BP_Big", "BP_Big_C"], layout="4.26"))
    write(os.path.join(proj, "Content", "Odd", "BP_OddChild.uasset"),
          mk.blueprint("/Game/Odd/BP_OddChild", ("/Script/MyGame", "MyCharacter"), want, legacy=-13))
    rc, data = run_json(proj, "AMyCharacter::Health")
    got = linked(data)
    check("project: a 4.26 Blueprint child with 280 KB of FiB data is listed as inheriting the member",
          got.get("/Game/Big/BP_Big", "").startswith("inherits it"), got)
    check("project: its placed instance in a 4.26 map is confirmed",
          got.get("/Game/Big/BigArena", "").startswith("instance of BP_Big"), got)
    check("project: an unparsed Blueprint child is listed as inheriting the member",
          got.get("/Game/Odd/BP_OddChild", "").startswith("inherits it"), got)
    line = data.get("coverage", {}).get("line", "")
    check("project: unparsed Blueprints whose native parent was found do not mark the answer incomplete",
          "native parent" not in line and data.get("incomplete") is False, line)
    rc, again = run_json(proj, "AMyCharacter::Health")
    check("project: the second run (from the cache) gives the same links",
          linked(again) == got and again["coverage"]["from_cache"] == again["coverage"]["packages"],
          (linked(again), again.get("coverage")))
    # an unparsed Blueprint whose native parent is not found: the answer says it may miss Blueprint children
    write(os.path.join(proj, "Content", "Odd", "BP_OddNoParent.uasset"),
          mk.blueprint("/Game/Odd/BP_OddNoParent", ("/Script/MyGame", "MyCharacter"), None, legacy=-13))
    rc, data = run_json(proj, "AMyCharacter::Health")
    line = data.get("coverage", {}).get("line", "")
    check("project: an unparsed Blueprint without a native parent marks the answer incomplete (line and JSON)",
          "incomplete: 1 unparsed Blueprint with no native parent found" in line and data.get("incomplete") is True,
          line)
    rc, again = run_json(proj, "AMyCharacter::Health")
    check("project: the incomplete mark stays when the package comes from the cache",
          "incomplete: 1 unparsed Blueprint" in again.get("coverage", {}).get("line", "")
          and again["coverage"]["read_now"] == 0, again.get("coverage"))


def main():
    print("uak under test: %s" % UAK)
    for fn in (t_windows_race, t_native_426, t_cache_load, t_unparsed_reader, t_project):
        try:
            fn()
        except Exception:
            import traceback
            check("%s ran without an exception" % fn.__name__, False, traceback.format_exc())
    print("FAILURES: %d" % len(FAILS))
    if not FAILS:
        shutil.rmtree(WORK, ignore_errors=True)
    else:
        print("work folder kept: %s" % WORK)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
