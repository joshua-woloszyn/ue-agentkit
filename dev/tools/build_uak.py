"""Assemble dev/tree/content/runtime/uak.py from ordered slices under tools/runtime_src/.

Slices in tools/runtime_src/*.py share one flat Python module namespace and are concatenated
byte-for-byte with zero added bytes so content/runtime/uak.py (shipped to projects as
AgentKit/tools/uak_main.py) remains a single fast stdlib-only file.

Usage:
  python3 -I tools/build_uak.py [--tree TREE] [--src SRC] [--force]
  python3 -I tools/build_uak.py [--tree TREE] [--src SRC] --check
  python3 -I tools/build_uak.py [--src SRC] --locate LINE
"""
import argparse
import ast
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STAMP_FILE = "BUILT_SHA256"


def _default_tree():
    return os.path.join(os.path.dirname(HERE), "tree")


def _default_src():
    return os.path.join(HERE, "runtime_src")


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _slice_paths(src_dir):
    if not os.path.isdir(src_dir):
        raise OSError("runtime_src folder not found: %s" % src_dir)
    names = sorted(n for n in os.listdir(src_dir) if n.endswith(".py"))
    if not names:
        raise OSError("no .py slices found in %s" % src_dir)
    return [os.path.join(src_dir, n) for n in names]


def _assemble(src_dir):
    parts = []
    chunks = []
    for path in _slice_paths(src_dir):
        with open(path, "rb") as f:
            data = f.read()
        parts.append((os.path.basename(path), data))
        chunks.append(data)
    return b"".join(chunks), parts


def _dup_names(tree):
    """Find duplicate def/class names at module top level and inside every class body."""
    dups = []

    def scan(body, scope):
        seen = {}
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name in seen:
                    dups.append("%s.%s (lines %d, %d)" % (scope, node.name, seen[node.name], node.lineno))
                else:
                    seen[node.name] = node.lineno
                if isinstance(node, ast.ClassDef):
                    scan(node.body, "%s.%s" % (scope, node.name) if scope != "<top>" else node.name)

    scan(tree.body, "<top>")
    return dups


def _validate_assembled(data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        return ["assembled uak.py is not valid UTF-8: %s" % exc]
    try:
        tree = ast.parse(text, filename="content/runtime/uak.py")
    except SyntaxError as exc:
        return ["syntax error in assembled uak.py at line %s: %s" % (exc.lineno, exc.msg)]
    dups = _dup_names(tree)
    if dups:
        return ["duplicate definitions in assembled uak.py: %s" % ", ".join(dups[:10])]
    return []


def _read_stamp(src_dir):
    stamp_path = os.path.join(src_dir, STAMP_FILE)
    if not os.path.isfile(stamp_path):
        return ""
    try:
        with open(stamp_path, "r", encoding="utf-8") as f:
            return f.read().strip().lower()
    except OSError:
        return ""


def _write_stamp(src_dir, digest):
    stamp_path = os.path.join(src_dir, STAMP_FILE)
    with open(stamp_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(digest + "\n")


def cmd_locate(src_dir, line_no):
    if line_no < 1:
        print("FAIL  --locate expects a positive line number", file=sys.stderr)
        return 2
    _, parts = _assemble(src_dir)
    offset = 0
    for name, data in parts:
        lines = data.decode("utf-8", "replace").splitlines()
        count = len(lines)
        if offset < line_no <= offset + count:
            local = line_no - offset
            print("tools/runtime_src/%s:%d" % (name, local))
            print("  %s" % lines[local - 1])
            return 0
        offset += count
    print("FAIL  line %d is past end of assembled uak.py (%d lines)" % (line_no, offset), file=sys.stderr)
    return 1


def cmd_check(tree_dir, src_dir):
    target = os.path.join(tree_dir, "content", "runtime", "uak.py")
    if not os.path.isfile(target):
        print("FAIL  missing %s" % target)
        return 1
    data, parts = _assemble(src_dir)
    errs = _validate_assembled(data)
    if errs:
        for e in errs:
            print("FAIL  %s" % e)
        return 1
    with open(target, "rb") as f:
        current = f.read()
    digest = _sha256(data)
    cur_digest = _sha256(current)
    if current != data:
        print("FAIL  content/runtime/uak.py does not match tools/runtime_src/ (%s != %s). "
              "Run python3 -I tools/build_uak.py." % (cur_digest[:12], digest[:12]))
        return 1
    stamp = _read_stamp(src_dir)
    if stamp != digest:
        print("FAIL  tools/runtime_src/%s (%s) does not match assembled uak.py (%s). "
              "Run python3 -I tools/build_uak.py." % (STAMP_FILE, stamp[:12] or "missing", digest[:12]))
        return 1
    print("PASS  runtime_src (%d slices) matches content/runtime/uak.py (%s)" % (len(parts), digest[:12]))
    return 0


def cmd_build(tree_dir, src_dir, force=False):
    target = os.path.join(tree_dir, "content", "runtime", "uak.py")
    data, parts = _assemble(src_dir)
    errs = _validate_assembled(data)
    if errs:
        for e in errs:
            print("FAIL  %s" % e, file=sys.stderr)
        return 1
    digest = _sha256(data)
    stamp = _read_stamp(src_dir)
    if os.path.isfile(target):
        with open(target, "rb") as f:
            current = f.read()
        cur_digest = _sha256(current)
        if not force and stamp and cur_digest != stamp and cur_digest != digest:
            print("FAIL  content/runtime/uak.py appears edited directly (%s != %s). "
                  "Move the edit into tools/runtime_src/ or pass --force to overwrite."
                  % (cur_digest[:12], stamp[:12]), file=sys.stderr)
            return 1
        if current == data:
            if stamp != digest:
                _write_stamp(src_dir, digest)
            print("ok    content/runtime/uak.py already up to date (%d slices, %s)" % (len(parts), digest[:12]))
            return 0
    tmp = target + ".tmp.%d" % os.getpid()
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, target)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    _write_stamp(src_dir, digest)
    print("ok    built content/runtime/uak.py from %d slices (%d bytes, %s)" % (len(parts), len(data), digest[:12]))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="Build or check content/runtime/uak.py from tools/runtime_src/.")
    p.add_argument("--tree", default=_default_tree(), help="path to kit source tree (default: ../tree)")
    p.add_argument("--src", default=_default_src(), help="path to runtime_src slices (default: tools/runtime_src)")
    p.add_argument("--check", action="store_true", help="verify uak.py and BUILT_SHA256 match runtime_src")
    p.add_argument("--force", action="store_true", help="overwrite uak.py even if edited directly")
    p.add_argument("--locate", type=int, metavar="LINE", help="map a 1-indexed line in uak.py to its slice")
    args = p.parse_args(argv)
    if args.locate is not None:
        return cmd_locate(args.src, args.locate)
    if args.check:
        return cmd_check(args.tree, args.src)
    return cmd_build(args.tree, args.src, force=args.force)


if __name__ == "__main__":
    sys.exit(main())
