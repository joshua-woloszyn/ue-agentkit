# ---------------------------------------------------------------------------
# backup: snapshots of checked-out, not yet submitted files (the gap version control does not cover)
# ---------------------------------------------------------------------------
# Version control holds the last submitted revision. A file that is checked out and already modified locally has
# no copy anywhere, so an agent that is about to change it again snapshots it here first. The folder is
# machine-local (AgentKit/.local/ is in the kit's ignore block), inside the workspace (the hooks allow writes
# there for every file type, assets included) and never under Content/ (a copied package there is a second asset).

BACKUPS_DIR_NAME = "backups"
BACKUPS_KEEP = 60            # snapshot folders kept (UAK_BACKUPS_KEEP or --keep override); older ones are pruned
BACKUP_WARN_MB = 512


def backups_root(project):
    return os.path.join(project.local_dir, BACKUPS_DIR_NAME)


def _backup_rel(project, path):
    """Project-relative posix path for a file inside the project, else "_outside_/<8 hex digits>/<basename>": the digits
    come from the file's whole path, so two files of the same name in different folders get snapshots of their own
    (6.9; until 6.8 both were "_outside_/<basename>", and the second snapshot replaced the first)."""
    full = os.path.realpath(norm_user_path(path))
    root = os.path.realpath(project.dir)
    if os.path.normcase(full).startswith(os.path.normcase(root) + os.sep):
        try:
            return os.path.relpath(full, root).replace(os.sep, "/"), full
        except ValueError:
            pass
    import hashlib
    tag = hashlib.sha1(os.path.normcase(full).encode("utf-8", "surrogateescape")).hexdigest()[:8]
    return "_outside_/%s/%s" % (tag, os.path.basename(full)), full


def _backup_is_worktree(project):
    return os.path.normcase(os.path.realpath(getattr(project, "main_dir", project.dir))) != \
        os.path.normcase(os.path.realpath(project.dir))


def _backup_worktree_prefix(project):
    """Subfolder inside a backup stamp dir when snapshotting from a linked git worktree so main/worktree snapshots
    never collide on the same relative path in the same second."""
    if not _backup_is_worktree(project):
        return ""
    import hashlib
    cur = os.path.normcase(os.path.realpath(project.dir))
    return "_wt_%s" % hashlib.sha1(cur.encode("utf-8", "surrogateescape")).hexdigest()[:8]


def _snapshot_belongs_to_project(project, entry):
    """True when an index record belongs to `project.dir` (isolating linked git worktrees from the main repo and from
    other worktrees, while keeping moved/renamed main-repo snapshots portable)."""
    if not isinstance(entry, dict):
        return False
    cur_real = os.path.realpath(project.dir)
    cur_norm = os.path.normcase(cur_real)
    in_wt = _backup_is_worktree(project)
    rec_root = entry.get("project_root")
    rec_wt = bool(entry.get("worktree"))
    if isinstance(rec_root, str) and rec_root.strip():
        try:
            rr_norm = os.path.normcase(os.path.realpath(rec_root))
        except (TypeError, ValueError, OSError):
            rr_norm = os.path.normcase(rec_root)
        if rr_norm == cur_norm:
            return True
        if in_wt or rec_wt:
            return False
        # Main repo: allow legacy/moved main-repo snapshots only if the recorded old project root no longer exists.
        return not os.path.isdir(rec_root)
    if rec_wt and not in_wt:
        return False
    src = str(entry.get("source") or "")
    if in_wt:
        if not src:
            return False
        try:
            src_norm = os.path.normcase(os.path.realpath(src))
        except (TypeError, ValueError, OSError):
            return False
        return src_norm.startswith(cur_norm + os.sep)
    return True


def _same_file(a, b):
    try:
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))
    except (TypeError, ValueError):
        return False


_STAMP_DIR_RX = _rx(r"^(\d{8}-\d{6})(?:-(\d+))?(?:-before-undo(?:-(\d+))?)?$")  # a snapshot folder `uak backup` made
_LEGACY_BACKUP_DEST_RX = _rx(r"(?:^|/)agentkit/\.local/backups/([^/]+/.+)$", re.I)


def _backup_entry_sort_key(e):
    ts = e.get("ts")
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        num = float(ts)
    else:
        parsed = _parse_iso(e.get("t"))
        num = float(parsed) if parsed is not None else 0.0
    return (num, str(e.get("t", "")))


def _resolve_backup_dest(project, entry):
    """Resolve a snapshot file's path inside AgentKit/.local/backups/ (supports portable dest_rel and moved legacy entries).
    Returns the resolved path strictly under backups_root(project), or None if tampered/external."""
    if not isinstance(entry, dict):
        return None
    root = os.path.realpath(backups_root(project))
    root_prefix = os.path.normcase(root) + os.sep

    def _safe_under(rel_posix):
        if not isinstance(rel_posix, str) or not rel_posix:
            return None
        norm = rel_posix.replace("\\", "/")
        if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
            return None
        parts = [seg for seg in norm.split("/") if seg]
        if len(parts) < 2 or any(seg in (".", "..") for seg in parts):
            return None
        cand = os.path.join(root, *parts)
        try:
            real = os.path.realpath(cand)
        except (TypeError, ValueError, OSError):
            return None
        if not os.path.normcase(real).startswith(root_prefix):
            return None
        return cand

    if "dest_rel" in entry:
        # Never fall back to absolute dest if dest_rel was explicitly present and tampered.
        return _safe_under(entry.get("dest_rel"))
    raw = str(entry.get("dest") or "")
    if not raw:
        return None
    try:
        real_raw = os.path.realpath(raw)
        if os.path.normcase(real_raw).startswith(root_prefix):
            return raw
    except (TypeError, ValueError, OSError):
        pass
    m = _LEGACY_BACKUP_DEST_RX.search(raw.replace("\\", "/"))
    if not m:
        return None
    cand = _safe_under(m.group(1))
    return cand if (cand and os.path.isfile(cand)) else None


def _snapshot_of(entry, rel, full):
    """True when an index line is a snapshot of this file: by its place in the project, or, for a file outside the
    project, by the path it was taken from (index lines written before 6.9 name such a file by its name only)."""
    if not rel.startswith("_outside_/"):
        return entry.get("rel") == rel
    return str(entry.get("rel", "")).startswith("_outside_/") and _same_file(entry.get("source") or "", full)


def _file_sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _snapshot_problem(project, snap):
    """Why a snapshot must not be put back, or "": its copy is not in the snapshot folder, or its bytes changed since
    `uak backup` took it (6.9: a snapshot an agent edited would otherwise go back over the file by a restore)."""
    dest = _resolve_backup_dest(project, snap)
    root = os.path.realpath(backups_root(project))
    if not dest or not os.path.normcase(os.path.realpath(dest)).startswith(os.path.normcase(root) + os.sep):
        return "its snapshot is not in AgentKit/.local/backups/ (the index line is not one `uak backup` wrote)"
    want = snap.get("sha256")
    if want:
        try:
            if _backup_io_retry(lambda: _file_sha256(dest)) != want:
                return ("its snapshot changed after `uak backup` took it, so it is not that version any more; "
                        "nothing was restored")
        except (OSError, IOError):
            return "its snapshot cannot be read"
    return ""


def _new_stamp(root, make=True, suffix=""):
    """A snapshot folder's name: the time to the second, with -2, -3 ... when that folder exists already (6.9 / 10.55).
    When make=True, creates the folder atomically via os.mkdir so concurrent backups in the same second never collide."""
    base = timestamp()
    n = 1
    while True:
        if suffix:
            stamp = ("%s%s" % (base, suffix)) if n == 1 else ("%s%s-%d" % (base, suffix, n))
        else:
            stamp = base if n == 1 else ("%s-%d" % (base, n))
        full = os.path.join(root, stamp)
        if not make:
            if not os.path.exists(full):
                return stamp
        else:
            try:
                _backup_io_retry(lambda r=root: ensure_dir(r))
                os.mkdir(full)
                return stamp
            except OSError as exc:
                if exc.errno != errno.EEXIST or n > 999:
                    raise UakError("cannot create snapshot folder %s: %s" % (full, exc), EXIT_ENV)
        n += 1


def _new_run_dir(root, make=True):
    """A new folder under root named by the time to the second, with -2, -3 ... when that name is taken. make: it
    is created here, in one step, so two runs that start at the same moment never get the same folder (7.1)."""
    base = timestamp()
    name, n = base, 2
    while True:
        full = os.path.join(root, name)
        if not make:
            if not os.path.exists(full):
                return full
        else:
            try:
                ensure_dir(root)
                os.mkdir(full)
                return full
            except OSError as exc:
                if exc.errno != errno.EEXIST or n > 999:
                    raise UakError("cannot create %s: %s" % (full, exc), EXIT_ENV)
        name = "%s-%d" % (base, n)
        n += 1


def _new_log_path(folder, log_name, make=True):
    """<folder>/<log_name>-<time>.log, with -2, -3 ... when that file exists; made empty here in one step (7.1: two
    runs in one second wrote into the same log)."""
    base = "%s-%s" % (log_name, timestamp())
    name, n = base, 2
    while True:
        full = os.path.join(folder, name + ".log")
        if not make:
            if not os.path.exists(full):
                return full
        else:
            try:
                ensure_dir(folder)
                os.close(os.open(full, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return full
            except OSError as exc:
                if exc.errno != errno.EEXIST or n > 999:
                    raise UakError("cannot create %s: %s" % (full, exc), EXIT_ENV)
        name = "%s-%d" % (base, n)
        n += 1


def _backup_index(project):
    return os.path.join(backups_root(project), "index.jsonl")


_BACKUP_TRANSIENT_WINERRORS = (5, 32, 33)    # ACCESS_DENIED, SHARING_VIOLATION, LOCK_VIOLATION


def _backup_io_retry(fn, retries=4, delay=0.15):
    """Run a backup file I/O step, retrying briefly on transient permission or Windows sharing locks."""
    for attempt in range(retries):
        try:
            return fn()
        except OSError as exc:
            transient = isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in _BACKUP_TRANSIENT_WINERRORS
            if not transient or attempt + 1 >= retries:
                raise
            time.sleep(delay * (attempt + 1))


def _backup_posix_mode(path):
    if IS_WINDOWS:
        return None
    try:
        return stat.S_IMODE(os.stat(path).st_mode) & 0o777
    except OSError:
        return None


def _backup_atomic_copy(src, dst, mode=None):
    """Copy `src` onto `dst` via a short temp file in dst's folder so a locked target is never half-written."""
    folder = os.path.dirname(dst) or "."
    _backup_io_retry(lambda: ensure_dir(folder))
    tmp = os.path.join(folder, ".uak-rst-%s.tmp" % uuid.uuid4().hex[:8])
    try:
        _backup_io_retry(lambda: shutil.copyfile(src, tmp))
        if os.path.exists(dst):
            try:
                shutil.copymode(dst, tmp)
            except OSError:
                pass
        elif not IS_WINDOWS and isinstance(mode, int) and not isinstance(mode, bool):
            try:
                os.chmod(tmp, (mode & 0o777) | stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass
        _backup_io_retry(lambda: os.replace(tmp, dst))
    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise


def _read_backup_index(project):
    out = []
    path = _backup_index(project)
    if not os.path.isfile(path):
        return out
    try:
        text = _backup_io_retry(lambda: read_text(path))
    except (OSError, IOError) as exc:
        raise UakError("cannot read snapshot index %s: %s" % (path, exc), EXIT_ENV,
                       hint="Close any program locking the snapshots folder or check folder permissions, then retry.")
    for line in text.splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict) or not _snapshot_belongs_to_project(project, obj):
            continue
        resolved = _resolve_backup_dest(project, obj)
        raw = str(obj.get("dest") or "")
        # Retain forged external files too so _snapshot_problem() explicitly refuses them instead of skipping silently.
        if (resolved and os.path.isfile(resolved)) or (raw and os.path.isfile(raw)):
            out.append(obj)
    return out


def _backups_keep(a=None):
    for value in (getattr(a, "keep", None), os.environ.get("UAK_BACKUPS_KEEP")):
        try:
            if value is not None and int(value) > 0:
                return int(value)
        except (TypeError, ValueError):
            pass
    return BACKUPS_KEEP


def _stamp_order_key(root, name):
    m = _STAMP_DIR_RX.match(name)
    try:
        mt = os.path.getmtime(os.path.join(root, name))
    except OSError:
        mt = 0.0
    if not m:
        return (mt, name, 0, 0, 0)
    base, n1, n2 = m.group(1), m.group(2), m.group(3)
    return (mt, base, int(n1 or 1), 1 if "-before-undo" in name else 0, int(n2 or 0))


def _prune_backups(project, keep=BACKUPS_KEEP, keep_stamp=None):
    """Keep the newest `keep` snapshot folders, and every folder of the current task when it started in the last two
    weeks (`uak backup --restore --task` needs each file's first snapshot of the task, however many came after)."""
    root = backups_root(project)
    try:
        stamps = [d for d in os.listdir(root)
                  if os.path.isdir(os.path.join(root, d)) and _STAMP_DIR_RX.match(d)] if os.path.isdir(root) else []
    except OSError:
        return
    stamps.sort(key=lambda d: _stamp_order_key(root, d))
    sess = load_session(project)
    started_ts = sess.get("task_started_ts")
    if not isinstance(started_ts, (int, float)) or isinstance(started_ts, bool):
        started_ts = _parse_iso(str(sess.get("task_started") or ""))
    # a task older than two weeks (nobody ran `uak start` since) protects nothing: the folder must not grow forever
    recent = started_ts is not None and time.time() - float(started_ts) < 14 * 86400
    for old in stamps[:-keep] if len(stamps) > keep else []:
        if keep_stamp and old == keep_stamp:
            continue
        if recent:
            try:
                if _dir_max_mtime(os.path.join(root, old)) >= float(started_ts):
                    continue
            except OSError:
                pass
        shutil.rmtree(os.path.join(root, old), ignore_errors=True)


def cmd_backup(ctx, a):
    p = ctx.project()
    root = backups_root(p)
    if a.list:
        entries = _read_backup_index(p)
        if a.files:
            wanted = [_backup_rel(p, f) for f in a.files]
            entries = [e for e in entries if any(_snapshot_of(e, rel, full) for rel, full in wanted)]
        entries.sort(key=_backup_entry_sort_key, reverse=True)
        if a.json:
            OUT.result({"root": root, "snapshots": entries})
            return EXIT_OK
        if not entries:
            OUT.text("No snapshots%s in %s" % (" of those files" if a.files else "", root))
            return EXIT_OK
        OUT.text("Snapshots in %s (newest first):" % root)
        for e in entries[:200]:
            OUT.text("  %s  %-60s %8s bytes  %s" % (e.get("t"), e.get("rel"), e.get("size"), e.get("stamp")))
        return EXIT_OK
    if a.restore:
        return _backup_restore(ctx, a, p)
    if not a.files:
        raise UakError("give the files to snapshot: uak backup <file> [<file>...]", EXIT_USAGE,
                       hint="Snapshot a checked-out file you or the human already changed before changing it again.")
    return _backup_take(p, a)


def _backup_snapshot_files(p, files, note="", keep=None):
    """Snapshot existing project files into a single new timestamped backup folder and append them to index.jsonl.
    Returns (stamp, done, keep). Raises UakError if any file is missing, outside the project, or cannot be copied."""
    root = backups_root(p)
    resolved_files = []
    seen = set()
    for f in files:
        rel, full = _backup_rel(p, f)
        key = norm_for_compare(rel)
        if key in seen:
            continue
        seen.add(key)
        if not os.path.isfile(full):
            raise UakError("not a file: %s" % f, EXIT_USAGE)
        resolved_files.append((f, rel, full))
    keep_n = keep if keep is not None else _backups_keep()
    if not resolved_files:
        return None, [], keep_n
    stamp = _new_stamp(root, make=not OUT.dry_run)
    created_stamp = not OUT.dry_run
    wt_prefix = _backup_worktree_prefix(p)
    proj_root_real = os.path.realpath(p.dir)
    in_wt = _backup_is_worktree(p)
    done = []
    lock_path = os.path.join(os.path.dirname(root), "backups.lock")
    for _f, rel, full in resolved_files:
        try:
            size = _backup_io_retry(lambda f_src=full: os.path.getsize(f_src))
        except (OSError, IOError) as exc:
            if created_stamp and not done:
                shutil.rmtree(os.path.join(root, stamp), ignore_errors=True)
            raise UakError("cannot snapshot %s: %s" % (rel, exc), EXIT_ENV,
                           hint="Close any program holding the file open (such as Unreal Editor) or check folder "
                                "permissions, then retry.")
        if size > BACKUP_WARN_MB * 1024 * 1024:
            OUT.warn("%s is %d MB; the snapshot takes as much disk" % (rel, size // (1024 * 1024)))
        rel_dest_parts = ([wt_prefix] if wt_prefix else []) + rel.split("/")
        dest_rel = "/".join([stamp] + rel_dest_parts)
        dest = os.path.join(root, stamp, *rel_dest_parts)
        announce(["copy", full, dest])
        if not OUT.dry_run:
            copied = False
            try:
                _backup_io_retry(lambda d=dest: ensure_dir(os.path.dirname(d)))
                # copyfile: a read-only (checked-in) source gives a writable copy
                _backup_io_retry(lambda f_src=full, d=dest: shutil.copyfile(f_src, d))
                copied = True
                fmode = _backup_posix_mode(full)
                if fmode is not None:
                    try:
                        os.chmod(dest, (fmode & 0o777) | stat.S_IRUSR | stat.S_IWUSR)
                    except OSError:
                        pass
                digest = _backup_io_retry(lambda d=dest: _file_sha256(d))
                rec = {"t": iso_now(), "ts": round(time.time(), 3), "stamp": stamp, "rel": rel,
                       "source": full, "dest": dest, "dest_rel": dest_rel, "size": size, "sha256": digest,
                       "project_root": proj_root_real}
                if in_wt:
                    rec["worktree"] = True
                if fmode is not None:
                    rec["mode"] = fmode
                if note:
                    rec["note"] = note
                line = json.dumps(rec, sort_keys=True) + "\n"
                def _append_idx(ln=line):
                    with _LocalLock(lock_path, timeout=10.0, best_effort=True, cleanup=True):
                        with open(_backup_index(p), "a", encoding="utf-8") as idx:
                            idx.write(ln)
                _backup_io_retry(_append_idx)
            except (OSError, IOError) as exc:
                if copied:
                    try:
                        os.remove(dest)
                    except OSError:
                        pass
                if created_stamp and not done:
                    shutil.rmtree(os.path.join(root, stamp), ignore_errors=True)
                raise UakError("cannot snapshot %s: %s" % (rel, exc), EXIT_ENV,
                               hint="Close any program holding the file open (such as Unreal Editor) or check folder "
                                    "permissions, then retry.")
        done.append({"file": rel, "snapshot": dest, "size": size})
    if not OUT.dry_run:
        with _LocalLock(lock_path, timeout=10.0, best_effort=True, cleanup=True):
            _prune_backups(p, keep_n, keep_stamp=stamp)
    return stamp, done, keep_n


def _backup_take(p, a):
    stamp, done, keep = _backup_snapshot_files(p, a.files, keep=_backups_keep(a))
    if a.json:
        OUT.result({"ok": True, "stamp": stamp, "snapshots": done, "keep": keep})
    else:
        for d in done:
            OUT.text("snapshot  %s  ->  %s" % (d["file"], d["snapshot"]))
        OUT.text("Restore with: uak backup --restore <file> [--stamp %s]. Snapshots are machine-local (not in "
                 "version control); every snapshot of the current task is kept (up to two weeks), older ones down to "
                 "the newest %d folders (--keep N or UAK_BACKUPS_KEEP)." % (stamp, keep))
    return EXIT_OK


def _read_backup_index_raw(project):
    """Every snapshot line of the index for this project/worktree, also those whose file was pruned since."""
    out = []
    path = _backup_index(project)
    if os.path.isfile(path):
        try:
            text = _backup_io_retry(lambda: read_text(path))
        except (OSError, IOError) as exc:
            raise UakError("cannot read snapshot index %s: %s" % (path, exc), EXIT_ENV,
                           hint="Close any program locking the snapshots folder or check folder permissions, then retry.")
        for line in text.splitlines():
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict) and obj.get("rel") and _snapshot_belongs_to_project(project, obj):
                out.append(obj)
    return out


def _backup_restore_task(ctx, a, p):
    """Put back every file snapshotted during the current task, each to its earliest snapshot of the task (its state
    before the task first changed it). The current versions are snapshotted first, so the undo can be undone."""
    session = load_session(p)
    since = session.get("task_started")
    if not since:
        raise UakError("no task has been started on this machine (uak start or uak touched --new-task)", EXIT_USAGE)
    if a.files or a.stamp:
        raise UakError("--task restores every file of the task: give no files and no --stamp", EXIT_USAGE)
    since_ts = session.get("task_started_ts")

    def in_task(e):
        """A line from this task: by the precise times where both have one (7.0), else by the second."""
        if isinstance(since_ts, (int, float)) and isinstance(e.get("ts"), (int, float)):
            return e["ts"] >= since_ts
        return str(e.get("t", "")) >= since

    def before(a, b):
        """Line a came before line b (by the precise times where both have one)."""
        if isinstance(a.get("ts"), (int, float)) and isinstance(b.get("ts"), (int, float)):
            return a["ts"] < b["ts"]
        return str(a.get("t", "")) < str(b.get("t", ""))
    earliest = {}
    # a safety snapshot an earlier undo took is no state of this task (6.9: one taken in the second the task began
    # counted as the task's first snapshot of its file)
    for e in sorted((e for e in _read_backup_index_raw(p) if in_task(e) and e.get("note") != "before task undo"),
                    key=_backup_entry_sort_key):
        earliest.setdefault(e["rel"], e)
    outside_source = {rel: e["source"] for rel, e in earliest.items() if rel.startswith("_outside_/") and e.get("source")}

    def key_of(path):
        if path in outside_source:              # a log line written by an older single-file restore
            path = outside_source[path]
        return os.path.normcase(os.path.realpath(path)).replace(os.sep, "/") if os.path.isabs(path) else path

    snap_key = {rel: (key_of(e["source"]) if rel.startswith("_outside_/") and e.get("source") else rel)
                for rel, e in earliest.items()}
    changed, first_change = [], {}
    for e in read_touched(p):
        if in_task(e) and e.get("event") == "post-tool" and e.get("kind") == "edit" \
                and e.get("tool") != "backup --restore --task" and _snapshot_belongs_to_project(p, e):
            for rel in e.get("paths") or []:
                k = key_of(rel)
                if k not in first_change and not rel.lower().startswith("agentkit/.local/"):
                    changed.append(rel)
                    first_change[k] = e
    snapshotted = set(snap_key.values())
    no_snapshot = [rel for rel in changed if key_of(rel) not in snapshotted]
    hooks_log_exists, no_hooks = hook_coverage(p)
    editor_open = None
    plan, refused = [], []
    for rel in sorted(earliest):
        snap = earliest[rel]
        if rel.startswith("_outside_/") and snap.get("source"):
            full = snap["source"]               # a file outside the project: back where it was snapshotted from
        else:
            full = os.path.join(p.dir, *rel.split("/"))
        change = first_change.get(snap_key[rel])
        changed_at = str(change.get("t", "")) if change else ""
        shown = full if rel.startswith("_outside_/") else rel
        if change and before(change, snap):
            way_back = ("version control has that: the human's call" if project_vcs_kind(p) != "none"
                        else "without version control that state is gone")
            refused.append((rel, "changed at %s, before its first snapshot at %s: that snapshot is not its state "
                                 "before the task (%s). To go back to the snapshot anyway: uak backup --restore %s "
                                 "--stamp %s" % (changed_at, snap.get("t"), way_back, _shell_quote(shown),
                                                 snap.get("stamp"))))
            continue
        snap_dest = _resolve_backup_dest(p, snap)
        raw_dest = str(snap.get("dest") or "")
        if not (snap_dest and os.path.isfile(snap_dest)) and not (raw_dest and os.path.isfile(raw_dest)):
            name = _shell_quote(snap["source"] if rel.startswith("_outside_/") and snap.get("source") else rel)
            refused.append((rel, "its first snapshot of this task was pruned (--keep): pick a later one with "
                                 "`uak backup --list %s` and `--restore %s --stamp STAMP`, or use version control"
                                 % (name, name)))
            continue
        problem = _snapshot_problem(p, snap)
        if problem:
            refused.append((rel, problem))
            continue
        if os.path.splitext(full)[1].lower() in BINARY_ASSET_EXTS and not a.force:
            if editor_open is None:
                editor_open = editor_state(p).running
            if editor_open:
                refused.append((rel, "a binary asset while the editor has the project open (save and close it, "
                                     "or --force)"))
                continue
        try:
            exists = os.path.exists(full)
            readonly = exists and not (os.stat(full).st_mode & stat.S_IWUSR)
        except OSError as exc:
            refused.append((rel, "cannot be checked (%s)" % exc))
            continue
        if readonly:
            refused.append((rel, "read-only, not opened in version control (Perforce: `p4 edit` it first)"))
            continue
        plan.append((rel, full, snap, snap_dest))
    task_name = session.get("task_name") or ""
    if not a.json:
        OUT.text("Undoing task %s (started %s)%s." % ("'%s'" % task_name if task_name else "(no name)", since,
                                                      "; dry run, nothing changes" if OUT.dry_run else ""))
        started = since_ts if isinstance(since_ts, (int, float)) and not isinstance(since_ts, bool) else _parse_iso(since)
        if not task_name or (started is not None and time.time() - started > 86400):
            OUT.text("Check that this is the task you mean: %s. A task begins with `uak start`."
                     % ("it has no name" if not task_name else "it began more than a day ago"))
        lost = touched_dropped([e for e in read_touched(p) if in_task(e)])
        if lost:
            # 7.1
            OUT.text("This task is so long that the %d oldest lines of its list of touched files were dropped: a "
                     "file changed early in the task may go back to a snapshot that already holds the task's first "
                     "change. Check the result with version control." % lost)
        if not hooks_log_exists:
            why = no_hooks_why(p)
            OUT.text("%s, so nothing records when files first changed: each file goes back to its first snapshot "
                     "of the task, which may already include the task's first change." % (why[:1].upper() + why[1:]))
        elif no_hooks:
            OUT.text("%s no hooks, so nothing records when a file first changed there: a file changed in %s "
                     "goes back to its first snapshot of the task, which may already include the task's first "
                     "change." % ("%s has" % no_hooks[0] if len(no_hooks) == 1 else "%s have" % ", ".join(no_hooks),
                                  "that agent" if len(no_hooks) == 1 else "one of those agents"))
    safety = None
    if plan and not OUT.dry_run:
        root = backups_root(p)
        safety = _new_stamp(root, make=True, suffix="-before-undo")
        lock_path = os.path.join(os.path.dirname(root), "backups.lock")
        wt_prefix = _backup_worktree_prefix(p)
        proj_root_real = os.path.realpath(p.dir)
        in_wt = _backup_is_worktree(p)
        safety_written = 0
        try:
            for rel, full, _snap, _sdest in plan:
                if not os.path.isfile(full):
                    continue
                rel_dest_parts = ([wt_prefix] if wt_prefix else []) + rel.split("/")
                dest_rel = "/".join([safety] + rel_dest_parts)
                dest = os.path.join(root, safety, *rel_dest_parts)
                _backup_io_retry(lambda d=dest: ensure_dir(os.path.dirname(d)))
                _backup_io_retry(lambda f_src=full, d=dest: shutil.copyfile(f_src, d))
                fmode = _backup_posix_mode(full)
                if fmode is not None:
                    try:
                        os.chmod(dest, (fmode & 0o777) | stat.S_IRUSR | stat.S_IWUSR)
                    except OSError:
                        pass
                fsize = _backup_io_retry(lambda f_src=full: os.path.getsize(f_src))
                digest = _backup_io_retry(lambda d=dest: _file_sha256(d))
                rec = {"t": iso_now(), "ts": round(time.time(), 3), "stamp": safety, "rel": rel,
                       "source": full, "dest": dest, "dest_rel": dest_rel, "size": fsize, "sha256": digest,
                       "note": "before task undo", "project_root": proj_root_real}
                if in_wt:
                    rec["worktree"] = True
                if fmode is not None:
                    rec["mode"] = fmode
                line = json.dumps(rec, sort_keys=True) + "\n"
                def _append_safety(ln=line):
                    with _LocalLock(lock_path, timeout=10.0, best_effort=True, cleanup=True):
                        with open(_backup_index(p), "a", encoding="utf-8") as idx:
                            idx.write(ln)
                _backup_io_retry(_append_safety)
                safety_written += 1
        except (OSError, IOError) as exc:
            if not safety_written:
                shutil.rmtree(os.path.join(root, safety), ignore_errors=True)
            raise UakError("cannot write safety snapshot before task undo: %s" % exc, EXIT_ENV,
                           hint="Close any program holding the file open (such as Unreal Editor) or check folder "
                                "permissions, then retry.")
    restored = []
    for rel, full, snap, snap_dest in plan:
        announce(["copy", snap_dest, full])
        if not OUT.dry_run:
            try:
                _backup_atomic_copy(snap_dest, full, mode=snap.get("mode"))
            except (OSError, IOError) as exc:
                refused.append((rel, "could not be written (%s); the current version is in %s" % (exc, safety)))
                continue
            try:
                append_touched(p, {"t": iso_now(), "event": "post-tool", "agent": "uak", "who": "uak backup",
                                   "tool": "backup --restore --task", "kind": "edit", "paths": [rel], "session": ""})
            except (OSError, IOError):
                pass
        restored.append({"file": rel, "from": snap_dest, "stamp": snap.get("stamp")})
    data = {"ok": not refused, "task": task_name, "task_started": since, "restored": restored,
            "hooks": hooks_log_exists, "safety_snapshot": safety,
            "refused": [{"file": r, "why": w} for r, w in refused], "no_snapshot": no_snapshot,
            "dry_run": bool(OUT.dry_run)}
    if a.json:
        OUT.result(data)
    else:
        verb = "would restore" if OUT.dry_run else "restored"
        if not earliest:
            OUT.text("No snapshots were taken during this task (since %s): nothing to put back." % since)
        for r in restored:
            OUT.text("%s  %s  <-  %s" % (verb, r["file"], r["from"]))
        if safety:
            OUT.text("The versions before this undo are in snapshot %s (`uak backup --list`), so the undo can be "
                     "undone." % safety)
        for rel, why in refused:
            OUT.text("refused   %s: %s" % (rel, why))
        if no_snapshot:
            OUT.text("Changed during this task but never snapshotted (created by the task, or changed without a "
                     "snapshot); left as they are, version control is the way back (the human's call):")
            for rel in no_snapshot[:60]:
                OUT.text("  %s" % rel)
    return EXIT_FAIL if refused else EXIT_OK


def _backup_restore(ctx, a, p):
    if getattr(a, "task", False):
        return _backup_restore_task(ctx, a, p)
    if not a.files:
        raise UakError("give the file(s) to restore: uak backup --restore <file> [--stamp <stamp>]", EXIT_USAGE)
    entries = _read_backup_index(p)
    restored = []
    for f in a.files:
        rel, full = _backup_rel(p, f)
        cands = [e for e in entries if _snapshot_of(e, rel, full) and (not a.stamp or e.get("stamp") == a.stamp)]
        if not cands:
            raise UakError("no snapshot of %s%s" % (rel, " at stamp %s" % a.stamp if a.stamp else ""), EXIT_USAGE,
                           hint="uak backup --list %s" % f)
        snap = sorted(cands, key=_backup_entry_sort_key)[-1]
        problem = _snapshot_problem(p, snap)
        if problem:
            raise UakError("cannot restore %s from snapshot %s: %s" % (rel, snap.get("stamp"), problem), EXIT_FAIL,
                           hint="uak backup --list %s shows the other snapshots of it" % f)
        snap_dest = _resolve_backup_dest(p, snap)
        ext = os.path.splitext(full)[1].lower()
        if ext in BINARY_ASSET_EXTS and not a.force:
            st = editor_state(p)
            if st.running:
                raise UakError("%s is a binary asset and the editor has this project open: restoring it on disk "
                               "under the editor corrupts its view of the package" % rel, EXIT_USAGE,
                               hint="Close the editor (`uak editor close`, or ask the human to save and close it / "
                                    "revert the asset in the editor), then restore; --force overrides.")
        # the mode bits, not os.access: Perforce marks unopened files read-only, and an administrator account could
        # write through that bit, which is exactly what must not happen
        try:
            exists = os.path.exists(full)
            readonly = exists and not (os.stat(full).st_mode & stat.S_IWUSR)
        except OSError as exc:
            raise UakError("cannot restore %s: %s" % (rel, exc), EXIT_ENV,
                           hint="Close any program holding the file open (such as Unreal Editor) or check folder "
                                "permissions, then retry.")
        if readonly:
            raise UakError("%s is read-only (not opened in version control); uak never clears the read-only bit"
                           % rel, EXIT_USAGE, hint="Open it first (Perforce: `p4 edit`), then restore.")
        announce(["copy", snap_dest, full])
        if not OUT.dry_run:
            try:
                _backup_atomic_copy(snap_dest, full, mode=snap.get("mode"))
            except (OSError, IOError) as exc:
                raise UakError("cannot restore %s: %s" % (rel, exc), EXIT_ENV,
                               hint="Close any program holding the file open (such as Unreal Editor) or check folder "
                                    "permissions, then retry.")
            try:
                append_touched(p, {"t": iso_now(), "event": "post-tool", "agent": "uak", "who": "uak backup",
                                   "tool": "backup --restore", "kind": "edit", "session": "",
                                   "paths": [full.replace(os.sep, "/") if rel.startswith("_outside_/") else rel]})
            except (OSError, IOError):
                pass
        restored.append({"file": rel, "from": snap_dest, "stamp": snap.get("stamp")})
    if a.json:
        OUT.result({"ok": True, "restored": restored})
    else:
        for r in restored:
            OUT.text("restored  %s  <-  %s" % (r["file"], r["from"]))
    return EXIT_OK


