#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""UE AgentKit: the start of every `uak` call (6.8). Setup writes this file as AgentKit/tools/uak.py; the program
itself is AgentKit/tools/uak_main.py, next to it.

Why two files: Python compiles the script it is started with anew at every start, and the program is long. About
two thirds of the time of every `uak` call, every hook among them, went into that. This file is short. It keeps the
program's compiled form in AgentKit/.local/ and runs it.

The kept form is used only when all of this holds: the kept file holds a copy of the program it was made from, and
that copy is byte for byte what uak_main.py is now; it was made by exactly this Python (the same build, the same
options) for this place on the disk; and the kept file itself is whole (a checksum). In every other case, and
whenever anything here fails, the program is compiled as it always was: slower, never different. Nothing here
changes what the program does.

Set UAK_NO_CODE_CACHE=1 to compile at every start (to rule this file out when something looks odd).
"""
import os
import sys

MARK = b"UAKCODE2\n"        # the first bytes of a kept file; another number for another layout
KEEP = 3                    # kept files of other Pythons that may stay beside this one's


def _key(program):
    """What the kept form depends on besides the program's own bytes: this Python and this place. (The place as the
    system compares file names: on Windows `C:\\Game` and `c:/game` are one place, and a hook line and a command
    window may spell it differently.)"""
    from importlib.util import MAGIC_NUMBER
    return b"\0".join((MAGIC_NUMBER, repr(sys.version).encode("utf-8", "replace"),
                       repr(sys.hexversion).encode("ascii"), repr(sys.flags.optimize).encode("ascii"),
                       os.path.normcase(os.path.abspath(program)).encode("utf-8", "surrogateescape")))


def _local_dir(program):
    ak = os.path.dirname(os.path.dirname(os.path.abspath(program)))
    local = os.path.join(ak, ".local")
    if os.path.isdir(local):
        return local
    proj = os.path.dirname(ak)
    try:
        cur = os.path.realpath(proj)
        for _ in range(40):
            dg = os.path.join(cur, ".git")
            if os.path.isdir(dg):
                break
            if os.path.isfile(dg):
                with open(dg, "r", encoding="utf-8", errors="replace") as f:
                    line = (f.readline() or "").strip()
                if line.lower().startswith("gitdir:"):
                    gd = line.split(":", 1)[1].strip()
                    if not os.path.isabs(gd):
                        gd = os.path.join(cur, gd)
                    gd = os.path.realpath(os.path.normpath(gd))
                    cm = os.path.join(gd, "commondir")
                    mg = ""
                    if os.path.isfile(cm):
                        with open(cm, "r", encoding="utf-8", errors="replace") as cf:
                            c = cf.read().strip()
                        mg = os.path.realpath(os.path.normpath(c if os.path.isabs(c) else os.path.join(gd, c)))
                    elif os.path.basename(os.path.dirname(gd)).lower() == "worktrees":
                        mg = os.path.dirname(os.path.dirname(gd))
                    if mg and os.path.isdir(mg):
                        mr = os.path.dirname(mg)
                        rel = os.path.relpath(os.path.realpath(proj), cur)
                        cand = os.path.normpath(os.path.join(mr, rel, "AgentKit", ".local"))
                        if os.path.isdir(cand):
                            return cand
                break
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
    except (OSError, IOError, ValueError):
        pass
    return local


def _kept_path(program):
    tag = getattr(sys.implementation, "cache_tag", None) or "py%d%d" % sys.version_info[:2]
    tag = "".join(ch if (ch.isalnum() or ch in "-_.") else "_" for ch in str(tag))
    return os.path.join(_local_dir(program), "uak-code-%s.bin" % tag)


def _load(program, source):
    """The code kept for exactly these bytes of the program and this Python, or None.
    A kept file: MARK, three lengths (the key's, the program's, the code's; 8 bytes each), the code's checksum
    (4 bytes), then the key, the program's bytes and the code."""
    import marshal
    import zlib
    try:
        with open(_kept_path(program), "rb") as f:
            data = f.read()
    except (OSError, IOError):
        return None
    n = len(MARK)
    if len(data) < n + 28 or data[:n] != MARK:
        return None
    key_len, src_len, code_len = (int.from_bytes(data[n + 8 * i:n + 8 * i + 8], "little") for i in range(3))
    check = int.from_bytes(data[n + 24:n + 28], "little")
    at = n + 28
    if len(data) != at + key_len + src_len + code_len:
        return None
    key = _key(program)
    if data[at:at + key_len] != key or data[at + key_len:at + key_len + src_len] != source:
        return None
    blob = data[at + key_len + src_len:]
    if (zlib.crc32(blob) & 0xffffffff) != check:
        return None
    code = marshal.loads(blob)
    return code if isinstance(code, type(_load.__code__)) else None


def _keep(program, source, code):
    """Write the compiled form for the next start. Best effort: a folder that cannot be written costs only time."""
    import marshal
    import zlib
    path = _kept_path(program)
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        return                      # not a set-up project: nothing is created here
    blob = marshal.dumps(code)
    key = _key(program)
    head = b"".join(len(x).to_bytes(8, "little") for x in (key, source, blob)) + \
        (zlib.crc32(blob) & 0xffffffff).to_bytes(4, "little")
    tmp = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(tmp, "wb") as f:
            f.write(MARK + head + key + source + blob)
        os.replace(tmp, path)
    except (OSError, IOError):
        try:
            os.remove(tmp)
        except (OSError, IOError):
            pass
        return
    try:                            # the kept files of Pythons no longer used do not pile up
        import time
        names = [n for n in os.listdir(folder) if n.startswith("uak-code-")]
        others = sorted((os.path.getmtime(os.path.join(folder, n)), n) for n in names
                        if n.endswith(".bin") and os.path.join(folder, n) != path)
        for _when, name in others[:-KEEP] if len(others) > KEEP else []:
            os.remove(os.path.join(folder, name))
        for name in names:          # nor what a start left behind that was ended in the middle of its writing
            if name.endswith(".tmp") and time.time() - os.path.getmtime(os.path.join(folder, name)) > 60:
                os.remove(os.path.join(folder, name))
    except (OSError, IOError, ValueError):
        pass


def _start():
    entry = os.path.abspath(__file__)
    program = os.path.join(os.path.dirname(entry), "uak_main.py")
    try:
        with open(program, "rb") as f:
            source = f.read()
    except (OSError, IOError) as exc:
        sys.stderr.write("uak: %s is missing or cannot be read (%s). Re-run AgentKit setup.\n" % (program, exc))
        sys.exit(3)
    code = None
    no_cache = os.environ.get("UAK_NO_CODE_CACHE", "").strip().lower() not in ("", "0", "false", "no")
    if not no_cache:
        try:
            code = _load(program, source)
        except Exception:  # noqa: BLE001 - a kept file that cannot be used is no reason to fail
            code = None
    if code is None:
        code = compile(source, program, "exec")         # an error in the program shows as it always did
        if not no_cache:
            try:
                _keep(program, source, code)
            except Exception:  # noqa: BLE001
                pass
    # run it as the main program: its own name space, its own file name, and `__main__` is it (as if Python had
    # been started with the program itself)
    import types
    main = types.ModuleType("__main__")
    main.__file__ = program
    main.__uak_entry__ = entry              # the file to start for another `uak` (this one), and proof of this start
    main.__uak_start__ = sys.modules.get("__main__")       # keeps this module alive while the program runs
    sys.modules["__main__"] = main
    exec(code, main.__dict__)


if __name__ == "__main__":
    _start()
