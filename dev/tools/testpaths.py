"""Where UE AgentKit's tests find their files. Every test script loads this file from its own folder.

Two layouts work:
- the release archive: tools/ holds the scripts, tools/fixtures/ the fixtures, and the release docs (README.md,
  CHANGELOG.md, QUICKSTART.md) sit in the archive's root folder, next to tools/;
- a maintainer's own layout: a scripts folder and a fixtures folder side by side (release docs in dist/ next to them).

Environment variables (all optional; a check that needs one that is not set prints a SKIP line and does not fail,
but one that is set to a path that does not exist stops the test with a FAIL line):
  UAK_TEST_WORK      scratch folder for test projects (default: work-tests/ next to the scripts' folder, or, when
                     that path is over 100 characters or holds a space, a quote or another special character, a short
                     folder of its own in the system temp folder). A path with such a character is refused.
  UAK_OLD_RELEASES   folder holding older releases as UE_AgentKit_v5.1/ue_agentkit_setup.cmd, UE_AgentKit_v5.2/...
                     (upgrade checks; one release missing inside it is a SKIP); UAK_OLD_5_1, UAK_OLD_5_2, ... name one
                     release's setup file directly
  UAK_PREV_RELEASE   the previous release's ue_agentkit_setup.cmd (5.6 or newer): test56 checks that shared mode and
                     projects without version control get the same files from it, apart from version strings and
                     PREV_CHANGED, and that projects it set up update cleanly. Default in the release archive:
                     ue_agentkit_setup.cmd in the folder that holds tools/
  UAK_REAL_PACKAGES  folder with real editor packages (uasset-rs/ and uassetapi/ test assets) for the package reader
  UAK_DOCS           folder holding the release docs (README.md, CHANGELOG.md, QUICKSTART.md)
  UAK_TREE           the kit's source tree (src/ and content/), when a test is run without one on its command line
                     (default: tree/ next to the tools folder in the release archive, src_tree/ in a maintainer's layout)

Fixture projects hold their project file as <name>.uproject.fixture, so that setup's search for other projects never
finds one in an unzipped archive; copy_fixture() copies a fixture and gives those files their real name.
"""
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.dirname(HERE)
ARCHIVE_LAYOUT = os.path.isdir(os.path.join(HERE, "fixtures"))
FIXTURES = os.path.join(HERE, "fixtures") if ARCHIVE_LAYOUT else os.path.join(PARENT, "fixtures")
DOCS = os.path.abspath(os.environ.get("UAK_DOCS") or (PARENT if ARCHIVE_LAYOUT else os.path.join(PARENT, "dist")))
MARKER = ".uak-test-work"           # a scratch folder the tests made (only such a folder is ever deleted whole)
FIXTURE_SUFFIX = ".fixture"         # MyGame.uproject.fixture in the fixtures is MyGame.uproject in a copy


def _check_settings():
    """A setting that names a path that does not exist is a mistake, not a reason to skip: stop with a FAIL line."""
    wanted = [("UAK_PREV_RELEASE", os.path.isfile), ("UAK_OLD_RELEASES", os.path.isdir),
              ("UAK_REAL_PACKAGES", os.path.isdir), ("UAK_DOCS", os.path.isdir)]
    wanted += [(k, os.path.isfile) for k in sorted(os.environ) if re.match(r"^UAK_OLD_\d+_\d+$", k)]
    bad = ["%s=%s" % (k, os.environ[k]) for k, exists in wanted if os.environ.get(k) and not exists(os.environ[k])]
    if bad:
        print("FAIL settings: %s does not exist: fix the path or unset it" % "; ".join(bad))
        sys.exit(2)


_check_settings()
# a folder that never exists when UAK_REAL_PACKAGES is not set, so every check that needs it skips
REAL_PACKAGES = os.path.abspath(os.environ.get("UAK_REAL_PACKAGES") or
                                os.path.join(HERE, "no-real-packages-set-UAK_REAL_PACKAGES"))


WORK_NEAR_MAX = 100                 # longest default scratch path next to the scripts' folder (see default_work_root)
# characters a path may hold for the shell tests (integration_test.sh pastes paths into shell commands)
SAFE_PATH = re.compile(r"^[A-Za-z0-9._/+@:,=~-]*$")


def safe_path(path):
    """True when the shell tests can use this path as it is: no space, quote or other special character."""
    return bool(SAFE_PATH.match(path))


def _in_git_repo(path):
    """True when `path` or any of its ancestors contains a `.git` entry (dir or worktree file)."""
    cur = os.path.abspath(path)
    while True:
        if os.path.exists(os.path.join(cur, ".git")):
            return True
        parent = os.path.dirname(cur)
        if parent == cur:
            return False
        cur = parent


def default_work_root():
    """work-tests/ next to the scripts' folder, unless that sits inside a git repository, is too long, or holds a
    space/special character: in those cases use a short folder of its own in the system temp folder
    (uak-work-tests-<tag>, one per scripts' folder), so test projects never pollute a git checkout or hit path limits."""
    near = os.path.join(PARENT, "work-tests")
    if not _in_git_repo(near) and len(near) <= WORK_NEAR_MAX and safe_path(near):
        return near
    import hashlib
    tag = hashlib.sha1(os.path.realpath(PARENT).encode("utf-8", "replace")).hexdigest()[:10]
    return os.path.join(tempfile.gettempdir(), "uak-work-tests-" + tag)


_TIDY = []


def _tidy_root():
    """At exit: a scratch folder this test alone made and left empty (only the marker) is removed again, so running
    one test file on its own leaves nothing behind. tools/run_tests.sh makes and removes the folder itself."""
    for root, made_root, wrote_marker in _TIDY:
        try:
            if wrote_marker and os.listdir(root) == [MARKER]:
                os.remove(os.path.join(root, MARKER))
                if made_root:
                    os.rmdir(root)
        except OSError:
            pass


def work_root():
    """The scratch folder (UAK_TEST_WORK, else default_work_root()). Refuses a folder that holds other files and was
    not made by the tests, so nothing of yours is ever written into or deleted, and a path the shell tests cannot use."""
    root = os.path.abspath(os.environ.get("UAK_TEST_WORK") or default_work_root())
    if not safe_path(root):
        sys.exit("tests: the scratch folder %r has a space, a quote or another special character in its path: set "
                 "UAK_TEST_WORK to a folder whose path has only letters, digits and . _ - / (or unset it)" % root)
    if os.path.isdir(root) and os.listdir(root) and not os.path.isfile(os.path.join(root, MARKER)):
        sys.exit("tests: %s is not empty and was not made by the tests (no %s file in it): set UAK_TEST_WORK to an "
                 "empty or new folder" % (root, MARKER))
    made_root = not os.path.isdir(root)
    os.makedirs(root, exist_ok=True)
    marker = os.path.join(root, MARKER)
    wrote_marker = not os.path.isfile(marker)
    if wrote_marker:
        with open(marker, "w") as f:
            f.write("Scratch folder of the UE AgentKit tests: safe to delete.\n")
    if not _TIDY:
        import atexit
        _TIDY.append((root, made_root, wrote_marker))
        atexit.register(_tidy_root)
    return root


def work_dir(prefix):
    """A new, empty folder of its own under the scratch folder (the test deletes it when it passes)."""
    return tempfile.mkdtemp(prefix=prefix, dir=work_root())


def copy_fixture(src, dest):
    """Copy a fixture folder to dest (a new folder) and rename every <name>.uproject.fixture in the copy to
    <name>.uproject."""
    shutil.copytree(src, dest)
    for d, _dirs, files in os.walk(dest):
        for name in files:
            if name.endswith(".uproject" + FIXTURE_SUFFIX):
                os.rename(os.path.join(d, name), os.path.join(d, name[:-len(FIXTURE_SUFFIX)]))
    return dest


def src_tree(argv):
    """The source tree: the first argument, else UAK_TREE, else tree/ next to the tools folder (release archive) or
    src_tree/ next to the scripts' folder (maintainer layout)."""
    if len(argv) > 1:
        return os.path.abspath(argv[1])
    tree = os.environ.get("UAK_TREE") or os.path.join(PARENT, "tree" if ARCHIVE_LAYOUT else "src_tree")
    if not os.path.isdir(os.path.join(tree, "src", "agentkit")):
        sys.exit("usage: python3 -I -B %s SRC_TREE   (the kit's source tree, with src/ and content/; extract one "
                 "with: python3 ue_agentkit_setup.cmd --extract tree)" % os.path.basename(argv[0]))
    return os.path.abspath(tree)


def tree_version(tree):
    """The kit version written in the tree (VERSION in src/agentkit/__init__.py)."""
    with open(os.path.join(tree, "src", "agentkit", "__init__.py"), encoding="utf-8") as f:
        m = re.search(r'^VERSION = "([^"]+)"', f.read(), re.M)
    return m.group(1) if m else ""


def old_release(version):
    """An older release's ue_agentkit_setup.cmd ("" when it is not there): UAK_OLD_5_1 (dots become underscores),
    else UAK_OLD_RELEASES/UE_AgentKit_v5.1/ue_agentkit_setup.cmd."""
    direct = os.environ.get("UAK_OLD_" + version.replace(".", "_"))
    if direct:
        return os.path.abspath(direct) if os.path.isfile(direct) else ""
    folder = os.environ.get("UAK_OLD_RELEASES")
    if not folder:
        return ""
    path = os.path.join(folder, "UE_AgentKit_v%s" % version, "ue_agentkit_setup.cmd")
    return os.path.abspath(path) if os.path.isfile(path) else ""


def prev_release():
    """The previous release's ue_agentkit_setup.cmd: UAK_PREV_RELEASE, else (release archive) the setup file in the
    folder that holds tools/, or (GitHub dev/ layout) ../releases/ue_agentkit_setup.cmd ("" when there is none)."""
    path = os.environ.get("UAK_PREV_RELEASE") or ""
    if not path and ARCHIVE_LAYOUT:
        cand = os.path.join(PARENT, "ue_agentkit_setup.cmd")
        if os.path.isfile(cand):
            path = cand
        else:
            repo_cand = os.path.join(os.path.dirname(PARENT), "releases", "ue_agentkit_setup.cmd")
            if os.path.isfile(repo_cand):
                path = repo_cand
    return os.path.abspath(path) if path and os.path.isfile(path) else ""


def skip(text):
    """One SKIP line (run_tests.sh counts them): a check that could not run here, which is not a failure."""
    print("SKIP " + text)


if __name__ == "__main__":
    # run_tests.sh and integration_test.sh ask for the default scratch folder this way, so all agree on it
    if sys.argv[1:] == ["--default-work"]:
        print(default_work_root())
    else:
        sys.exit("usage: python3 testpaths.py --default-work")
