"""The overlay's icons, one function per kind, copied from the owner's reference sheet (dark glass tiles, neon line
symbols). draw(ctx, t) with t the loop phase 0..1. LOOP: seconds per loop."""
import math
import skia
from style import ease, ease_out, wave, mix, mix_pal, col, clamp, PAL

LOOP = {}


def loop(seconds):
    def deco(fn):
        LOOP[fn.__name__[5:]] = seconds
        return fn
    return deco


def _rr_path(c, x0, y0, x1, y1, rad):
    return skia.Path().addRRect(c.rrect(x0, y0, x1, y1, rad))


def _along(path, u):
    """The point at share u (0..1) of a path's length."""
    pm = skia.PathMeasure(path, False)
    pos, _tan = pm.getPosTan(pm.getLength() * clamp(u))
    return pos


def _unit(c, pt):
    """A canvas point back to tile units."""
    return (pt.x() - c.o) / c.S, (pt.y() - c.o) / c.S


# ------------------------------------------------------------------------------------------------- pages
def _doc_path(c, x0, y0, x1, y1, fold):
    return c.path([(x0, y0), (x1 - fold, y0), (x1, y0 + fold), (x1, y1), (x0, y1)], close=True)


def _doc(c, x0, y0, x1, y1, fold=0.11, w=0.034, color=None, shader=None, glow=0.5, fold_color=None):
    body = _doc_path(c, x0, y0, x1, y1, fold)
    c.neon(body, w, color=color, shader=shader, glow=glow)
    tri = c.path([(x1 - fold, y0), (x1 - fold, y0 + fold), (x1, y0 + fold)], close=True)
    fc = fold_color or mix(color or c.pal["sym"], "#ffffff", 0.15)
    c.c.drawPath(tri, c.paint(fc, alpha=0.75))
    c.c.drawPath(tri, c.paint(color or c.pal["sym"], stroke=w * 0.8, shader=shader))


@loop(2.4)
def draw_read(c, t):
    """A page is read line by line: the part being read glows, lines already read stay lit."""
    x0, y0, x1, y1 = 0.29, 0.17, 0.71, 0.83
    _doc(c, x0, y0, x1, y1, fold=0.12, shader=c.symgrad(x0, y0, x1, y1), fold_color=mix(c.pal["sym"], "#ffffff",
                                                                                          0.3))
    lines = [(0.34, 0.53), (0.435, 0.63), (0.53, 0.57), (0.625, 0.63), (0.72, 0.61)]
    xs = 0.37
    dim = mix(c.pal["sym"], c.pal["bot"], 0.58)
    hi = mix(c.pal["sym"], "#ffffff", 0.62)
    p = len(lines) * clamp(t / 0.8)
    back = 1.0 if t < 0.84 else 1 - ease((t - 0.84) / 0.16)
    for i, (y, xe) in enumerate(lines):
        c.c.drawLine(c.p(xs, y), c.p(xe, y), c.paint(dim, stroke=0.026))
        f = clamp(p - i)
        if f <= 0 or back <= 0.002:
            continue
        xh = xs + (xe - xs) * ease(f)
        c.c.drawLine(c.p(xs, y), c.p(xh, y), c.paint(c.pal["sym"], alpha=back, stroke=0.026))
        a_hi = (1 - clamp((p - i - 0.8) / 0.45)) * back
        if a_hi > 0.002 and xh - xs > 0.002:
            c.neon(c.path([(xs, y), (xh, y)]), 0.03, color=hi, alpha=a_hi, glow=0.8)


def _search_lines(c, color, w):
    for y, xe in ((0.33, 0.5), (0.42, 0.54), (0.51, 0.46), (0.6, 0.54), (0.69, 0.5)):
        c.c.drawLine(c.p(0.29, y), c.p(xe, y), c.paint(color, stroke=w))


@loop(2.4)
def draw_search(c, t):
    """A magnifying glass sweeps over a page; through the glass the lines are bigger and brighter."""
    page = mix(c.pal["sym"], c.pal["top"], 0.35)
    _doc(c, 0.22, 0.17, 0.64, 0.8, fold=0.11, w=0.028, color=page, glow=0.3)
    _search_lines(c, mix(c.pal["sym"], c.pal["bot"], 0.6), 0.024)
    th = 2 * math.pi * t
    cx, cy = 0.555 + 0.055 * math.cos(th) + 0.025 * math.sin(th), 0.47 + 0.125 * math.cos(th)
    r = 0.14
    lens = c.circle(cx, cy, r)
    # the handle first, so the ring sits on top of its end
    hx, hy = cx + r * 0.72, cy + r * 0.72
    c.neon(c.path([(hx, hy), (hx + 0.13, hy + 0.13)]), 0.072, shader=c.lgrad(
        (hx, hy), (hx + 0.125, hy + 0.125), [(0.0, c.pal["sym"], 1.0), (1.0, c.pal["sym2"], 1.0)]), glow=0.5)
    # the glass: dark, showing the page bigger
    c.c.drawPath(lens, c.paint(shader=c.glass()))
    c.c.drawPath(lens, c.paint(c.shade(0.12), alpha=0.55))
    c.c.save()
    c.c.clipPath(lens, skia.ClipOp.kIntersect, True)
    q = c.p(cx, cy)
    c.c.translate(q.x(), q.y())
    c.c.scale(1.45, 1.45)
    c.c.translate(-q.x(), -q.y())
    _search_lines(c, mix(c.pal["sym"], "#ffffff", 0.15), 0.022)
    c.c.restore()
    c.c.drawPath(lens, c.paint(shader=c.rgrad(cx - r * 0.35, cy - r * 0.45, r * 1.2, "#ffffff", "#ffffff",
                                              0.16, 0.0)))
    # the rim and its reflection
    c.neon(lens, 0.054, shader=c.lgrad((cx - r, cy - r), (cx + r, cy + r), [
        (0.0, mix(c.pal["sym"], "#ffffff", 0.3), 1.0), (1.0, c.pal["sym2"], 1.0)]), glow=0.45)
    c.c.drawArc(c.r(cx - r * 0.62, cy - r * 0.62, cx + r * 0.62, cy + r * 0.62), 200, 55, False,
                c.paint("#ffffff", alpha=0.9, stroke=0.018))


def _pencil(c, px, py, ang=-0.785):
    """A pencil whose tip is at (px, py), lying up and to the right."""
    L, W = 0.38, 0.08
    u = c.u
    c.c.save()
    q = c.p(px, py)
    c.c.translate(q.x(), q.y())
    c.c.rotate(math.degrees(ang))
    glow = skia.Path().addRRect(skia.RRect.MakeRectXY(skia.Rect(0, -u(W / 2), u(L), u(W / 2)), u(0.02), u(0.02)))
    c.c.drawPath(glow, c.paint(c.pal["sym"], alpha=0.45, blur=0.03))
    body = skia.Path().addRRect(skia.RRect.MakeRectXY(skia.Rect(u(0.07), -u(W / 2), u(L - 0.06), u(W / 2)),
                                                      u(0.01), u(0.01)))
    c.c.drawPath(body, c.paint(shader=skia.GradientShader.MakeLinear(
        [skia.Point(0, -u(W / 2)), skia.Point(0, u(W / 2))],
        [col(mix(c.pal["sym"], "#ffffff", 0.35)), col(c.pal["sym"]), col(mix(c.pal["sym2"], "#000000", 0.25))],
        [0.0, 0.45, 1.0])))
    c.c.drawRect(skia.Rect(u(L - 0.06), -u(W / 2), u(L - 0.03), u(W / 2)), c.paint("#f3e6cf"))
    c.c.drawRRect(skia.RRect.MakeRectXY(skia.Rect(u(L - 0.03), -u(W / 2), u(L + 0.01), u(W / 2)), u(0.018),
                                        u(0.018)), c.paint("#fff1d6"))
    tip = skia.Path()
    tip.moveTo(0, 0)
    tip.lineTo(u(0.072), -u(W / 2))
    tip.lineTo(u(0.072), u(W / 2))
    tip.close()
    c.c.drawPath(tip, c.paint("#ffe2b8"))
    lead = skia.Path()
    lead.moveTo(0, 0)
    lead.lineTo(u(0.024), -u(W * 0.17))
    lead.lineTo(u(0.024), u(W * 0.17))
    lead.close()
    c.c.drawPath(lead, c.paint("#5a3a1a"))
    c.c.restore()


@loop(3.6)
def draw_edit(c, t):
    """A pencil writes the page's lines one after another, then glides back to the top."""
    x0, y0, x1, y1 = 0.22, 0.2, 0.66, 0.82
    _doc(c, x0, y0, x1, y1, fold=0.11, w=0.036)
    lines = [(0.38, 0.56), (0.5, 0.56), (0.62, 0.5), (0.74, 0.56)]
    xs = 0.29
    n = len(lines)
    span = 0.76 / n                      # each line: 65% writing, 35% gliding to the next; then a long glide home
    fade = 1.0 if t < 0.8 else max(0.0, 1 - ease((t - 0.8) / 0.18))
    dim = mix(c.pal["sym"], c.pal["bot"], 0.6)
    ink = "#ffe6bd"
    for i, (ly, le) in enumerate(lines):
        c.c.drawLine(c.p(xs, ly), c.p(le, ly), c.paint(dim, stroke=0.026))
        f = ease(clamp(((t - i * span) / span) / 0.65))
        if f > 0 and fade > 0.002:
            c.neon(c.path([(xs, ly), (xs + (le - xs) * f, ly)]), 0.03, color=ink, alpha=fade, glow=0.5)
    i = min(n - 1, int(t / span))
    ly, le = lines[i]
    local = (t - i * span) / span
    if local < 0.65:
        px, py = xs + (le - xs) * ease(local / 0.65), ly
    elif i + 1 < n:
        g = ease((local - 0.65) / 0.35)
        px, py = le + (xs - le) * g, ly + (lines[i + 1][0] - ly) * g
    else:
        t_end = (n - 1 + 0.65) * span
        g = ease(min(1.0, (t - t_end) / (0.97 - t_end)))
        px, py = le + (xs - le) * g, ly + (lines[0][0] - ly) * g
    _pencil(c, px, py + 0.004 * math.sin(2 * math.pi * t * 14))


# ------------------------------------------------------------------------------------------------- build and test
GEAR = (8, 6)


def _gear_path(c, cx, cy, pr, teeth, ang, add=0.55, ded=0.6, tip=0.3, root=0.7):
    m = 2.0 * pr / teeth
    ro, rr = pr + add * m, pr - ded * m
    step = 2 * math.pi / teeth
    pts = []
    for i in range(teeth):
        a = ang + i * step
        for r, da in ((rr, -root / 2), (ro, -tip / 2), (ro, tip / 2), (rr, root / 2), (rr, 0.5)):
            pts.append((cx + r * math.cos(a + da * step), cy + r * math.sin(a + da * step)))
    pa = c.path(pts, close=True)
    q = c.p(cx, cy)
    pa.addCircle(q.x(), q.y(), c.u(pr * 0.34), skia.PathDirection.kCCW)
    pa.setFillType(skia.PathFillType.kEvenOdd)
    return pa


@loop(2.0)
def draw_build(c, t):
    """Two gears turn while a light runs along the progress bar."""
    n1, n2 = GEAR
    p1 = 0.165
    p2 = p1 * n2 / float(n1)
    phi = math.radians(40.0)
    x1, y1 = 0.39, 0.37
    x2, y2 = x1 + (p1 + p2) * math.cos(phi), y1 + (p1 + p2) * math.sin(phi)
    turn = t * 2 * math.pi / n1          # one tooth per loop: seamless
    for (cx, cy, pr, n, ang) in ((x1, y1, p1, n1, phi + turn),
                                 (x2, y2, p2, n2, phi + math.pi + math.pi / n2 - turn * n1 / float(n2))):
        pa = _gear_path(c, cx, cy, pr, n, ang)
        c.c.drawPath(pa, c.paint(c.pal["sym"], alpha=0.5, blur=0.03))
        c.c.drawPath(pa, c.paint(shader=c.vgrad(cy - pr, cy + pr, mix(c.pal["sym"], "#ffffff", 0.18),
                                                c.pal["sym2"])))
        c.c.drawPath(pa, c.paint(mix(c.pal["sym"], "#ffffff", 0.35), alpha=0.7, stroke=0.008))
        c.c.drawCircle(c.p(cx, cy), c.u(pr * 0.5), c.paint(mix(c.pal["sym2"], "#000000", 0.12), alpha=0.55,
                                                         stroke=0.022))
    # the progress bar: a dark track and a light that runs along it
    y = 0.8
    c.c.drawRRect(c.rrect(0.19, y - 0.026, 0.81, y + 0.026, 0.026), c.paint(c.shade(0.1), alpha=0.7))
    head = 0.2 + 0.6 * ease(clamp(t / 0.72))
    tail = 0.2 + 0.6 * ease(clamp((t - 0.12) / 0.72))
    k = 1.0 if t < 0.74 else 1 - ease((t - 0.74) / 0.16)
    if head - tail > 0.001 and k > 0.002:
        seg = c.path([(tail, y), (head, y)])
        c.neon(seg, 0.04, color=c.pal["sym"], alpha=k, glow=0.7)
        c.c.drawPath(seg, c.paint(mix(c.pal["sym"], "#ffffff", 0.45), alpha=k, stroke=0.016))


def _check(c, x, y, s, k, color, width, alpha=1.0):
    """A check mark in a box of size s whose left edge is x and middle is y, drawn to k (0..1)."""
    p1, p2, p3 = (x + s * 0.22, y + s * 0.02), (x + s * 0.42, y + s * 0.22), (x + s * 0.8, y - s * 0.24)
    pa = skia.Path()
    pa.moveTo(c.p(*p1))
    if k <= 0.4:
        u = k / 0.4
        pa.lineTo(c.p(p1[0] + (p2[0] - p1[0]) * u, p1[1] + (p2[1] - p1[1]) * u))
    else:
        u = (k - 0.4) / 0.6
        pa.lineTo(c.p(*p2))
        pa.lineTo(c.p(p2[0] + (p3[0] - p2[0]) * u, p2[1] + (p3[1] - p2[1]) * u))
    c.c.drawPath(pa, c.paint(color, alpha=alpha, stroke=width))


def _spinner(c, x, y, r, ang, k, color, width=0.022):
    """A small turning arc with a fading tail."""
    m = skia.Matrix()
    q = c.p(x, y)
    m.setRotate(ang, q.x(), q.y())
    sh = skia.GradientShader.MakeSweep(q.x(), q.y(), [col(color, 0.0), col(color, 0.0), col(color, 1.0)],
                                       [0.0, 0.3, 1.0], localMatrix=m)
    c.c.drawCircle(q, c.u(r), c.paint(shader=sh, alpha=k, stroke=width, cap="butt"))
    ha = math.radians(ang - 2)
    c.c.drawCircle(c.p(x + r * math.cos(ha), y + r * math.sin(ha)), c.u(width * 0.6), c.paint(color, alpha=k))


@loop(3.6)
def draw_test(c, t):
    """Three checks run one after another; each box fills and ticks when it passes."""
    b, x = 0.16, 0.16
    fade = 1.0 if t < 0.86 else 1 - ease((t - 0.86) / 0.14)
    for i, (y, xe) in enumerate(((0.3, 0.83), (0.5, 0.72), (0.7, 0.83))):
        c.neon(c.path([(0.42, y), (xe, y)]), 0.04, glow=0.4)
        start, done_at = 0.03 + i * 0.26, 0.03 + i * 0.26 + 0.2
        box = _rr_path(c, x, y - b / 2, x + b, y + b / 2, 0.032)
        filled = 0.0
        if t >= done_at:
            filled = ease(clamp((t - done_at) / 0.09)) * fade
        if filled < 0.998:
            c.neon(box, 0.026, glow=0.35, alpha=1.0 - filled)
        if start <= t < done_at:
            u = (t - start) / 0.2
            k = ease(clamp(u / 0.15)) * (1 - ease(clamp((u - 0.85) / 0.15)))
            _spinner(c, x + b / 2, y, b * 0.24, u * 540, k, c.pal["sym"])
        if filled > 0.002:
            pop = 1 + 0.1 * math.sin(math.pi * clamp((t - done_at) / 0.1))
            h = b * pop / 2
            sq = _rr_path(c, x + b / 2 - h, y - h, x + b / 2 + h, y + h, 0.032)
            c.glow_fill(sq, shader=c.vgrad(y - h, y + h, mix(c.pal["sym"], "#ffffff", 0.2), c.pal["sym2"]),
                        alpha=filled, glow=0.55)
            _check(c, x + b / 2 - h, y, 2 * h, ease_out(clamp((t - done_at) / 0.1)), c.pal["bot"],
                   0.028, alpha=filled)


# ------------------------------------------------------------------------------------------------- the editor
def _cam(vx, vy, vz, a, e=0.5, D=7.0, s=0.15, cx=0.5, cy=0.5):
    x1, z1 = vx * math.cos(a) + vz * math.sin(a), -vx * math.sin(a) + vz * math.cos(a)
    y2, z2 = vy * math.cos(e) - z1 * math.sin(e), vy * math.sin(e) + z1 * math.cos(e)
    k = D / (D + z2)
    return cx + x1 * k * s, cy + y2 * k * s, z2


def _turn(nx, ny, nz, a, e=0.5):
    x1, z1 = nx * math.cos(a) + nz * math.sin(a), -nx * math.sin(a) + nz * math.cos(a)
    return x1, ny * math.cos(e) - z1 * math.sin(e), ny * math.sin(e) + z1 * math.cos(e)


EDITOR_BLUE = dict(top="#1b4d66", bot="#153e58", rim="#5ab4ea", sym="#3fd0ff", sym2="#3a72ff")


@loop(2.4)
def draw_editor(c, t):
    """The editor's viewport: a glowing cube turns slowly on the floor."""
    vp = _rr_path(c, 0.15, 0.2, 0.85, 0.8, 0.045)
    c.c.drawPath(vp, c.paint(c.shade(0.12), alpha=0.6))
    c.neon(vp, 0.022, color=mix(c.pal["rim"], c.pal["sym"], 0.4), glow=0.35)
    for i in range(3):
        c.c.drawCircle(c.p(0.205 + 0.04 * i, 0.258), c.u(0.012), c.paint(c.pal["sym"], alpha=0.9))
    a = t * math.pi / 2                        # a quarter turn per loop: the cube looks the same again
    foot = [_cam(x, 1, z, a) for x, z in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    # the floor: two lines running to the viewport's lower corners, and the cube's glow on it
    c.c.drawLine(c.p(0.36, 0.7), c.p(0.17, 0.785), c.paint(c.pal["sym"], alpha=0.3, stroke=0.01))
    c.c.drawLine(c.p(0.64, 0.7), c.p(0.83, 0.785), c.paint(c.pal["sym"], alpha=0.3, stroke=0.01))
    c.c.drawPath(c.path([(q[0], q[1]) for q in foot], close=True), c.paint(c.pal["sym"], alpha=0.35, blur=0.04))
    verts = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
    pr = [_cam(vx, vy, vz, a) for vx, vy, vz in verts]
    faces = [((0, 1, 2, 3), (0, 0, -1)), ((5, 4, 7, 6), (0, 0, 1)), ((4, 5, 1, 0), (0, -1, 0)),
             ((3, 2, 6, 7), (0, 1, 0)), ((1, 5, 6, 2), (1, 0, 0)), ((4, 0, 3, 7), (-1, 0, 0))]
    L = (-0.42, -0.78, -0.46)
    shown = []
    for idx, n in faces:
        nx, ny, nz = _turn(n[0], n[1], n[2], a)
        if nz < 0:
            light = max(0.0, nx * L[0] + ny * L[1] + nz * L[2])
            shown.append((sum(pr[i][2] for i in idx), idx, light, min(1.0, -nz / 0.12)))
    outline = c.path([(pr[i][0], pr[i][1]) for i in (0, 1, 2, 3)], close=True)
    for _d, idx, _l, _v in shown:
        outline = skia.Op(outline, c.path([(pr[i][0], pr[i][1]) for i in idx], close=True),
                          skia.PathOp.kUnion_PathOp)
    c.c.drawPath(outline, c.paint(c.pal["sym"], alpha=0.55, blur=0.035))
    for _d, idx, light, vis in sorted(shown, reverse=True):
        pts = [(pr[i][0], pr[i][1]) for i in idx]
        ys = [q[1] for q in pts]
        xs = [q[0] for q in pts]
        top = mix(c.pal["sym"], "#ffffff", 0.05 + 0.35 * light)
        bot = mix(c.pal["sym2"], c.pal["sym"], 0.1 + 0.45 * light)
        c.c.drawPath(c.path(pts, close=True), c.paint(shader=c.lgrad((min(xs), min(ys)), (max(xs), max(ys)), [
            (0.0, top, 1.0), (1.0, bot, 1.0)])))
        c.c.drawPath(c.path(pts, close=True), c.paint(mix(c.pal["sym"], "#ffffff", 0.55),
                                                      alpha=(0.35 + 0.35 * light) * vis, stroke=0.007))


draw_editor.pal = lambda t: mix_pal(PAL["editor"], EDITOR_BLUE, 0.35 * wave(t))


# ------------------------------------------------------------------------------------------------- version control
def _pop(u):
    """0 -> 1 with a small, soft overshoot (for things that appear)."""
    u = clamp(u)
    return 1 + 2.2 * (u - 1) ** 3 + 1.2 * (u - 1) ** 2


def _commit(c, x, y, r, lit=0.0, alpha=1.0):
    """A saved change: a ring with a dark middle; lit, it fills with light and glows."""
    if r <= 0.003 or alpha <= 0.004:
        return
    if alpha < 0.999:
        c.c.saveLayerAlpha(None, int(round(255 * alpha)))
        _commit(c, x, y, r, lit)
        c.c.restore()
        return
    if lit > 0.002:
        c.c.drawCircle(c.p(x, y), c.u(r * 1.9), c.paint(c.pal["sym"], alpha=0.55 * lit, blur=r * 0.9))
    c.c.drawCircle(c.p(x, y), c.u(r), c.paint(shader=c.glass()))
    c.neon(c.circle(x, y, r), 0.032, glow=0.4)
    if lit > 0.002:
        c.c.drawCircle(c.p(x, y), c.u(r * 0.62), c.paint(shader=c.rgrad(
            x - r * 0.2, y - r * 0.25, r, mix(c.pal["sym"], "#ffffff", 0.6), c.pal["sym"]), alpha=lit))


@loop(2.6)
def draw_vcs(c, t):
    """Version control (option B, centred): a row of saved changes slides along; a new one pops in at the end and
    its branch label appears above it."""
    y, sp = 0.5, 0.3
    shift = ease(clamp(t / 0.5)) * sp
    line = c.path([(0.0, y), (1.0, y)])
    fade = c.lgrad((0.0, 0), (1.0, 0), [(0.0, c.pal["sym"], 0.0), (0.2, c.pal["sym"], 1.0), (0.8, c.pal["sym2"], 1.0),
                                          (1.0, c.pal["sym2"], 0.0)])
    c.c.drawPath(line, c.paint(shader=fade, alpha=0.3, stroke=0.05, blur=0.02))
    c.c.drawPath(line, c.paint(shader=fade, stroke=0.034, cap="butt"))
    for i in range(4):
        x = 0.2 + i * sp - shift
        edge = clamp((x + 0.02) / 0.2)
        if i == 3:                                       # the change that arrives
            k = ease(clamp((t - 0.2) / 0.32))              # it grows and brightens in as it slides into place
            _commit(c, x, y, 0.088 * (0.55 + 0.45 * k), lit=k, alpha=k)
        else:
            lit = 1.0 - ease(clamp(t / 0.5)) if i == 2 else 0.0
            _commit(c, x, y, (0.078 + 0.01 * lit) * (0.6 + 0.4 * edge), lit=lit, alpha=edge * edge)
    newest = 0.2 + 3 * sp - shift
    k = ease(clamp((t - 0.5) / 0.16)) * (1.0 if t < 0.86 else 1 - ease((t - 0.86) / 0.14))
    if k > 0.002:
        ty = y - 0.25 + 0.03 * (1 - k)
        tx = min(newest, 0.79)
        tag = skia.Path().addRRect(c.rrect(tx - 0.15, ty - 0.07, tx + 0.15, ty + 0.07, 0.05))
        tag = skia.Op(tag, c.path([(newest - 0.035, ty + 0.065), (newest, ty + 0.11), (newest + 0.035, ty + 0.065)],
                                  close=True), skia.PathOp.kUnion_PathOp)
        c.c.drawPath(tag, c.paint(shader=c.glass(), alpha=k))
        c.neon(tag, 0.022, glow=0.4, alpha=k)
        # a small branch sign and a word on the label
        bx = tx - 0.085
        for yy in (ty - 0.03, ty + 0.032):
            c.c.drawCircle(c.p(bx, yy), c.u(0.017), c.paint(c.pal["sym"], alpha=k))
        c.c.drawLine(c.p(bx, ty - 0.03), c.p(bx, ty + 0.032), c.paint(c.pal["sym"], alpha=k, stroke=0.013))
        c.neon(c.path([(tx - 0.035, ty), (tx + 0.095, ty)]), 0.028, alpha=k, glow=0.35)


# ------------------------------------------------------------------------------------------------- shell and web
SHELL_LAV = dict(top="#4a4a68", bot="#3c3c5a", rim="#aaa6f2", sym="#c9c5ff", sym2="#9c96f2")


def _shell_k(t):
    return ease(clamp((t - 0.2) / 0.45)) * (1 - ease(clamp((t - 0.72) / 0.28)))


@loop(2.4)
def draw_shell(c, t):
    """A command is typed at the prompt; the window lights up while it runs, then the line clears."""
    win = _rr_path(c, 0.16, 0.24, 0.84, 0.76, 0.05)
    c.c.drawPath(win, c.paint(c.shade(0.12), alpha=0.55))
    c.neon(win, 0.022, glow=0.35)
    c.c.drawLine(c.p(0.16, 0.335), c.p(0.84, 0.335), c.paint(c.pal["sym"], alpha=0.5, stroke=0.012))
    for i, k in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        c.c.drawCircle(c.p(0.215 + 0.04 * i, 0.288), c.u(0.0115), c.paint(k))
    c.neon(c.path([(0.245, 0.445), (0.3, 0.5), (0.245, 0.555)]), 0.034, glow=0.5)
    typed = ease(clamp(t / 0.6))
    home = ease(clamp((t - 0.8) / 0.2))
    x0, x1 = 0.36, 0.7
    xe = x0 + (x1 - x0) * typed
    if xe - x0 > 0.001 and home < 0.998:
        c.neon(c.path([(x0, 0.5), (xe, 0.5)]), 0.03, alpha=(1 - home) * min(1.0, (xe - x0) / 0.04), glow=0.5)
    xc = xe + (x0 - xe) * home + 0.03
    blink = 0.55 + 0.45 * math.cos(2 * math.pi * t * 3)
    c.neon(c.path([(xc, 0.455), (xc, 0.545)]), 0.026, alpha=blink, glow=0.5, cap="butt")
    c.c.drawLine(c.p(0.245, 0.655), c.p(0.44, 0.655), c.paint(c.pal["sym2"], alpha=0.5, stroke=0.03))


draw_shell.pal = lambda t: mix_pal(PAL["shell"], SHELL_LAV, 0.8 * _shell_k(t))
WEB_BLUE = dict(top="#1b4766", bot="#143b58", rim="#5aaaea", sym="#4cb8ff", sym2="#3a86ff")


@loop(3.0)
def draw_web(c, t):
    """A wire globe turns while a small light circles it on its ring."""
    cx, cy, r = 0.5, 0.5, 0.235
    rx, ry, tilt = 0.365, 0.105, math.radians(-9)

    def orbit_pt(q):
        x, y = rx * math.cos(q), ry * math.sin(q)
        return cx + x * math.cos(tilt) - y * math.sin(tilt), cy + x * math.sin(tilt) + y * math.cos(tilt)

    def orbit(q0, q1, alpha):
        pa = skia.Path()
        for i in range(49):
            pt = c.p(*orbit_pt(q0 + (q1 - q0) * i / 48.0))
            pa.moveTo(pt) if i == 0 else pa.lineTo(pt)
        c.neon(pa, 0.022, alpha=alpha, glow=0.4)

    a = 2 * math.pi * t
    sx, sy = orbit_pt(a)
    front = math.sin(a) >= 0
    f = ease(clamp((math.sin(a) + 0.3) / 0.6))               # 1 in front of the globe, 0 behind it

    def satellite():
        c.c.drawCircle(c.p(sx, sy), c.u(0.05), c.paint(mix(c.pal["sym"], "#ffffff", 0.5), alpha=0.6 * f, blur=0.025))
        c.c.drawCircle(c.p(sx, sy), c.u(0.016 + 0.008 * f), c.paint(mix(mix(c.pal["sym"], "#ffffff", 0.5), "#ffffff", f),
                                                                    alpha=0.6 + 0.4 * f))
    orbit(math.pi, 2 * math.pi, 0.55)                     # the far half of the ring
    if not front:
        satellite()
    globe = c.circle(cx, cy, r)
    c.c.drawPath(globe, c.paint(shader=c.glass()))
    c.c.save()
    c.c.clipPath(globe, skia.ClipOp.kIntersect, True)
    for k in (-0.52, 0.0, 0.52):
        hw = r * math.sqrt(1 - k * k)
        c.neon(c.path([(cx - hw, cy + r * k), (cx + hw, cy + r * k)]), 0.022, glow=0.3)
    for i in range(6):                                     # six meridians, turned by one gap per loop
        lam = math.pi * i / 6.0 + t * math.pi / 6.0
        for side in (lam, lam + math.pi):
            w = r * abs(math.sin(side))
            near = 0.5 + 0.5 * math.cos(side)
            if near <= 0.5:
                continue                                   # only the front halves show, like the reference
            pa = skia.Path()
            if w > 0.002:
                pa.addArc(c.r(cx - w, cy - r, cx + w, cy + r), -90 if math.sin(side) >= 0 else 90, 180)
            else:
                pa.moveTo(c.p(cx, cy - r))
                pa.lineTo(c.p(cx, cy + r))
            c.neon(pa, 0.022, alpha=min(1.0, (near - 0.5) * 2 / 0.35), glow=0.3)
    c.c.restore()
    c.neon(globe, 0.032, glow=0.55)
    orbit(0.0, math.pi, 1.0)                               # the near half, in front of the globe
    if front:
        satellite()


draw_web.pal = lambda t: mix_pal(PAL["web"], WEB_BLUE, 0.55 * wave(t))


# ------------------------------------------------------------------------------------------------- plan, hand-off
@loop(5.2)
def draw_plan(c, t):
    """The plan's steps: each one lights up while it is worked on, then gets its check."""
    ys = [0.25, 0.42, 0.59, 0.76]
    ends = [0.78, 0.62, 0.76, 0.6]
    x, r = 0.28, 0.055
    fade = 1.0 if t < 0.84 else 1 - ease((t - 0.84) / 0.16)
    span = 0.8 / len(ys)
    for i, (y, xe) in enumerate(zip(ys, ends)):
        local = (t - i * span) / span
        work = clamp(local * 4) * (1 - clamp((local - 0.75) * 4))
        done = ease(clamp((local - 0.75) * 4)) * fade
        c.c.drawLine(c.p(0.39, y), c.p(xe, y), c.paint(shader=c.lgrad((0.39, 0), (xe, 0), [
            (0.0, c.pal["sym"], 0.85), (1.0, c.pal["sym2"], 0.55)]), stroke=0.04))
        if work + done > 0.002:
            c.neon(c.path([(0.39, y), (xe, y)]), 0.04, color="#ffffff", alpha=0.85 * max(work, done * 0.6),
                   glow=0.45)
        c.c.drawCircle(c.p(x, y), c.u(r), c.paint(shader=c.glass()))
        c.neon(c.circle(x, y, r), 0.022, color=c.pal["sym2"], glow=0.2)
        if work > 0.002:
            g = r * (1.45 + 0.3 * wave(clamp(local), 1.5))
            c.c.drawCircle(c.p(x, y), c.u(g), c.paint("#ffffff", alpha=0.3 * work, blur=0.02))
            c.neon(c.circle(x, y, r), 0.024, color="#ffffff", alpha=work, glow=0.5)
            c.c.drawCircle(c.p(x, y), c.u(r * 0.62), c.paint(shader=c.rgrad(x - 0.015, y - 0.015, r,
                                                                             "#ffffff", c.pal["sym2"]), alpha=work))
        if done > 0.002:
            c.glow_fill(c.circle(x, y, r * (0.8 + 0.2 * done)), shader=c.rgrad(x - 0.015, y - 0.02, r * 1.2,
                                                                                "#ffffff", c.pal["sym2"]),
                        color="#ffffff", alpha=done, glow=0.35)
            c.c.drawPath(c.path([(x - r * 0.45, y), (x - r * 0.1, y + r * 0.35), (x + r * 0.5, y - r * 0.38)]),
                         c.paint(mix(c.pal["bot"], "#000000", 0.4), alpha=done, stroke=0.022))


def _person(c, x, y, r, ring, body, inside, lit=0.0):
    if lit > 0.002:
        c.c.drawCircle(c.p(x, y), c.u(r * 1.5), c.paint(ring, alpha=0.45 * lit, blur=0.035))
    c.c.drawCircle(c.p(x, y), c.u(r), c.paint(inside))
    c.c.save()
    c.c.clipPath(c.circle(x, y, r * 0.93), skia.ClipOp.kIntersect, True)
    c.c.drawCircle(c.p(x, y - r * 0.25), c.u(r * 0.3), c.paint(body))
    c.c.drawOval(c.r(x - r * 0.6, y + r * 0.15, x + r * 0.6, y + r * 1.15), c.paint(body))
    c.c.restore()
    c.neon(c.circle(x, y, r), 0.024, color=ring, glow=0.35 + 0.4 * lit)


@loop(2.9)
def draw_delegate(c, t):
    """A note travels along the line from one agent to the other, who lights up as it arrives."""
    L, R, pr = (0.27, 0.65), (0.73, 0.65), 0.13
    arc = skia.Path()
    arc.moveTo(c.p(L[0] + 0.06, L[1] - pr + 0.01))
    arc.cubicTo(c.p(0.41, 0.1), c.p(0.59, 0.1), c.p(R[0] - 0.06, R[1] - pr + 0.01))
    c.neon(arc, 0.012, color=mix(c.pal["sym"], c.pal["top"], 0.3), alpha=0.75, glow=0.25)
    got = clamp(1 - abs(t - 0.6) / 0.14)
    _person(c, L[0], L[1], pr, "#ece9f5", "#dcd8ea", c.shade(0.18))
    _person(c, R[0], R[1], pr, c.pal["sym"], c.pal["sym"], c.shade(0.1), lit=got)
    sink = 0.0
    if t < 0.08:
        u, k, s = 0.0, 1.0, 1.0                                   # waiting at the start
    elif t < 0.55:
        u, k, s = ease((t - 0.08) / 0.47), 1.0, 1.0
    elif t < 0.66:
        sink = ease((t - 0.55) / 0.11)
        u, k, s = 1.0, 1 - sink, 1 - 0.35 * sink
    elif t < 0.72:
        u, k, s = 0.0, 0.0, 1.0
    else:
        g = ease((t - 0.72) / 0.18)
        u, k, s = 0.0, g, 0.75 + 0.25 * g
    if k > 0.002:
        x, y = _unit(c, _along(arc, u))
        y += 0.06 * sink
        w, h = 0.055 * s, 0.074 * s
        note = _rr_path(c, x - w, y - h, x + w, y + h, 0.012)
        c.glow_fill(note, shader=c.vgrad(y - h, y + h, mix(c.pal["sym"], "#ffffff", 0.35), c.pal["sym2"]),
                    alpha=k, glow=0.55)


# ------------------------------------------------------------------------------------------------- states
@loop(2.0)
def draw_wait(c, t):
    """Waiting for you: a glowing ring with a question mark, breathing, with a soft ripple."""
    cx, cy = 0.5, 0.52
    k = wave(t)
    c.c.drawCircle(c.p(cx, cy), c.u(0.29), c.paint(mix(c.pal["bot"], "#000000", 0.2), alpha=0.45, blur=0.02))
    u = t
    c.c.drawCircle(c.p(cx, cy), c.u(0.23 + 0.08 * ease_out(u)), c.paint(c.pal["sym2"], alpha=0.4 * (1 - u) ** 1.5 * ease(u / 0.2),
                                                                        stroke=0.012))
    rr = 0.19 * (1 + 0.03 * k)
    c.c.drawCircle(c.p(cx, cy), c.u(rr), c.paint(c.shade(0.2)))
    c.neon(c.circle(cx, cy, rr), 0.052, shader=c.vgrad(cy - rr, cy + rr, mix(c.pal["sym"], "#ffffff", 0.25),
                                                       c.pal["sym2"]), glow=0.5 + 0.3 * k)
    font = skia.Font(skia.Typeface("Inter", skia.FontStyle.Bold()), c.u(0.23))
    w = font.measureText("?")
    c.c.drawString("?", c.p(cx, cy).x() - w / 2, c.p(cx, cy + 0.083).y(), font, c.paint(c.pal["sym"], alpha=0.5,
                                                                                         blur=0.012))
    c.c.drawString("?", c.p(cx, cy).x() - w / 2, c.p(cx, cy + 0.083).y(), font,
                   c.paint(shader=c.vgrad(cy - 0.08, cy + 0.08, mix(c.pal["sym"], "#ffffff", 0.2), c.pal["sym2"])))


def _shield(c, cx, cy, r):
    """A rounded badge shield: a domed top, smooth shoulders, a soft point at the bottom."""
    pa = skia.Path()
    pa.moveTo(c.p(cx, cy - 0.9 * r))
    pa.cubicTo(c.p(cx + 0.55 * r, cy - 0.9 * r), c.p(cx + 0.96 * r, cy - 0.8 * r), c.p(cx + 0.96 * r, cy - 0.42 * r))
    pa.cubicTo(c.p(cx + 0.96 * r, cy + 0.25 * r), c.p(cx + 0.55 * r, cy + 0.74 * r), c.p(cx, cy + r))
    pa.cubicTo(c.p(cx - 0.55 * r, cy + 0.74 * r), c.p(cx - 0.96 * r, cy + 0.25 * r), c.p(cx - 0.96 * r, cy - 0.42 * r))
    pa.cubicTo(c.p(cx - 0.96 * r, cy - 0.8 * r), c.p(cx - 0.55 * r, cy - 0.9 * r), c.p(cx, cy - 0.9 * r))
    pa.close()
    return pa


@loop(2.0)
def draw_blocked(c, t):
    """Stopped by a safety rule: a shield with a cross, its glow pulsing."""
    cx, cy, r = 0.5, 0.49, 0.25
    k = wave(t)
    sh = _shield(c, cx, cy, r)
    c.c.drawPath(sh, c.paint(c.shade(0.08), alpha=0.5))
    c.neon(sh, 0.036, glow=0.45 + 0.4 * k)
    q = 0.068
    for a, b in (((-q, -q), (q, q)), ((-q, q), (q, -q))):
        c.neon(c.path([(cx + a[0], cy - 0.005 + a[1]), (cx + b[0], cy - 0.005 + b[1])]), 0.048,
               glow=0.45 + 0.3 * k)


draw_blocked.glow = lambda t: 0.8 + 0.4 * wave(t)


def _dots(c, xs, y, t, phase=0.18, r=0.03):
    for i, x in enumerate(xs):
        k = wave(t, 1, -i * phase)
        c.c.drawCircle(c.p(x, y - 0.02 * k), c.u(r * (0.85 + 0.25 * k)), c.paint("#ffffff", alpha=0.7 + 0.3 * k))


@loop(1.6)
def draw_think(c, t):
    """Thinking: a cloud with three dots rising and falling in turn."""
    cx, cy = 0.53, 0.42
    cloud = skia.Path()
    for dx, dy, rr in ((-0.17, 0.04, 0.12), (-0.06, -0.07, 0.15), (0.1, -0.06, 0.13), (0.2, 0.04, 0.1),
                       (0.02, 0.07, 0.14)):
        q = c.p(cx + dx, cy + dy)
        cloud.addCircle(q.x(), q.y(), c.u(rr))
    cloud = skia.Op(cloud, skia.Path(), skia.PathOp.kUnion_PathOp)
    c.neon(cloud, 0.028, glow=0.35)
    for x, y, rr in ((0.31, 0.7, 0.032), (0.24, 0.79, 0.019)):
        c.neon(c.circle(x, y, rr), 0.02, glow=0.3)
    _dots(c, (cx - 0.1, cx, cx + 0.1), cy + 0.02, t)


@loop(3.0)
def draw_idle(c, t):
    """Idle: a calm dot inside two rings, with a slow ripple."""
    cx, cy = 0.5, 0.5
    k = wave(t)
    u = t
    c.neon(c.circle(cx, cy, 0.13 + 0.17 * ease_out(u)), 0.016, alpha=0.55 * (1 - u) ** 1.4 * ease(u / 0.2), glow=0.2)
    c.neon(c.circle(cx, cy, 0.25), 0.028, alpha=0.8, glow=0.3)
    c.neon(c.circle(cx, cy, 0.18), 0.028, alpha=0.95, glow=0.3)
    r = 0.1 + 0.01 * k
    c.glow_fill(c.circle(cx, cy, r), shader=c.rgrad(cx - 0.025, cy - 0.03, r * 1.5, "#ffffff", c.pal["sym2"]),
                color="#ffffff", glow=0.3 + 0.25 * k)


@loop(2.0)
def draw_done(c, t):
    """Done: a ring with a check, softly glowing."""
    cx, cy, r = 0.5, 0.5, 0.235
    k = wave(t)
    c.c.drawCircle(c.p(cx, cy), c.u(r), c.paint(c.shade(0.1), alpha=0.5))
    c.neon(c.circle(cx, cy, r), 0.045, glow=0.45 + 0.35 * k)
    c.neon(c.path([(cx - 0.11, cy + 0.005), (cx - 0.035, cy + 0.08), (cx + 0.12, cy - 0.08)]), 0.055,
           glow=0.45 + 0.3 * k)


@loop(1.6)
def draw_say(c, t):
    """Says: a speech bubble with three dots rising and falling in turn."""
    bub = skia.Path().addRRect(c.rrect(0.2, 0.26, 0.8, 0.64, 0.07))
    bub = skia.Op(bub, c.path([(0.3, 0.62), (0.265, 0.79), (0.42, 0.62)], close=True), skia.PathOp.kUnion_PathOp)
    c.neon(bub, 0.03, glow=0.3)
    _dots(c, (0.39, 0.5, 0.61), 0.46, t, phase=0.2)


@loop(4.0)
def draw_quiet(c, t):
    """No news: a pause sign that breathes very slowly."""
    cx, cy = 0.5, 0.5
    k = wave(t)
    c.neon(c.circle(cx, cy, 0.23), 0.034, alpha=0.85 + 0.15 * k, glow=0.15 + 0.15 * k)
    for dx in (-0.06, 0.06):
        c.c.drawRRect(c.rrect(cx + dx - 0.03, cy - 0.1, cx + dx + 0.03, cy + 0.1, 0.015),
                      c.paint(shader=c.vgrad(cy - 0.085, cy + 0.085, c.pal["sym"], c.pal["sym2"]),
                              alpha=0.85 + 0.15 * k))


ICONS = {k[5:]: v for k, v in globals().items() if k.startswith("draw_") and callable(v)}
