"""Rebuild ue_agentkit_setup.cmd from an extracted source tree (src/agentkit/*.py + content/**).

Usage: python3 -I bundle.py SRC_TREE OUT_FILE [--version X.Y] [--owner-approved-major] [--no-record]
The version must be the released one (tools/released.txt) or the next one by the versioning rule (6.9, 6.91,
6.92 ... 6.99, 6.991: never a number like 6.10, which reads as 6.1); a major bump needs
--owner-approved-major, which only the kit's owner authorises (see MAINTAINING.md). A successful build writes its
version to tools/released.txt. A real build refuses when tools/released.txt is missing (restore it from the release
you started from) and when --version differs from the tree's VERSION. --no-record (the tests use it) builds a test
copy: it never touches that file and skips the version-step check, because a test copy is never released (so the
tests also pass for a tree of the next major version; the real build in tools/package.sh still needs --owner-approved-major for it).
Reproduces the original bundle format: a cmd/Python polyglot header, _AK_MODULES, _AK_CONTENT, loader tail.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def esc(text):
    text = text.replace("\\", "\\\\")
    # only runs of three or more quotes (and a quote at the very end) would break the ''' delimiters
    text = re.sub("'{3,}", lambda m: "\\'" * len(m.group(0)), text)
    if text.endswith("'"):
        text = text[:-1] + "\\'"
    return text


def read(path):
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.read().replace("\r\n", "\n")


def module_name(rel):
    # agentkit/__init__.py -> agentkit ; agentkit/cli.py -> agentkit.cli
    parts = rel[:-3].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


RELEASED_FILE = os.path.join(HERE, "released.txt")


def _pair(text):
    m = re.match(r"^\s*(\d+)\.(\d+)", text or "")
    if not m:
        raise SystemExit("bundle: version %r is not MAJOR.MINOR" % text)
    return int(m.group(1)), int(m.group(2))


# a release that was shipped under a name the versioning rule forbids, and the name it stands for (the owner's
# rule since 6.91: 6.91 was first shipped as 6.10, which reads as 6.1)
RENAMED = {"6.10": "6.91"}


def version_problem(version):
    """Why a version breaks the versioning rule (content/kit/MAINTAINING.md, "Versioning"), or "". A version is read
    as a decimal number: MAJOR.MINOR, digits only, and MINOR never ends in 0 (6.10 reads as 6.1, 6.20 as 6.2) or
    starts with 0 (6.09 reads as less than 6.9), except a MINOR of 0 itself: X.0, a new major version."""
    m = re.match(r"^(\d+)\.(\d+)$", version or "")
    if not m:
        return "it is not MAJOR.MINOR"
    minor = m.group(2)
    if minor != "0" and minor.endswith("0"):
        return "%s reads as %s.%s (a version never ends in 0 after the point)" % (version, m.group(1),
                                                                                 minor.rstrip("0"))
    if minor != "0" and minor.startswith("0"):
        return "%s reads as a smaller number than %s.%s (a version never has a 0 right after the point)" % (
            version, m.group(1), minor.lstrip("0")[:1] or "0")
    return ""


def next_version(version):
    """The version after this one (the versioning rule): the last digit after the point goes up by one; a 9 stays
    and a 1 follows it. 6.8 -> 6.9 -> 6.91 -> 6.92 ... 6.99 -> 6.991; 7.0 -> 7.1. Read as decimals, each version is
    larger than the one before, and none ends in 0."""
    version = RENAMED.get(version, version)
    major, minor = version.split(".")
    if minor.endswith("9"):
        minor += "1"
    else:
        minor = minor[:-1] + str(int(minor[-1]) + 1)
    return "%s.%s" % (major, minor)


def check_version_step(version, owner_major):
    """The kit's versioning rule (content/kit/MAINTAINING.md): the new version is the released one (a rebuild) or
    the next one (next_version); a major step needs the owner's explicit approval."""
    if not os.path.isfile(RELEASED_FILE):
        raise SystemExit("bundle: %s is missing, so the version step cannot be checked. Copy tools/released.txt back "
                         "from the release folder you started from (it holds that release's version), then build "
                         "again." % RELEASED_FILE)
    released = open(RELEASED_FILE).read().strip()
    released = RENAMED.get(released, released)
    rmaj, _rmin = _pair(released)
    nmaj, nmin = _pair(version)
    problem = version_problem(version)
    if problem:
        raise SystemExit("bundle: %s breaks the versioning rule: %s. After %s comes %s (MAINTAINING.md, Versioning)."
                         % (version, problem, released, next_version(released)))
    if version == released or version == next_version(released):
        return
    if nmaj == rmaj + 1 and nmin == 0:
        if owner_major:
            return
        raise SystemExit("bundle: %s -> %s is a MAJOR version bump. An agent may suggest it but the owner decides: "
                         "re-run with --owner-approved-major only when the owner said so." % (released, version))
    raise SystemExit("bundle: %s -> %s is not allowed. Each shipped change gets the next version (%s next: "
                     "MAINTAINING.md, Versioning); a major bump is %d.0 with --owner-approved-major."
                     % (released, version, next_version(released), rmaj + 1))


def record_release(version):
    with open(RELEASED_FILE, "w") as f:
        f.write(version + "\n")


def main():
    args = [a for a in sys.argv[1:] if a not in ("--owner-approved-major", "--no-record")]
    version = None
    if "--version" in args:
        i = args.index("--version")
        version = args[i + 1]
        del args[i:i + 2]
    src_tree, out_file = args
    src_dir = os.path.join(src_tree, "src")
    content_dir = os.path.join(src_tree, "content")
    header = read(os.path.join(HERE, "header.txt"))
    tail = read(os.path.join(HERE, "tail.txt"))
    modules = {}
    for dirpath, _d, files in os.walk(src_dir):
        for name in files:
            if not name.endswith(".py"):
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, src_dir).replace(os.sep, "/")
            modules[module_name(rel)] = (rel, name == "__init__.py", read(full))
    contents = {}
    for dirpath, dirs, files in os.walk(content_dir):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")       # bytecode is never content
        for name in files:
            if name.endswith((".pyc", ".pyo")):
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, content_dir).replace(os.sep, "/")
            contents[rel] = read(full)
    m = re.search(r'^VERSION = "([^"]+)"', modules["agentkit"][2], re.M)
    tree_version = m.group(1) if m else None
    if version is None:
        version = tree_version
    owner_major = "--owner-approved-major" in sys.argv
    if "--no-record" not in sys.argv:          # a test copy is never released: only a real build checks the step
        if version != tree_version:
            raise SystemExit("bundle: --version %s differs from the tree's VERSION %s: a real build always carries "
                             "the tree's version" % (version, tree_version))
        check_version_step(version, owner_major)
    header = re.sub(r"(# UE AgentKit )\d+\.\d+(\S*)( - single-file setup)", r"\g<1>%s\3" % version, header)
    out = [header]
    out.append("_AK_MODULES = {\n")
    for name in sorted(modules):
        rel, is_pkg, source = modules[name]
        out.append("'%s': ('%s', %s, '''%s'''),\n" % (name, rel, is_pkg, esc(source)))
    out.append("}\n\n_AK_CONTENT = {\n")
    for rel in sorted(contents):
        out.append("'%s': '''%s''',\n" % (rel, esc(contents[rel])))
    out.append("}\n\n")
    out.append(tail)
    text = "".join(out)
    os.makedirs(os.path.dirname(os.path.abspath(out_file)), exist_ok=True)
    with open(out_file, "wb") as f:
        f.write(text.replace("\n", "\r\n").encode("utf-8"))
    if "--no-record" not in sys.argv:
        record_release(version)
    print("wrote %s: %d modules, %d content files, %d bytes (version %s)" % (out_file, len(modules), len(contents),
                                                                           len(text), version))


if __name__ == "__main__":
    main()
