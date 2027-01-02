"""10.0 (experimental), the owner: "Is there any way to make there be a companion app that shows what the overlay
shows? Including the plans, it just needs to see connected sessions. For now this can just be an iOS app."

A phone view of the app's open project tabs. The app serves one small web page on the local network; the iPhone
opens it in Safari and "Add to Home Screen" makes it an app of its own (full screen, its own icon). A native app from
the App Store needs a Mac with Xcode and an Apple developer account: this needs neither.

How it is kept safe:
- off until the owner switches it on (the app's corner menu), and then only reachable on the local network;
- every answer with data needs the pairing code (128 random bits, in the address the QR code holds);
- it only reads: the server answers GET and nothing else, and has no request that changes anything;
- the page writes every text it shows as text (textContent), never as HTML: what an agent wrote cannot become a
  script on the phone.
It is plain HTTP: someone on the same network who can listen to it can read what the page shows and the code. That
is said where it is switched on.

Parts: `qr_matrix` (a QR code, for the address), `Hub` (the server and the latest picture), `tab_doc` / `app_doc`
(the picture: what each open tab's overlay shows), `PAGE` (the page). Standard library only. Nothing of Tk is
touched from the server's threads: the app's own round builds the picture (`Hub.publish`) and the server hands out
that text."""

import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import struct
import subprocess
import threading
import time
import zlib

DEFAULT_PORT = 8787
PORT_TRIES = 20
STATE_MAX = 512 * 1024          # a picture larger than this is cut down (the lists are shortened)
SEEN_FRESH = 20.0               # a phone that asked in the last seconds counts as connected


# -- QR code ----------------------------------------------------------------------------------------------------------
# Byte mode, error correction level M, versions 1 to 9 (up to 180 bytes: an address with the code is about 60).
# ISO/IEC 18004: data codewords, error codewords per block, and the blocks as (count, data codewords) pairs.
_QR_M = {1: (16, 10, ((1, 16),)), 2: (28, 16, ((1, 28),)), 3: (44, 26, ((1, 44),)), 4: (64, 18, ((2, 32),)),
         5: (86, 24, ((2, 43),)), 6: (108, 16, ((4, 27),)), 7: (124, 18, ((4, 31),)),
         8: (154, 22, ((2, 38), (2, 39))), 9: (182, 22, ((3, 36), (2, 37)))}
_QR_ALIGN = {1: (), 2: (6, 18), 3: (6, 22), 4: (6, 26), 5: (6, 30), 6: (6, 34), 7: (6, 22, 38), 8: (6, 24, 42),
             9: (6, 26, 46)}
_GF_EXP, _GF_LOG = [0] * 512, [0] * 256


def _gf_init():
    x = 1
    for i in range(255):
        _GF_EXP[i], _GF_LOG[x] = x, i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        _GF_EXP[i] = _GF_EXP[i - 255]


_gf_init()


def _rs_remainder(data, n):
    """The n error correction codewords of `data` (Reed-Solomon over GF(256), generator of degree n)."""
    gen = [1]
    for i in range(n):
        nxt = [0] * (len(gen) + 1)
        for j, g in enumerate(gen):
            nxt[j] ^= g
            if g:
                nxt[j + 1] ^= _GF_EXP[_GF_LOG[g] + i]
        gen = nxt
    rem = [0] * n
    for byte in data:
        factor = byte ^ rem[0]
        rem = rem[1:] + [0]
        if factor:
            for j in range(n):
                if gen[j + 1]:
                    rem[j] ^= _GF_EXP[_GF_LOG[gen[j + 1]] + _GF_LOG[factor]]
    return rem


def _bch(value, bits, poly):
    """value followed by its BCH check bits (format information: 5+10 bits, version information: 6+12)."""
    width = poly.bit_length() - 1
    rem = value << width
    for i in range(bits - 1, -1, -1):
        if rem & (1 << (i + width)):
            rem ^= poly << i
    return (value << width) | rem


def qr_codewords(data, version):
    """The final codeword sequence of version `version` for the bytes `data`: data blocks interleaved, then the
    error correction blocks interleaved."""
    total, ec, groups = _QR_M[version]
    bits = "0100" + format(len(data), "08b") + "".join(format(b, "08b") for b in data)
    bits += "0" * min(4, total * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    pad = (0xEC, 0x11)
    words += [pad[i % 2] for i in range(total - len(words))]
    blocks, at = [], 0
    for count, size in groups:
        for _ in range(count):
            blocks.append(words[at:at + size])
            at += size
    eccs = [_rs_remainder(b, ec) for b in blocks]
    out = []
    for i in range(max(len(b) for b in blocks)):
        out += [b[i] for b in blocks if i < len(b)]
    for i in range(ec):
        out += [e[i] for e in eccs]
    return out


def _qr_mask(mask, r, c):
    return (((r + c) % 2 == 0), (r % 2 == 0), (c % 3 == 0), ((r + c) % 3 == 0), ((r // 2 + c // 3) % 2 == 0),
            ((r * c) % 2 + (r * c) % 3 == 0), (((r * c) % 2 + (r * c) % 3) % 2 == 0),
            (((r + c) % 2 + (r * c) % 3) % 2 == 0))[mask]


def _qr_penalty(m):
    n, score = len(m), 0
    for rows in (m, [list(col) for col in zip(*m)]):
        for row in rows:
            run = 1
            for i in range(1, n):
                if row[i] == row[i - 1]:
                    run += 1
                else:
                    score += run - 2 if run >= 5 else 0
                    run = 1
            score += run - 2 if run >= 5 else 0
            text = "".join("1" if x else "0" for x in row)
            score += 40 * (text.count("10111010000") + text.count("00001011101"))
    for r in range(n - 1):
        for c in range(n - 1):
            if m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1]:
                score += 3
    dark = sum(sum(1 for x in row if x) for row in m)
    score += 10 * (abs(dark * 20 - n * n * 10) // (n * n))
    return score


def qr_matrix(data):
    """A QR code for `data` (bytes or text): its modules as rows of True (dark) and False, without the quiet zone
    around it. ValueError when the data is longer than version 9 holds (180 bytes)."""
    if not isinstance(data, bytes):
        data = str(data).encode("utf-8")
    version = next((v for v in sorted(_QR_M) if len(data) + 2 <= _QR_M[v][0]), None)
    if version is None:
        raise ValueError("too long for this QR code (%d bytes, at most 180)" % len(data))
    n = 17 + 4 * version
    m = [[False] * n for _ in range(n)]
    fixed = [[False] * n for _ in range(n)]         # function patterns: not data, not masked

    def put(r, c, dark):
        m[r][c], fixed[r][c] = bool(dark), True
    for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):                 # the three finders, with their white rim
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if 0 <= r < n and 0 <= c < n:
                    inside = 0 <= dr <= 6 and 0 <= dc <= 6
                    put(r, c, inside and (dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)))
    centers = _QR_ALIGN[version]
    for r0 in centers:                                              # alignment patterns, not over a finder
        for c0 in centers:
            if (r0 < 9 and c0 < 9) or (r0 < 9 and c0 > n - 10) or (r0 > n - 10 and c0 < 9):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    put(r0 + dr, c0 + dc, max(abs(dr), abs(dc)) != 1)
    for i in range(8, n - 8):                                       # timing
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    put(n - 8, 8, True)                                             # the dark module
    for i in range(9):                                              # format information: kept free for now
        for r, c in ((8, i), (i, 8)):
            if not fixed[r][c]:
                put(r, c, False)
    for i in range(8):
        put(8, n - 1 - i, False)
        put(n - 1 - i, 8, m[n - 1 - i][8] if fixed[n - 1 - i][8] else False)
    if version >= 7:                                                # version information, twice
        info = _bch(version, 18, 0x1F25)
        for i in range(18):
            bit = bool((info >> i) & 1)
            put(i // 3, n - 11 + i % 3, bit)
            put(n - 11 + i % 3, i // 3, bit)
    words = qr_codewords(data, version)
    stream = [bool((w >> (7 - i)) & 1) for w in words for i in range(8)]
    at, upward, col = 0, True, n - 1
    while col > 0:                                                  # two columns at a time, right to left, zigzag
        if col == 6:
            col -= 1
        for r in (range(n - 1, -1, -1) if upward else range(n)):
            for c in (col, col - 1):
                if not fixed[r][c]:
                    m[r][c] = stream[at] if at < len(stream) else False
                    at += 1
        upward, col = not upward, col - 2
    best = None
    for mask in range(8):
        trial = [[(m[r][c] ^ _qr_mask(mask, r, c)) if not fixed[r][c] else m[r][c] for c in range(n)]
                 for r in range(n)]
        fmt = _bch(mask, 15, 0x537) ^ 0x5412                        # level M is 00: the five bits are the mask
        for i in range(15):
            bit = bool((fmt >> (14 - i)) & 1)
            # first copy: around the top left finder; second: below the top right and right of the bottom left
            if i < 6:
                trial[8][i] = bit
            elif i == 6:
                trial[8][7] = bit
            elif i == 7:
                trial[8][8] = bit
            elif i == 8:
                trial[7][8] = bit
            else:
                trial[14 - i][8] = bit
            if i < 7:
                trial[n - 1 - i][8] = bit
            else:
                trial[8][n - 15 + i] = bit
        trial[n - 8][8] = True
        score = _qr_penalty(trial)
        if best is None or score < best[0]:
            best = (score, trial)
    return best[1]


# -- the picture: what each open tab's overlay shows ----------------------------------------------------------------------
def _hex(rgb):
    return "#%02x%02x%02x" % tuple(int(x) for x in rgb[:3])


def _text(value, limit):
    text = value if isinstance(value, str) else ("" if value is None else str(value))
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def feed_doc(ovmod, feed, now):
    """One session of an agent program as the overlay shows it: the headline (who, what, why), the request, the
    plan's steps, the latest actions, the team, the files and the last build and test."""
    v = feed.view(now)
    label = getattr(ovmod, "role_label", lambda w: str(w or "Director"))
    actor_label = getattr(feed, "actor_label", label)
    colors = getattr(ovmod, "KIND_COLORS", {})
    head_key = v.get("key") or v.get("who")
    doc = {"id": _text(getattr(feed, "session", "") or getattr(feed, "sid", "") or "", 80),
           "title": _text(feed.title() if hasattr(feed, "title") else "", 160), "task": _text(feed.task, 400),
           "started": _num(feed.task_started),
           "head": {"kind": str(v.get("kind") or ""), "who": actor_label(head_key), "what": _text(v.get("what"), 300),
                    "sub": _text(v.get("sub"), 300), "why": _text(v.get("why"), 400), "since": _num(v.get("since")),
                    "color": colors.get(v.get("kind")) or "#c6cad3"}}
    doc["plan"] = [{"text": _text(p.get("text"), 200), "status": str(p.get("status") or "pending"),
                    "by": label(p.get("by")) if p.get("by") else ""}
                   for p in list(feed.plan)[:60] if isinstance(p, dict)]

    def _clean_report(raw, fmt="text", limit=20000):
        text = str(raw or "")
        if str(fmt or "").lower() == "html" or "<html" in text[:200].lower():
            import re
            import html as _html
            text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", text)
            text = re.sub(r"(?i)<(?:br|/p|/div|/tr|/li|/h\d)\b[^>]*>", "\n", text)
            text = re.sub(r"<[^>]+>", " ", text)
            text = _html.unescape(text)
        lines = [" ".join(line.split()) for line in text.splitlines()]
        return _text("\n".join(x for x in lines if x), limit)

    raw_opts = getattr(feed, "plan_options", None) or []
    if isinstance(raw_opts, list) and len(raw_opts) >= 2:
        opts_out = []
        for o in raw_opts[:6]:
            if not isinstance(o, dict):
                continue
            osteps = []
            for st in (o.get("steps") or [])[:40]:
                if isinstance(st, dict):
                    osteps.append({"text": _text(st.get("text"), 200), "status": str(st.get("status") or "pending"),
                                   "by": label(st.get("by")) if st.get("by") else ""})
                elif isinstance(st, str) and st.strip():
                    osteps.append({"text": _text(st, 200), "status": "pending", "by": ""})
            rep_txt = _clean_report(o.get("report") or o.get("body") or "", limit=8000)
            entry = {"label": _text(o.get("label") or "Option", 40),
                     "title": _text(o.get("title") or o.get("label") or "Option", 160),
                     "recommended": bool(o.get("recommended")), "steps": osteps}
            if rep_txt:
                entry["report"] = rep_txt
            opts_out.append(entry)
        if len(opts_out) >= 2:
            doc["plan_options"] = opts_out
            doc["plan_opt_sel"] = max(0, min(len(opts_out) - 1, int(_num(getattr(feed, "plan_opt_sel", 0)))))
    steps = []
    raw_steps = list(feed.steps)
    raw_keys = feed.step_key_list() if hasattr(feed, "step_key_list") else [st[1] for st in raw_steps]
    for step, skey in list(zip(raw_steps, raw_keys))[-40:]:
        ts, who, kind, what = step[0], step[1], step[2], step[3]
        steps.append({"ts": _num(ts), "who": actor_label(skey or who), "kind": str(kind or ""),
                      "what": _text(what, 200), "why": _text(step[4] if len(step) > 4 else "", 300),
                      "color": colors.get(kind) or "#c6cad3"})
    doc["steps"] = steps
    active, worked = getattr(feed, "active", {}) or {}, getattr(feed, "worked", set()) or set()
    ephemeral = getattr(feed, "ephemeral", {}) or {}
    team = [{"name": _text(actor_label(k), 40), "active": k in active, "worked": True, "ephemeral": True}
            for k in sorted(ephemeral, key=lambda ek: (0 if ek in active else 1,
                                                       ephemeral[ek].get("started", 0.0)))[:24]]
    team.extend({"name": label(r), "active": r in active, "worked": r in worked}
                for r in list(getattr(feed, "roles", []) or [])[:40])
    doc["team"] = team
    files = sorted(((p, f) for p, f in dict(feed.files).items() if isinstance(f, dict)),
                   key=lambda x: -_num(x[1].get("ts")))[:80]
    doc["files"] = [{"path": _text(p, 200), "edit": int(_num(f.get("edit"))), "read": int(_num(f.get("read"))),
                     "who": _text(f.get("label") or (label(f.get("who")) if f.get("who") else ""), 40)}
                    for p, f in files]
    build, tests = feed.build, feed.tests
    if isinstance(build, dict):
        doc["build"] = {"ok": bool(build.get("ok")), "errors": int(_num(build.get("errors"))),
                        "ts": _num(build.get("ts"))}
    if isinstance(tests, dict):
        failed_n = int(_num(tests.get("failed")))
        passed_n = int(_num(tests.get("passed")))
        ok_flag = bool(tests.get("ok", failed_n == 0)) and failed_n == 0
        doc["tests"] = {"passed": passed_n, "failed": failed_n, "ok": ok_flag,
                        "ts": _num(tests.get("ts")), "names": [_text(x, 120) for x in (tests.get("names") or [])[:10]]}
    body = getattr(feed, "list_body", None)
    if isinstance(body, tuple) and len(body) == 2 and isinstance(body[1], str) and body[1].strip():
        doc["report"] = {"planned": bool(getattr(feed, "list_planned", False)),
                         "text": _clean_report(body[1], fmt=body[0], limit=20000)}
    return doc


def tab_doc(ovmod, name, board, now):
    """One open project tab: its state (the colour of its dot), and every session at work in it, the one the
    overlay shows first."""
    front = board.front()
    try:
        waiting = [f for f in board.waiting(now)]
    except Exception:  # noqa: BLE001
        waiting = []
    v = front.view(now)
    state = ovmod.status_state(v, bool(waiting))
    feeds = [front]
    for f in list(board.feeds.values()):
        if f is front or f in feeds:
            continue
        try:
            if f.working(board.last) or f.asks(now):
                feeds.append(f)
        except Exception:  # noqa: BLE001
            continue
    proj_id = getattr(board, "project_dir", None) or getattr(board, "dir", None) or getattr(board, "log_path", None)
    return {"id": _text(proj_id if isinstance(proj_id, str) else "", 200),
            "name": _text(name, 120), "state": state,
            "color": _hex(ovmod.STATE_COLORS.get(state, (128, 134, 148))),
            "waiting_else": bool(waiting), "sessions": [feed_doc(ovmod, f, now) for f in feeds[:8]]}


def app_doc(ovmod, tabs, version, now=None, pc=""):
    """Everything the phone shows: tabs is [(project name, the tab's Board)]. A tab whose picture cannot be made is
    named with that, never left out without a word."""
    now = now or time.time()
    projects = []
    for name, board in tabs:
        try:
            projects.append(tab_doc(ovmod, name, board, now))
        except Exception as exc:  # noqa: BLE001 - one tab never costs the others
            projects.append({"name": _text(name, 120), "state": "idle", "color": "#808694", "sessions": [],
                             "error": "%s: %s" % (type(exc).__name__, _text(str(exc), 200))})
    return {"version": str(version), "t": now, "pc": _text(pc, 80), "projects": projects}


def encode_doc(doc):
    """The picture as the bytes the server hands out; a picture that is too large loses its reports, then the
    older half of its lists."""
    data = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")
    for cut in ("report", "lists"):
        if len(data) <= STATE_MAX:
            break
        for p in doc.get("projects") or []:
            for s in p.get("sessions") or []:
                if cut == "report":
                    s.pop("report", None)
                    for opt in s.get("plan_options") or []:
                        if isinstance(opt, dict):
                            opt.pop("report", None)
                else:
                    for key in ("steps", "files", "plan"):
                        s[key] = (s.get(key) or [])[-15:] if key == "steps" else (s.get(key) or [])[:15]
        data = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")
    return data


# -- the server -------------------------------------------------------------------------------------------------------
def lan_ip():
    """This computer's address on the local network (the one a phone on the same Wi-Fi reaches), or 127.0.0.1.
    Nothing is sent: a UDP socket is only asked which address it would send from."""
    for target in ("10.255.255.255", "192.168.255.255", "8.8.8.8"):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((target, 1))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127.") and ip != "0.0.0.0":
                return ip
        except OSError:
            pass
        finally:
            s.close()
    return "127.0.0.1"


def new_token():
    return secrets.token_urlsafe(16)


# -- away from home ---------------------------------------------------------------------------------------------------
# The owner, right after the first build: "I want to get it running in not local WiFi". The server stays what it is;
# what changes is the ADDRESS the phone is given. Three ways to reach this computer:
#   "home"       its address on the local network (the same Wi-Fi);
#   "tailscale"  its address in the owner's Tailscale network: a private, encrypted link between their own devices
#                that works from anywhere (Tailscale gives each device an address in 100.64.0.0/10 and a name);
#   "custom"     any address the owner types: a tunnel's (https://name.trycloudflare.com), a domain of their own.
REACHES = ("home", "tailscale", "custom")
_TAILSCALE_PLACES = ("tailscale", r"C:\Program Files\Tailscale\tailscale.exe",
                     r"C:\Program Files (x86)\Tailscale\tailscale.exe",
                     "/Applications/Tailscale.app/Contents/MacOS/Tailscale", "/usr/bin/tailscale",
                     "/usr/local/bin/tailscale")


def ip_kind(ip):
    """What kind of IPv4 address this is: "tailscale" (100.64.0.0/10, the range Tailscale gives its devices),
    "home" (a private network's: 10.x, 172.16-31.x, 192.168.x), "local" (this computer only, or no network), else
    "public"."""
    try:
        a, b = [int(x) for x in str(ip).split(".")[:2]]
    except ValueError:
        return "local"
    if a == 127 or (a, b) == (169, 254) or a == 0:
        return "local"
    if a == 100 and 64 <= b <= 127:
        return "tailscale"
    if a == 10 or (a == 172 and 16 <= b <= 31) or (a, b) == (192, 168):
        return "home"
    return "public"


def tailscale_info(places=_TAILSCALE_PLACES, timeout=3.0):
    """This computer in the owner's Tailscale network: {"ip", "name", "running"}, or None when Tailscale is not
    installed (or does not answer). From `tailscale status --json` (its "Self": TailscaleIPs, DNSName; and
    BackendState). Call it from a thread of its own: the program may take a moment."""
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL, "timeout": timeout}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000        # no console window
    for exe in places:
        try:
            out = subprocess.run([exe, "status", "--json"], **kw).stdout
            doc = json.loads(out.decode("utf-8", "replace"))
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
        if not isinstance(doc, dict) or "BackendState" not in doc:
            continue
        me = doc.get("Self") if isinstance(doc.get("Self"), dict) else {}
        ips = [x for x in (me.get("TailscaleIPs") or []) if isinstance(x, str) and re.match(r"^\d+\.\d+\.\d+\.\d+$", x)]
        name = str(me.get("DNSName") or "").strip().rstrip(".")
        if not re.match(r"^[A-Za-z0-9.-]{1,253}$", name):
            name = ""
        state = str(doc.get("BackendState") or "")
        # "state" and "auth_url" as Tailscale names them (ipn/ipnstate: BackendState is NoState, NeedsLogin,
        # NeedsMachineAuth, Stopped, Starting or Running; AuthURL is the page to sign in on while one is asked for)
        return {"ip": ips[0] if ips else "", "name": name, "running": state == "Running" and bool(ips),
                "state": state, "auth_url": str(doc.get("AuthURL") or ""), "exe": exe}
    return None


# 10.0, the owner: "Can you add an auto install feature so I don't need to do anything on the pc?" What a program can
# do: have Windows install Tailscale (winget, Microsoft's package manager: it downloads Tailscale's own installer from
# pkgs.tailscale.com and checks it against the package list's SHA-256), start the sign-in and open its page, and wait
# until this computer is in the owner's Tailscale network. What no program can do for them: Windows' own question
# ("allow this app to make changes?") and signing in to their account.
# Sources (read 2026-12): microsoft/winget-pkgs, manifests/t/Tailscale/Tailscale (PackageIdentifier
# Tailscale.Tailscale, Scope machine, installed in %ProgramFiles%\Tailscale); tailscale/tailscale,
# cmd/tailscale/cli/up.go ("To authenticate, visit:" and the URL, on stderr) and ipn/ipnstate (status --json).
WINGET_INSTALL = ("install", "--id", "Tailscale.Tailscale", "--exact", "--source", "winget", "--silent",
                  "--accept-package-agreements", "--accept-source-agreements")
TAILSCALE_DOWNLOAD = "https://tailscale.com/download"
_AUTH_URL_RX = re.compile(r"https://[A-Za-z0-9.-]+(?::\d+)?/[A-Za-z0-9/_.~%-]*")


def find_winget():
    import shutil
    exe = shutil.which("winget")
    if exe:
        return exe
    local = os.environ.get("LOCALAPPDATA")
    exe = os.path.join(local, "Microsoft", "WindowsApps", "winget.exe") if local else ""
    return exe if exe and os.path.isfile(exe) else ""


class TailscaleSetup(object):
    """One run of "set Tailscale up on this PC", in a thread of its own. `state` is "idle", "installing", "signin",
    "done" or "failed"; `text` says in plain words what is going on or what the owner must do; `info` is
    tailscale_info's answer once it is done; `changed` is set whenever either changes (the app's round shows it).
    Nothing of Tk is touched here. opener: what opens a page in the browser (the tests give their own)."""

    def __init__(self, opener=None, places=_TAILSCALE_PLACES, winget=None, poll=1.5, limit=900.0, settle=90.0):
        self.opener, self.places, self.winget = opener, places, winget
        self.poll, self.limit, self.settle = poll, limit, settle
        self.state, self.text, self.info, self.changed = "idle", "", None, False
        self.opened = []            # the pages opened, in order
        self.thread = None

    def busy(self):
        return self.state in ("installing", "signin")

    def start(self):
        if self.busy():
            return False
        self._say("installing", "Looking for Tailscale on this PC...")
        self.thread = threading.Thread(target=self._safe_run, daemon=True)
        self.thread.start()
        return True

    def _say(self, state, text):
        self.state, self.text, self.changed = state, text, True

    def _open(self, url):
        """A page in the owner's browser: only an https address, each one once."""
        if not url.startswith("https://") or url in self.opened:
            return
        self.opened.append(url)
        try:
            if self.opener is not None:
                self.opener(url)
            else:
                import webbrowser
                webbrowser.open(url)
        except Exception:  # noqa: BLE001 - the address is in the text all the same
            pass

    def _safe_run(self):
        try:
            self._run()
        except Exception as exc:  # noqa: BLE001
            self._say("failed", "Setting Tailscale up went wrong (%s: %s). Install it from %s and sign in, then "
                                "click \"Look again\"." % (type(exc).__name__, exc, TAILSCALE_DOWNLOAD))

    def _run(self):
        kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000
        info = tailscale_info(self.places)
        if info is None:
            winget = self.winget if self.winget is not None else find_winget()
            why = "this Windows has no winget (Microsoft's \"App Installer\")"
            if winget:
                self._say("installing", "Installing Tailscale (Windows downloads it from Tailscale). Windows will "
                                        "ask whether to allow changes: click Yes. This can take a few minutes.")
                code = None
                try:
                    done = subprocess.run([winget] + list(WINGET_INSTALL), timeout=1200, **kw)
                    code = done.returncode
                    tail = done.stdout.decode("utf-8", "replace").strip().splitlines()[-1:] if done.stdout else []
                    why = "winget ended with code %s%s" % (done.returncode, ": " + tail[0][:160] if tail else "")
                except (OSError, subprocess.SubprocessError) as exc:
                    why = "winget could not run (%s)" % (str(exc) or type(exc).__name__)
                # its service needs a moment after an install; after a refusal one more look is enough
                end = time.time() + (self.settle if code == 0 else 3 * self.poll)
                while info is None and time.time() < end:
                    info = tailscale_info(self.places)
                    if info is None:
                        time.sleep(self.poll)
            if info is None:
                self._open(TAILSCALE_DOWNLOAD)
                return self._say("failed", "Windows could not install Tailscale by itself (%s). Its download page "
                                           "is open in your browser: install it there, sign in, then click \"Look "
                                           "again\"." % why)
        if info.get("running"):
            self.info = info
            return self._say("done", "Tailscale is on. This PC is %s." % (info.get("name") or info.get("ip")))
        self._say("signin", "Starting Tailscale's sign-in...")
        exe = info.get("exe") or "tailscale"
        gui = os.path.join(os.path.dirname(exe), "tailscale-ipn.exe")
        if os.name == "nt" and os.path.isfile(gui):
            try:                    # Tailscale's own program by the clock: it keeps the connection for this user
                subprocess.Popen([gui], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, creationflags=0x00000008 | 0x00000200)
            except OSError:
                pass
        said = []
        limit_s = max(0.2, min(900.0, float(self.limit)))
        timeout_arg = max(1, min(900, int(limit_s) + (1 if limit_s > int(limit_s) else 0)))
        try:
            proc = subprocess.Popen([exe, "up", "--timeout=%ds" % timeout_arg], **kw)
        except OSError as exc:
            return self._say("failed", "Tailscale is installed but its sign-in could not be started (%s). Open "
                                       "Tailscale from the Start menu, sign in, then click \"Look again\"." % exc)

        def read():
            try:
                for raw in iter(proc.stdout.readline, b""):
                    said.append(raw.decode("utf-8", "replace"))
            except (OSError, ValueError):
                pass
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        end = time.time() + limit_s
        waiting_text = ("Sign in to Tailscale in the browser page that opened (you can create a free account "
                        "there). This window goes on by itself when that is done.")
        try:
            while time.time() < end:
                rem = max(0.5, min(3.0, end - time.time()))
                info = tailscale_info(self.places, timeout=rem) or info
                if info.get("running"):
                    self.info = info
                    return self._say("done", "Tailscale is on. This PC is %s." % (info.get("name") or info.get("ip")))
                url = info.get("auth_url") or ""
                if not url:
                    text = "".join(said)
                    at = text.find("To authenticate, visit:")
                    m = _AUTH_URL_RX.search(text, at) if at >= 0 else None
                    url = m.group(0) if m else ""
                if url and _AUTH_URL_RX.match(url):
                    first = url not in self.opened
                    self._open(url)
                    if first or self.text != waiting_text:
                        self._say("signin", waiting_text)
                elif info.get("state") == "NeedsMachineAuth" and "approv" not in self.text:
                    self._say("signin", "Signed in. Your Tailscale network wants this PC approved by its "
                                        "administrator (the Machines page of Tailscale's admin console).")
                if proc.poll() is not None and proc.returncode != 0 and not url:
                    time.sleep(min(self.poll, max(0.05, end - time.time())))
                    info = tailscale_info(self.places, timeout=max(0.5, min(3.0, end - time.time()))) or info
                    if info.get("running"):
                        continue
                    last = [x.strip() for x in said if x.strip()][-1:] or ["no message"]
                    return self._say("failed", "Tailscale did not start its sign-in (%s). Open Tailscale from the "
                                               "Start menu, sign in, then click \"Look again\"." % last[0][:200])
                time.sleep(min(self.poll, max(0.05, end - time.time())))
            self._say("failed", "Tailscale's sign-in was not finished in time. Click \"Set up Tailscale on this PC\" to "
                                "try again.")
        finally:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=2)
                except (OSError, subprocess.SubprocessError):
                    try:
                        proc.kill()
                        proc.wait(timeout=2)
                    except (OSError, subprocess.SubprocessError):
                        pass
            else:
                try:
                    proc.wait(timeout=1)
                except (OSError, subprocess.SubprocessError):
                    pass
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except OSError:
                pass


def base_private(base):
    """True when what goes to this address is not open to others on the way: https, or an address that stays in
    the owner's own networks (a home network's, Tailscale's, a name without a dot or in .local/.lan/.ts.net)."""
    if base.startswith("https://"):
        return True
    rest = base.split("//", 1)[-1]
    if rest.startswith("["):
        host = rest[1:].split("]", 1)[0].lower()
        try:
            import ipaddress
            ip = ipaddress.ip_address(host)
            return bool(ip.is_loopback or ip.is_private or ip.is_link_local)
        except ValueError:
            return False
    host = rest.rsplit(":", 1)[0].lower()
    if re.match(r"^\d+\.\d+\.\d+\.\d+$", host):
        return ip_kind(host) in ("home", "tailscale", "local")
    return bool(host) and ("." not in host or host.endswith((".local", ".lan", ".ts.net", ".home.arpa")))


def normalize_base(text, port):
    """The start of the phone's address from what the owner typed: "https://name.example" stays; a bare name or
    address gets http:// and the server's port ("100.101.102.103" -> "http://100.101.102.103:8787"); a path, a
    question mark or anything that is no address is refused (ValueError)."""
    text = str(text or "").strip().rstrip("/")
    m = re.match(r"^(?:(https?)://)?(\[[0-9A-Fa-f:]+\]|[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?)(?::(\d{1,5}))?$",
                 text)
    if not m:
        raise ValueError("not an address (for example https://name.trycloudflare.com or 100.101.102.103)")
    scheme, host, given = m.group(1), m.group(2), m.group(3)
    if given and not 0 < int(given) < 65536:
        raise ValueError("no such port")
    if scheme:
        return "%s://%s%s" % (scheme.lower(), host, ":" + given if given else "")
    return "http://%s:%s" % (host, given or port)


def icon_png(size=180):
    """The app's picture on the phone's home screen: the overlay's dark ground with the blue "at work" dot and its
    white rim. A PNG made here (no picture file to ship)."""
    cx = cy = (size - 1) / 2.0
    r_out, r_in = size * 0.30, size * 0.235
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            shade = 0x19 + int(10 * (1 - y / float(size)))
            bg = (shade, shade + 3, shade + 13)
            if d <= r_in - 0.5:
                px = (90, 169, 255)
            elif d <= r_out - 0.5:
                px = (255, 255, 255)
            elif d <= r_out + 0.5:
                a = r_out + 0.5 - d
                px = tuple(int(255 * a + bg[i] * (1 - a)) for i in range(3))
            else:
                px = bg
            row += bytes(px)
        rows.append(bytes(row))

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


class Hub(object):
    """The server and the latest picture. The app's round calls `publish`; the server's threads hand that text out
    to a phone that names the pairing code. Nothing here touches Tk."""

    def __init__(self, token=None, port=DEFAULT_PORT, host="0.0.0.0"):
        self.token = token or new_token()
        self.port, self.host = int(port or DEFAULT_PORT), host
        self.lock = threading.Lock()
        self.state = b'{"projects":[],"starting":true}'
        self.tag = ""
        self.seen = 0.0             # when a phone last asked with the right code
        self.refused = 0            # requests with a wrong or missing code
        self.server = self.thread = None
        self.icon = None

    # the app's side
    def publish(self, doc):
        """The picture, with a mark of what it shows ("tag": the same picture has the same mark, whenever it was
        made). A phone that names the mark it has gets a few bytes back while nothing changed: away from home every
        answer is mobile data."""
        body = dict(doc)
        body.pop("t", None)
        body.pop("tag", None)
        tag = hashlib.sha1(json.dumps(body, sort_keys=True, ensure_ascii=True).encode("ascii", "replace")).hexdigest()[:16]
        data = encode_doc(dict(doc, tag=tag))
        with self.lock:
            self.state, self.tag = data, tag

    def wanted(self, now=None):
        """A phone asked a moment ago: the picture is worth making again."""
        return (now or time.time()) - self.seen < SEEN_FRESH

    def url(self, ip=None, base=None):
        """The address for the phone: this computer's on the local network, another of its addresses (`ip`), or one
        that starts with `base` (normalize_base: a tunnel's or a name's)."""
        if base:
            return "%s/?k=%s" % (base, self.token)
        return "http://%s:%d/?k=%s" % (ip or lan_ip(), self.port, self.token)

    def running(self):
        return self.server is not None

    def start(self):
        """Listen on the first free port from self.port on. OSError when none of PORT_TRIES is free."""
        import http.server
        hub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            server_version = "UEAgentKit"
            sys_version = ""
            timeout = 10

            def log_message(self, *args):   # nothing is written for a request
                pass

            def _send(self, code, kind, body, extra=()):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                for k, v in extra:
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _key_ok(self, query):
                from urllib.parse import unquote
                given = ""
                for part in query.split("&"):
                    if part.startswith("k="):
                        given = unquote(part[2:])
                given = given or (self.headers.get("X-UAK-Key") or "")
                return hmac.compare_digest(given.encode("utf-8", "replace"), hub.token.encode("utf-8"))

            def do_GET(self):
                path, _sep, query = self.path.partition("?")
                if len(self.path) > 2048:
                    return self._send(414, "text/plain; charset=utf-8", b"too long")
                if path in ("/", "/index.html"):
                    # the page holds no data of the projects: it asks for the picture with the code in its address
                    return self._send(200, "text/html; charset=utf-8", PAGE_BYTES, (
                        ("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src "
                                                    "'unsafe-inline'; img-src 'self'; connect-src 'self'; base-uri "
                                                    "'none'; form-action 'none'"),))
                if path == "/state":
                    if not self._key_ok(query):
                        with hub.lock:
                            hub.refused += 1
                        time.sleep(0.3)             # a guess costs time
                        return self._send(403, "application/json", b'{"error":"code"}')
                    hub.seen = time.time()
                    with hub.lock:
                        data, tag = hub.state, hub.tag
                    from urllib.parse import unquote
                    have = ""
                    for part in query.split("&"):
                        if part.startswith("h="):
                            have = unquote(part[2:])
                    if tag and have == tag:     # the phone has this picture: only the time is new
                        data = ('{"same":true,"tag":"%s","t":%.3f}' % (tag, time.time())).encode("ascii")
                    return self._send(200, "application/json; charset=utf-8", data)
                if path in ("/icon.png", "/apple-touch-icon.png", "/apple-touch-icon-precomposed.png", "/favicon.ico"):
                    if hub.icon is None:
                        hub.icon = icon_png()
                    return self._send(200, "image/png", hub.icon, (("Cache-Control", "max-age=86400"),))
                return self._send(404, "text/plain; charset=utf-8", b"not here")

            do_HEAD = do_GET

            def _no(self):
                self._send(405, "text/plain; charset=utf-8", b"this address only shows; it changes nothing",
                           (("Allow", "GET, HEAD"),))

            do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _no

        class Server(http.server.ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = False

        last = None
        for port in range(self.port, self.port + PORT_TRIES):
            try:
                self.server = Server((self.host, port), Handler)
            except OSError as exc:
                last = exc
                continue
            self.port = port
            break
        else:
            raise last or OSError("no free port")
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True)
        self.thread.start()
        return self.port

    def stop(self):
        server, self.server = self.server, None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:  # noqa: BLE001
                pass
        self.thread = None


# -- the page ---------------------------------------------------------------------------------------------------------
PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="AgentKit">
<meta name="theme-color" content="#191c26">
<meta name="format-detection" content="telephone=no">
<link rel="apple-touch-icon" href="apple-touch-icon.png">
<link rel="icon" href="icon.png">
<title>UE AgentKit</title>
<style>
:root { --bg:#191c26; --panel:#272c3a; --card:#262b39; --line:#383e4f; --ink:#f2f4f8; --dim:#a7adbb;
        --accent:#ff4fd8; --blue:#5aa9ff; --green:#2fd17c; --yellow:#ffc53d; --red:#ff4f64; }
* { box-sizing:border-box; -webkit-tap-highlight-color:transparent; }
html { -webkit-text-size-adjust:100%; }
body { margin:0; background:var(--bg); color:var(--ink);
       font:16px/1.35 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
       padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left); }
header { position:sticky; top:0; z-index:2; display:flex; align-items:center; gap:10px; padding:12px 16px;
         background:linear-gradient(#1f2431,#191c26); border-bottom:1px solid var(--line); }
header h1 { font-size:17px; font-weight:650; margin:0; flex:1; min-width:0; white-space:nowrap; overflow:hidden;
            text-overflow:ellipsis; }
#live { font-size:13px; color:var(--dim); display:flex; align-items:center; gap:6px; white-space:nowrap; }
#live i { width:8px; height:8px; border-radius:50%; background:var(--dim); display:inline-block; }
#live.on i { background:var(--green); } #live.off i { background:var(--red); }
main { padding:12px 12px 28px; max-width:720px; margin:0 auto; }
.note { color:var(--dim); text-align:center; padding:36px 18px; }
.note b { color:var(--ink); display:block; font-size:18px; margin-bottom:8px; font-weight:600; }
.proj { margin:0 0 16px; }
.pname { display:flex; align-items:center; gap:8px; padding:4px 4px 8px; font-weight:650; font-size:15px;
         letter-spacing:.02em; color:var(--dim); text-transform:uppercase; }
.pname i { width:10px; height:10px; border-radius:50%; flex:none; box-shadow:0 0 0 2px rgba(255,255,255,.85); }
.pname span { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.pname em { font-style:normal; font-weight:500; text-transform:none; letter-spacing:0; color:var(--yellow);
            font-size:13px; }
.card { background:linear-gradient(#2b3040,#222633); border:1px solid var(--line); border-radius:14px;
        margin:0 0 10px; overflow:hidden; }
.head { padding:14px 14px 12px; display:block; width:100%; text-align:left; background:none; border:0; color:inherit;
        font:inherit; cursor:pointer; }
.who { display:flex; align-items:center; gap:8px; font-size:13px; color:var(--dim); margin-bottom:4px; }
.who i { width:9px; height:9px; border-radius:50%; flex:none; }
.who span { flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.who time { flex:none; font-variant-numeric:tabular-nums; }
.what { font-size:19px; font-weight:600; overflow-wrap:anywhere; }
.sub, .why { color:var(--dim); font-size:14px; margin-top:3px; overflow-wrap:anywhere; }
.why::before { content:"Why: "; color:#7d8494; }
.chips { display:flex; flex-wrap:wrap; gap:6px; margin-top:10px; }
.chip { font-size:12px; padding:3px 8px; border-radius:999px; background:#1c202b; border:1px solid var(--line);
        color:var(--dim); white-space:nowrap; }
.chip.ok { color:var(--green); border-color:#235a40; } .chip.bad { color:var(--red); border-color:#6a2733; }
.chip.plan { color:var(--blue); border-color:#2a4a73; }
.more { border-top:1px solid var(--line); padding:4px 14px 12px; }
h2 { font-size:12px; letter-spacing:.08em; text-transform:uppercase; color:#7d8494; margin:14px 0 6px;
     font-weight:650; }
ul { list-style:none; margin:0; padding:0; }
li { padding:5px 0; display:flex; gap:8px; align-items:baseline; font-size:15px; overflow-wrap:anywhere; }
li .m { flex:none; width:18px; text-align:center; color:var(--dim); }
li.done { color:var(--dim); } li.done .m { color:var(--green); }
li.now { font-weight:600; } li.now .m { color:var(--blue); }
li .t { flex:1; min-width:0; }
li .r { flex:none; color:#7d8494; font-size:12px; font-variant-numeric:tabular-nums; white-space:nowrap; }
li .d { width:8px; height:8px; border-radius:50%; flex:none; align-self:center; }
li small { display:block; color:#7d8494; font-size:12.5px; }
.team { display:flex; flex-wrap:wrap; gap:6px; }
.team span { font-size:13px; padding:4px 9px; border-radius:999px; border:1px solid var(--line); color:#7d8494; }
.team span.worked { color:var(--dim); } .team span.active { color:var(--ink); border-color:var(--blue);
                    background:#1d2a40; }
.opts { display:flex; flex-wrap:wrap; gap:6px; margin:4px 0 8px; }
.opt { font:inherit; font-size:13px; padding:5px 10px; border-radius:8px; background:#1c202b; color:var(--dim);
       border:1px solid var(--line); cursor:pointer; }
.opt.on { color:var(--ink); border-color:var(--accent); background:#321f38; font-weight:600; }
.opt-title { font-size:14px; color:var(--dim); margin:0 0 6px; display:flex; flex-wrap:wrap; gap:6px; align-items:center; }
.rec { font-size:11px; font-weight:650; color:var(--green); background:#183326; border:1px solid #235a40;
       border-radius:999px; padding:1px 7px; }
pre { white-space:pre-wrap; overflow-wrap:anywhere; font:13px/1.4 ui-monospace,Menlo,Consolas,monospace;
      color:var(--dim); background:#1c202b; border:1px solid var(--line); border-radius:10px; padding:10px; margin:0;
      max-height:50vh; overflow:auto; }
.empty { color:#7d8494; font-size:14px; padding:2px 0; }
footer { text-align:center; color:#5f6676; font-size:12px; padding:6px 0 20px; }
</style>
</head>
<body>
<header><h1 id="title">UE AgentKit</h1><div id="live"><i></i><span>Connecting</span></div></header>
<main id="main"><div class="note"><b>Connecting to your PC</b>This shows what the UE AgentKit window shows.</div></main>
<footer id="foot"></footer>
<script>
"use strict";
var KEY = (function () {
  var m = /[?&]k=([^&#]+)/.exec(location.search || "");
  var k = m ? m[1] : "";
  try { if (k) { localStorage.setItem("uak-k", k); } else { k = localStorage.getItem("uak-k") || ""; } } catch (e) {}
  return k;
})();
var open = {};          // which cards are unfolded, by project and session
var optSel = {};        // chosen plan option index, by card key
var projNodes = {}, projSigs = {}, cardNodes = {}, cardSigs = {}, noteKey = "";
var last = null, lastOk = 0, timer = null, offset = 0;
function el(tag, cls, text) {
  var n = document.createElement(tag);
  if (cls) { n.className = cls; }
  if (text !== undefined && text !== null) { n.textContent = String(text); }
  return n;
}
function ago(ts, now) {
  if (!ts) { return ""; }
  var s = Math.max(0, Math.round(now - ts));
  if (s < 5) { return "now"; }
  if (s < 90) { return s + " s"; }
  if (s < 5400) { return Math.round(s / 60) + " min"; }
  if (s < 172800) { return Math.round(s / 3600) + " h"; }
  return Math.round(s / 86400) + " d";
}
function clock(ts) {
  var d = new Date(ts * 1000);
  function p(n) { return (n < 10 ? "0" : "") + n; }
  return p(d.getHours()) + ":" + p(d.getMinutes());
}
function color(c) { return /^#[0-9a-fA-F]{6}$/.test(c || "") ? c : "#c6cad3"; }
function section(parent, title) { parent.appendChild(el("h2", "", title)); }
function updateTimes(now) {
  var nodes = document.querySelectorAll("time[data-since]"), i;
  for (i = 0; i < nodes.length; i++) {
    var ts = Number(nodes[i].getAttribute("data-since") || 0);
    var txt = ago(ts, now);
    if (nodes[i].textContent !== txt) { nodes[i].textContent = txt; }
  }
}
function clearMain() {
  var main = document.getElementById("main");
  while (main.firstChild) { main.removeChild(main.firstChild); }
  projNodes = {}; projSigs = {}; cardNodes = {}; cardSigs = {};
}
function showNote(id, title, body) {
  if (noteKey === id) { return; }
  clearMain();
  noteKey = id;
  var n = el("div", "note");
  n.appendChild(el("b", "", title));
  n.appendChild(document.createTextNode(body));
  document.getElementById("main").appendChild(n);
}
function optionIndex(s, key) {
  var opts = s.plan_options || [];
  if (opts.length < 2) { return 0; }
  var idx = optSel.hasOwnProperty(key) ? optSel[key] : (s.plan_opt_sel || 0);
  if (idx < 0 || idx >= opts.length) { idx = 0; }
  return idx;
}
function sessionCard(p, s, key, now) {
  var card = el("div", "card");
  var head = el("button", "head");
  head.type = "button";
  var h = s.head || {};
  var who = el("div", "who");
  var dot = el("i"); dot.style.background = color(h.color);
  who.appendChild(dot);
  who.appendChild(el("span", "", h.who || "Director"));
  var t = el("time", "", ago(h.since, now));
  t.setAttribute("data-since", String(h.since || 0));
  who.appendChild(t);
  head.appendChild(who);
  head.appendChild(el("div", "what", h.what || ""));
  if (h.sub) { head.appendChild(el("div", "sub", h.sub)); }
  if (h.why) { head.appendChild(el("div", "why", String(h.why).replace(/^for: /, "your request: "))); }
  var opts = (s.plan_options && s.plan_options.length >= 2) ? s.plan_options : null;
  var sel = optionIndex(s, key);
  var activeOpt = opts ? opts[sel] : null;
  var plan = (activeOpt && activeOpt.steps && activeOpt.steps.length) ? activeOpt.steps : (s.plan || []);
  var done = 0, i;
  for (i = 0; i < plan.length; i++) { if (plan[i].status === "completed") { done++; } }
  var chips = el("div", "chips");
  if (opts) { chips.appendChild(el("span", "chip plan", opts.length + " plan options")); }
  if (plan.length) { chips.appendChild(el("span", "chip plan", "Plan " + done + "/" + plan.length)); }
  if (s.build) { chips.appendChild(el("span", "chip " + (s.build.ok ? "ok" : "bad"),
      s.build.ok ? "Build OK" : "Build failed" + (s.build.errors ? " (" + s.build.errors + ")" : ""))); }
  if (s.tests) {
    var tBad = Boolean(s.tests.failed || s.tests.ok === false);
    var tLbl = (tBad && !s.tests.failed && !s.tests.passed)
      ? "Tests failed (0 ran)"
      : ("Tests " + s.tests.passed + " passed" + (s.tests.failed ? ", " + s.tests.failed + " failed" : (tBad ? " (failed)" : "")));
    chips.appendChild(el("span", "chip " + (tBad ? "bad" : "ok"), tLbl));
  }
  var changed = 0, files = s.files || [];
  for (i = 0; i < files.length; i++) { if (files[i].edit) { changed++; } }
  if (changed) { chips.appendChild(el("span", "chip", changed + (changed === 1 ? " file changed" : " files changed"))); }
  if (chips.childNodes.length) { head.appendChild(chips); }
  head.addEventListener("click", function () { open[key] = !open[key]; render(); });
  card.appendChild(head);
  if (!open[key]) { return card; }
  var more = el("div", "more");
  if (s.task) { section(more, "Your request"); more.appendChild(el("div", "sub", s.task)); }
  section(more, opts ? "Plan options" : "Plan");
  if (opts) {
    var bar = el("div", "opts");
    for (i = 0; i < opts.length; i++) {
      (function (idx, opt) {
        var b = el("button", "opt" + (idx === sel ? " on" : ""), opt.label + (opt.recommended ? " ★" : ""));
        b.type = "button";
        b.addEventListener("click", function () { optSel[key] = idx; render(); });
        bar.appendChild(b);
      })(i, opts[i]);
    }
    more.appendChild(bar);
    var ot = el("div", "opt-title");
    if (activeOpt.title && activeOpt.title !== activeOpt.label) { ot.appendChild(el("span", "", activeOpt.title)); }
    if (activeOpt.recommended) { ot.appendChild(el("span", "rec", "Recommended")); }
    if (ot.childNodes.length) { more.appendChild(ot); }
  }
  if (plan.length) {
    var ul = el("ul");
    for (i = 0; i < plan.length; i++) {
      var st = plan[i].status, li = el("li", st === "completed" ? "done" : st === "in_progress" ? "now" : "");
      li.appendChild(el("span", "m", st === "completed" ? "✓" : st === "in_progress" ? "▶" : "○"));
      li.appendChild(el("span", "t", plan[i].text));
      if (plan[i].by && plan[i].by !== "Director") { li.appendChild(el("span", "r", plan[i].by)); }
      ul.appendChild(li);
    }
    more.appendChild(ul);
  } else { more.appendChild(el("div", "empty", "No plan yet.")); }
  var team = s.team || [];
  if (team.length) {
    section(more, "Team");
    var tw = el("div", "team");
    for (i = 0; i < team.length; i++) {
      tw.appendChild(el("span", team[i].active ? "active" : team[i].worked ? "worked" : "", team[i].name));
    }
    more.appendChild(tw);
  }
  section(more, "Actions");
  var steps = s.steps || [];
  if (steps.length) {
    var ul2 = el("ul");
    for (i = steps.length - 1; i >= 0 && i >= steps.length - 25; i--) {
      var li2 = el("li");
      var d2 = el("span", "d"); d2.style.background = color(steps[i].color); li2.appendChild(d2);
      var tx = el("span", "t", steps[i].what);
      var meta = steps[i].who && steps[i].who !== "Director" ? steps[i].who : "";
      if (steps[i].why) { meta = (meta ? meta + " · " : "") + steps[i].why; }
      if (meta) { tx.appendChild(el("small", "", meta)); }
      li2.appendChild(tx);
      li2.appendChild(el("span", "r", clock(steps[i].ts + offset)));
      ul2.appendChild(li2);
    }
    more.appendChild(ul2);
  } else { more.appendChild(el("div", "empty", "Nothing yet.")); }
  if (files.length) {
    section(more, "Files");
    var ul3 = el("ul");
    for (i = 0; i < files.length && i < 40; i++) {
      var li3 = el("li", files[i].edit ? "" : "done");
      li3.appendChild(el("span", "m", files[i].edit ? "■" : "□"));
      li3.appendChild(el("span", "t", files[i].path));
      li3.appendChild(el("span", "r", files[i].edit ? "changed" + (files[i].who ? " · " + files[i].who : "") : "read"));
      ul3.appendChild(li3);
    }
    more.appendChild(ul3);
  }
  if (s.tests && s.tests.names && s.tests.names.length) {
    section(more, "Failed tests");
    var ul4 = el("ul");
    for (i = 0; i < s.tests.names.length; i++) { var li4 = el("li"); li4.appendChild(el("span", "t", s.tests.names[i])); ul4.appendChild(li4); }
    more.appendChild(ul4);
  }
  var repText = (activeOpt && activeOpt.report) ? activeOpt.report : (s.report && s.report.text ? s.report.text : "");
  if (repText) {
    var repTitle = (activeOpt && activeOpt.report) ? ("Planned report · " + activeOpt.label)
      : (s.report && s.report.planned ? "Planned report" : "Report");
    section(more, repTitle);
    more.appendChild(el("pre", "", repText));
  }
  card.appendChild(more);
  return card;
}
function projectHead(p) {
  var name = el("div", "pname");
  var dot = el("i"); dot.style.background = color(p.color); name.appendChild(dot);
  name.appendChild(el("span", "", p.name));
  if (p.state === "wait") { name.appendChild(el("em", "", "waiting for you")); }
  return name;
}
function render() {
  var main = document.getElementById("main"), doc = last;
  if (!KEY) {
    showNote("nokey", "No pairing code",
      "Open this page with the QR code the UE AgentKit app shows on your PC (corner menu, Phone companion).");
    return;
  }
  if (!doc) { return; }
  var now = doc.t || (Date.now() / 1000), ps = doc.projects || [], i, j;
  if (!ps.length) {
    showNote("empty", "No project is open",
      "Open a project's overlay in the UE AgentKit window on your PC. It shows up here by itself.");
    document.getElementById("foot").textContent = "UE AgentKit " + (doc.version || "") + (doc.pc ? " · " + doc.pc : "") + " · experimental";
    return;
  }
  if (noteKey || (main.firstChild && !main.firstChild.classList.contains("proj"))) {
    clearMain();
    noteKey = "";
  }
  var seenP = {}, seenC = {};
  for (i = 0; i < ps.length; i++) {
    var p = ps[i], pid = p.id || (p.name + "#" + i);
    seenP[pid] = true;
    var box = projNodes[pid], pSig = JSON.stringify([p.name, p.state, p.color, p.error || ""]);
    if (!box) {
      box = el("div", "proj");
      box.appendChild(projectHead(p));
      if (p.error) { box.appendChild(el("div", "empty", "This tab cannot be shown (" + p.error + ").")); }
      box.appendChild(el("div", "cards"));
      projNodes[pid] = box;
      projSigs[pid] = pSig;
    } else if (projSigs[pid] !== pSig) {
      var cardsWrap = box.lastChild;
      while (box.firstChild && box.firstChild !== cardsWrap) { box.removeChild(box.firstChild); }
      box.insertBefore(projectHead(p), cardsWrap);
      if (p.error) { box.insertBefore(el("div", "empty", "This tab cannot be shown (" + p.error + ")."), cardsWrap); }
      projSigs[pid] = pSig;
    }
    var refP = main.children[i] || null;
    if (refP !== box) { main.insertBefore(box, refP); }
    var host = box.lastChild, ss = p.sessions || [];
    for (j = 0; j < ss.length; j++) {
      var s = ss[j], ckey = pid + "\u0000" + (s.id || j);
      seenC[ckey] = true;
      var sel = optionIndex(s, ckey);
      var cSig = JSON.stringify([s, Boolean(open[ckey]), sel]);
      var card = cardNodes[ckey];
      if (!card || cardSigs[ckey] !== cSig) {
        var oldPre = card ? card.querySelector("pre") : null;
        var preTop = oldPre ? oldPre.scrollTop : 0, preLeft = oldPre ? oldPre.scrollLeft : 0;
        var fresh = sessionCard(p, s, ckey, now);
        if (card && card.parentNode === host) {
          host.replaceChild(fresh, card);
        } else {
          host.insertBefore(fresh, host.children[j] || null);
        }
        var newPre = fresh.querySelector("pre");
        if (newPre && (preTop || preLeft)) { newPre.scrollTop = preTop; newPre.scrollLeft = preLeft; }
        cardNodes[ckey] = fresh;
        cardSigs[ckey] = cSig;
        card = fresh;
      }
      var refC = host.children[j] || null;
      if (refC !== card) { host.insertBefore(card, refC); }
    }
    while (host.children.length > ss.length) { host.removeChild(host.lastChild); }
  }
  var k;
  for (k in projNodes) {
    if (projNodes.hasOwnProperty(k) && !seenP[k]) {
      if (projNodes[k].parentNode === main) { main.removeChild(projNodes[k]); }
      delete projNodes[k]; delete projSigs[k];
    }
  }
  for (k in cardNodes) {
    if (cardNodes.hasOwnProperty(k) && !seenC[k]) {
      delete cardNodes[k]; delete cardSigs[k];
    }
  }
  updateTimes(now);
  var foot = "UE AgentKit " + (doc.version || "") + (doc.pc ? " · " + doc.pc : "") + " · experimental";
  var footEl = document.getElementById("foot");
  if (footEl.textContent !== foot) { footEl.textContent = foot; }
}
function live(cls, text) {
  var n = document.getElementById("live"); n.className = cls; n.lastChild.textContent = text;
}
var busy = false;
function poll() {
  if (!KEY) { render(); live("off", "No code"); return; }
  if (busy) { return; }
  busy = true;
  var x = new XMLHttpRequest();
  x.open("GET", "state?k=" + encodeURIComponent(KEY) + (last && last.tag ? "&h=" + encodeURIComponent(last.tag) : "") + "&_=" + Date.now(), true);
  x.timeout = 6000;
  x.onreadystatechange = function () {
    if (x.readyState !== 4) { return; }
    busy = false;
    if (x.status === 200) {
      var got;
      try { got = JSON.parse(x.responseText); } catch (e) { return; }
      var unchanged = Boolean(got.same && last);
      if (unchanged) { last.t = got.t; } else if (!got.same) { last = got; }
      lastOk = Date.now(); offset = last && last.t ? (Date.now() / 1000 - last.t) : 0;
      live("on", "Live");
      if (unchanged) { updateTimes(last.t || (Date.now() / 1000)); } else { render(); }
    } else if (x.status === 403) {
      stop();
      last = null; live("off", "Code not valid");
      showNote("badkey", "This code is no longer valid",
        "Scan the QR code in the UE AgentKit app on your PC again (corner menu, Phone companion).");
    } else if (Date.now() - lastOk > 5000) {
      live("off", lastOk ? "PC not reachable" : "Connecting");
    }
  };
  try { x.send(); } catch (e) { busy = false; }
}
function start() { if (!timer) { poll(); timer = setInterval(poll, 2000); } }
function stop() { if (timer) { clearInterval(timer); timer = null; } }
document.addEventListener("visibilitychange", function () { if (document.hidden) { stop(); } else { start(); } });
start();
</script>
</body>
</html>
"""
PAGE_BYTES = PAGE.encode("utf-8")
