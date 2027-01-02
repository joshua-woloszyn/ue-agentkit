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


def _bind_target(node, out):
    """Collect every variable name bound by an assignment/for/with/comprehension target."""
    if isinstance(node, ast.Name):
        out.add(node.id)
    elif isinstance(node, (ast.Tuple, ast.List)):
        for elt in node.elts:
            _bind_target(elt, out)
    elif isinstance(node, ast.Starred):
        _bind_target(node.value, out)


def _collect_scope_bindings(stmts, out, globals_out=None, into_nested_global=False):
    """Pass 1: collect all names bound directly in `stmts` (recursing through compound blocks like if/try/with/for,
    stopping at nested function/class/lambda/comprehension scopes; walrus := inside comprehensions binds in the
    enclosing scope per PEP 572)."""
    has_star = False

    def _scan_expr_for_walrus(expr):
        if expr is None:
            return
        for sub in ast.walk(expr):
            if isinstance(sub, ast.NamedExpr) and isinstance(sub.target, ast.Name):
                out.add(sub.target.id)

    def _walk_body(body):
        nonlocal has_star
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                out.add(node.name)
                if globals_out is not None and into_nested_global:
                    _collect_nested_globals(node.body, globals_out)
                continue
            if isinstance(node, ast.Import):
                for alias in node.names:
                    out.add(alias.asname or alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name == "*":
                        has_star = True
                    else:
                        out.add(alias.asname or alias.name)
            elif isinstance(node, ast.Assign):
                for tgt in node.targets:
                    _bind_target(tgt, out)
                _scan_expr_for_walrus(node.value)
            elif isinstance(node, ast.AugAssign):
                _bind_target(node.target, out)
                _scan_expr_for_walrus(node.value)
            elif isinstance(node, ast.AnnAssign):
                _bind_target(node.target, out)
                _scan_expr_for_walrus(node.value)
            elif isinstance(node, (ast.For, ast.AsyncFor)):
                _bind_target(node.target, out)
                _scan_expr_for_walrus(node.iter)
                _walk_body(node.body)
                _walk_body(node.orelse)
            elif isinstance(node, ast.While):
                _scan_expr_for_walrus(node.test)
                _walk_body(node.body)
                _walk_body(node.orelse)
            elif isinstance(node, ast.If):
                _scan_expr_for_walrus(node.test)
                _walk_body(node.body)
                _walk_body(node.orelse)
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    _scan_expr_for_walrus(item.context_expr)
                    if item.optional_vars is not None:
                        _bind_target(item.optional_vars, out)
                _walk_body(node.body)
            elif isinstance(node, ast.Try) or (hasattr(ast, "TryStar") and isinstance(node, ast.TryStar)):
                _walk_body(node.body)
                for handler in node.handlers:
                    if handler.name:
                        out.add(handler.name)
                    _walk_body(handler.body)
                _walk_body(node.orelse)
                _walk_body(node.finalbody)
            elif hasattr(ast, "Match") and isinstance(node, ast.Match):
                _scan_expr_for_walrus(node.subject)
                for case in node.cases:
                    for sub in ast.walk(case.pattern):
                        if getattr(sub, "name", None):
                            out.add(sub.name)
                    _walk_body(case.body)
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                for name in node.names:
                    out.add(name)
            else:
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, ast.expr):
                        _scan_expr_for_walrus(child)

    _walk_body(stmts)
    return has_star


def _collect_nested_globals(stmts, globals_out):
    """Collect module globals created by `global x` statements inside functions/methods."""
    for node in stmts:
        if isinstance(node, ast.Global):
            for name in node.names:
                globals_out.add(name)
        elif hasattr(node, "body") and isinstance(getattr(node, "body"), list):
            _collect_nested_globals(node.body, globals_out)
        for attr in ("orelse", "finalbody"):
            sub = getattr(node, attr, None)
            if isinstance(sub, list):
                _collect_nested_globals(sub, globals_out)
        if isinstance(node, ast.Try) or (hasattr(ast, "TryStar") and isinstance(node, ast.TryStar)):
            for h in node.handlers:
                _collect_nested_globals(h.body, globals_out)


def undefined_names(tree, extra_globals=()):
    """Two-pass scope-aware AST check returning [(lineno, name)] for referenced names not bound in any enclosing
    scope, module globals (including cross-slice forward refs and conditional imports), or Python builtins."""
    import builtins as _bi
    builtin_names = set(dir(_bi)) | {
        "__file__", "__name__", "__doc__", "__package__", "__spec__", "__builtins__",
        "__loader__", "__cached__", "__annotations__", "__class__", "WindowsError",
    }
    mod_globals = set(extra_globals)
    mod_star = _collect_scope_bindings(tree.body, mod_globals, globals_out=mod_globals, into_nested_global=True)
    if mod_star:
        return []
    missing = []
    seen_missing = set()

    def _is_bound(name, scopes):
        if name in builtin_names or name in mod_globals:
            return True
        for sc in scopes:
            if name in sc:
                return True
        return False

    def _check_node(node, scopes, eval_scopes=None):
        if node is None:
            return
        active = scopes if eval_scopes is None else eval_scopes
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load) and not _is_bound(node.id, active):
                key = (node.lineno, node.id)
                if key not in seen_missing:
                    seen_missing.add(key)
                    missing.append(key)
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                _check_node(dec, active)
            args = node.args
            for d in list(args.defaults) + [x for x in args.kw_defaults if x is not None]:
                _check_node(d, active)
            for arg in (list(getattr(args, "posonlyargs", ())) + list(args.args) + list(args.kwonlyargs)
                        + ([args.vararg] if args.vararg else []) + ([args.kwarg] if args.kwarg else [])):
                if arg.annotation is not None:
                    _check_node(arg.annotation, active)
            if node.returns is not None:
                _check_node(node.returns, active)
            fn_scope = set()
            for arg in (list(getattr(args, "posonlyargs", ())) + list(args.args) + list(args.kwonlyargs)
                        + ([args.vararg] if args.vararg else []) + ([args.kwarg] if args.kwarg else [])):
                fn_scope.add(arg.arg)
            if _collect_scope_bindings(node.body, fn_scope):
                return
            next_scopes = scopes + [fn_scope]
            for stmt in node.body:
                _check_node(stmt, next_scopes)
            return
        if isinstance(node, ast.Lambda):
            args = node.args
            for d in list(args.defaults) + [x for x in args.kw_defaults if x is not None]:
                _check_node(d, active)
            lam_scope = set()
            for arg in (list(getattr(args, "posonlyargs", ())) + list(args.args) + list(args.kwonlyargs)
                        + ([args.vararg] if args.vararg else []) + ([args.kwarg] if args.kwarg else [])):
                lam_scope.add(arg.arg)
            _check_node(node.body, scopes + [lam_scope])
            return
        if isinstance(node, ast.ClassDef):
            for dec in node.decorator_list:
                _check_node(dec, active)
            for base in node.bases:
                _check_node(base, active)
            for kw in node.keywords:
                _check_node(kw.value, active)
            cls_scope = set()
            if _collect_scope_bindings(node.body, cls_scope):
                return
            cls_eval = scopes + [cls_scope]
            for stmt in node.body:
                # Methods inside a class see enclosing function/module scopes, not the class body dict,
                # while their decorators/defaults/annotations see the class body.
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    _check_node(stmt, scopes, eval_scopes=cls_eval)
                else:
                    _check_node(stmt, cls_eval)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            comp_scope = set()
            for idx, gen in enumerate(node.generators):
                _check_node(gen.iter, active if idx == 0 else scopes + [comp_scope])
                _bind_target(gen.target, comp_scope)
                for cond in gen.ifs:
                    _check_node(cond, scopes + [comp_scope])
            if isinstance(node, ast.DictComp):
                _check_node(node.key, scopes + [comp_scope])
                _check_node(node.value, scopes + [comp_scope])
            else:
                _check_node(node.elt, scopes + [comp_scope])
            return
        for child in ast.iter_child_nodes(node):
            _check_node(child, active)

    for stmt in tree.body:
        _check_node(stmt, [])
    return missing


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
    undef = undefined_names(tree, extra_globals=("__uak_entry__", "__uak_start__"))
    if undef:
        return ["undefined names in assembled uak.py: %s" % ", ".join("%s (line %d)" % (n, ln) for ln, n in undef[:12])]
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
