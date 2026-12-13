"""Shared drawing helpers for the pre-rendered overlay icons, in the style of the owner's reference sheet: a dark
glass tile tinted with the kind's colour, a thin bright neon edge with a soft glow, and a neon line symbol."""
import math
import skia

# Colours per kind, read from the owner's reference sheet (tile top/bottom, edge, symbol, second symbol colour).
PAL = {
    "read":     dict(top="#2c3b76", bot="#2d2d69", rim="#6f8cff", sym="#5f8dff", sym2="#9070ff"),
    "search":   dict(top="#50306c", bot="#432960", rim="#a97ee6", sym="#c596ff", sym2="#a26cf2"),
    "edit":     dict(top="#7c4f1b", bot="#6a3d14", rim="#f2b45c", sym="#ffab3a", sym2="#ff9426"),
    "build":    dict(top="#76341a", bot="#5f2913", rim="#e8804f", sym="#ff7b35", sym2="#ff5f1f"),
    "test":     dict(top="#2e6342", bot="#204e34", rim="#7fe6a2", sym="#5cf08f", sym2="#38d873"),
    "editor":   dict(top="#1b5c60", bot="#164853", rim="#5ad2d6", sym="#2fe6e2", sym2="#3a86ff"),
    "vcs":      dict(top="#5e2854", bot="#4f1e46", rim="#da70c3", sym="#ff52c2", sym2="#e02ea0"),
    "shell":    dict(top="#454a52", bot="#3a3e46", rim="#a9aeb7", sym="#c9cdd2", sym2="#9aa0a8"),
    "web":      dict(top="#1b5361", bot="#134353", rim="#5fd2de", sym="#3fe2ec", sym2="#2bb8e6"),
    "plan":     dict(top="#545b64", bot="#454b54", rim="#c8ced6", sym="#eef1f5", sym2="#b9bfc8"),
    "delegate": dict(top="#433461", bot="#372a52", rim="#8e76c6", sym="#b590ff", sym2="#8f62ee"),
    "wait":     dict(top="#6c5029", bot="#584022", rim="#e6c77e", sym="#ffd34f", sym2="#f2b42a"),
    "blocked":  dict(top="#5d2739", bot="#4c1f2f", rim="#d65a74", sym="#ff5a78", sym2="#ff3d5f"),
    "think":    dict(top="#4a5869", bot="#3d4855", rim="#97a6b7", sym="#e8edf3", sym2="#c2cad5"),
    "idle":     dict(top="#5e636c", bot="#4e525a", rim="#d2d6db", sym="#f0f2f5", sym2="#c9ced5"),
    "done":     dict(top="#235a40", bot="#1b4832", rim="#80e5a8", sym="#55f096", sym2="#33d97a"),
    "say":      dict(top="#585e69", bot="#4a505a", rim="#b5bcc7", sym="#e6e9ee", sym2="#c4c9d1"),
    "quiet":    dict(top="#32353b", bot="#2a2d32", rim="#62676e", sym="#a4a8af", sym2="#80848b"),
}
KIND = {k: v["sym"] for k, v in PAL.items()}
MARGIN = 0.12          # room around the tile for its glow, as a share of the tile
GLOW = 0.72            # every glow's strength (1 = as first drawn; the owner asked for slightly less)
SHADOW = dict(dy=0.018, sigma=0.008, alpha=0.55)   # the crisp drop shadow under everything on the tile
RADIUS = 0.165         # tile corner radius, as a share of the tile


def rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, k):
    ra, rb = rgb(a), rgb(b)
    k = max(0.0, min(1.0, k))
    return "#%02x%02x%02x" % tuple(int(round(x + (y - x) * k)) for x, y in zip(ra, rb))


def mix_pal(p, q, k):
    return {key: mix(p[key], q[key], k) for key in p}


def col(h, a=1.0):
    r, g, b = rgb(h)
    return skia.ColorSetARGB(int(round(max(0, min(1, a)) * 255)), r, g, b)


def clamp(u, lo=0.0, hi=1.0):
    return max(lo, min(hi, u))


def ease(u):
    u = clamp(u)
    return 0.5 - 0.5 * math.cos(math.pi * u)


def ease_out(u):
    u = clamp(u)
    return 1 - (1 - u) ** 3


def wave(t, cycles=1.0, phase=0.0):
    """0..1..0 smoothly; t is the loop phase 0..1 (seamless when cycles is whole)."""
    return 0.5 - 0.5 * math.cos(2 * math.pi * (t * cycles + phase))


class Ctx(object):
    """One tile on a canvas: unit coordinates 0..1 inside the tile."""

    def __init__(self, canvas, S, kind, pal=None):
        self.c, self.S, self.kind = canvas, float(S), kind
        self.o = S * MARGIN
        self.pal = pal or PAL[kind]
        self.base = self.pal["sym"]

    # geometry
    def p(self, x, y):
        return skia.Point(self.o + x * self.S, self.o + y * self.S)

    def r(self, x0, y0, x1, y1):
        return skia.Rect(self.o + x0 * self.S, self.o + y0 * self.S, self.o + x1 * self.S, self.o + y1 * self.S)

    def u(self, v):
        return v * self.S

    def rrect(self, x0, y0, x1, y1, rad):
        return skia.RRect.MakeRectXY(self.r(x0, y0, x1, y1), self.u(rad), self.u(rad))

    def path(self, pts, close=False):
        pa = skia.Path()
        pa.moveTo(self.p(*pts[0]))
        for q in pts[1:]:
            pa.lineTo(self.p(*q))
        if close:
            pa.close()
        return pa

    def circle(self, x, y, rad):
        q = self.p(x, y)
        return skia.Path().addCircle(q.x(), q.y(), self.u(rad))

    # paints
    def paint(self, color=None, alpha=1.0, stroke=None, cap="round", blur=None, shader=None):
        p = skia.Paint(AntiAlias=True)
        if blur:
            alpha = alpha * GLOW                 # blurred paint is glow: all glows share one strength
        if color is not None:
            p.setColor(col(color, alpha))
        if shader is not None:
            p.setShader(shader)
            if alpha < 1.0:
                p.setAlphaf(clamp(alpha))
        if stroke is not None:
            p.setStyle(skia.Paint.kStroke_Style)
            p.setStrokeWidth(self.u(stroke))
            p.setStrokeCap({"round": skia.Paint.kRound_Cap, "butt": skia.Paint.kButt_Cap}[cap])
            p.setStrokeJoin(skia.Paint.kRound_Join)
        if blur:
            p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, self.u(blur)))
        return p

    def vgrad(self, y0, y1, c0, c1, a0=1.0, a1=1.0):
        return skia.GradientShader.MakeLinear([self.p(0, y0), self.p(0, y1)], [col(c0, a0), col(c1, a1)])

    def lgrad(self, p0, p1, stops):
        """Linear gradient with stops [(position, colour, alpha), ...]."""
        return skia.GradientShader.MakeLinear([self.p(*p0), self.p(*p1)], [col(c, a) for _, c, a in stops],
                                              [q for q, _, _ in stops])

    def rgrad(self, x, y, rad, c0, c1, a0=1.0, a1=1.0):
        return skia.GradientShader.MakeRadial(self.p(x, y), self.u(rad), [col(c0, a0), col(c1, a1)])

    def symgrad(self, x0=0.2, y0=0.2, x1=0.8, y1=0.8):
        """The symbol colour running into its second colour, top left to bottom right."""
        return self.lgrad((x0, y0), (x1, y1), [(0.0, self.pal["sym"], 1.0), (1.0, self.pal["sym2"], 1.0)])

    def inner(self, k=0.28):
        """A dark tone from the tile's colour (used sparingly: the reference leaves most shapes see-through)."""
        return mix(self.pal["bot"], "#000000", k)

    def shade(self, k=0.1):
        """The tile's own middle colour, darkened a little: for the few insides the reference shades lightly."""
        return mix(mix(self.pal["top"], self.pal["bot"], 0.5), "#000000", k)

    def glass(self):
        """The tile body's own gradient: filling a shape with it makes the shape look hollow (see-through)."""
        P = self.pal
        return self.lgrad((0.1, 0.0), (0.9, 1.0), [(0.0, mix(P["top"], "#ffffff", 0.05), 1.0), (0.55, P["top"], 1.0),
                                                    (1.0, mix(P["bot"], P["top"], 0.4), 1.0)])

    # -- the tile ---------------------------------------------------------------------------------------------------
    def tile_rrect(self):
        return self.rrect(0, 0, 1, 1, RADIUS)

    def tile(self, glow=1.0):
        P = self.pal
        rr = self.tile_rrect()
        # the soft neon glow around the edge
        self.c.drawRRect(rr, self.paint(P["rim"], alpha=0.2 * glow, blur=0.035))
        # dark tinted glass: lighter top left, deeper bottom right
        self.c.drawRRect(rr, self.paint(shader=self.glass()))
        self.c.save()
        self.c.clipRRect(rr, skia.ClipOp.kIntersect, True)
        # a faint sheen from the top left
        self.c.drawCircle(self.p(0.18, 0.05), self.u(0.85), self.paint(shader=self.rgrad(
            0.18, 0.05, 0.85, "#ffffff", "#ffffff", 0.07, 0.0)))
        # the edge's light, bleeding a little into the glass
        self.c.drawRRect(rr, self.paint(P["rim"], alpha=0.16 * glow, stroke=0.06, blur=0.03))
        self.c.restore()
        # the neon edge itself
        edge = self.rrect(0.009, 0.009, 0.991, 0.991, RADIUS - 0.009)
        self.c.drawRRect(edge, self.paint(stroke=0.018, shader=self.lgrad((0, 0), (0, 1), [
            (0.0, mix(P["rim"], "#ffffff", 0.12), 0.95), (1.0, mix(P["rim"], P["bot"], 0.2), 0.85)])))

    # -- neon strokes and fills -------------------------------------------------------------------------------------
    def neon(self, path, width, color=None, shader=None, glow=0.42, alpha=1.0, cap="round"):
        """A bright line with a soft glow under it."""
        color = color or self.pal["sym"]
        if glow > 0 and alpha > 0:
            self.c.drawPath(path, self.paint(color, alpha=glow * alpha, stroke=width * 1.6, blur=width * 0.9,
                                             cap=cap))
        self.c.drawPath(path, self.paint(color if shader is None else None, alpha=alpha, stroke=width, cap=cap,
                                         shader=shader))

    def glow_fill(self, path, shader=None, color=None, glow=0.5, alpha=1.0, blur=0.025):
        color = color or self.pal["sym"]
        if glow > 0 and alpha > 0:
            self.c.drawPath(path, self.paint(color, alpha=glow * alpha, blur=blur))
        self.c.drawPath(path, self.paint(color if shader is None else None, shader=shader, alpha=alpha))


def render(draw, kind, S, t, tile=True):
    """One frame (RGBA numpy array) of a kind's icon at tile size S, loop phase t."""
    full = int(round(S * (1 + 2 * MARGIN)))
    surface = skia.Surface(full, full)
    c = surface.getCanvas()
    c.clear(skia.ColorTRANSPARENT)
    pal = getattr(draw, "pal", None)
    ctx = Ctx(c, S, kind, pal(t) if pal else None)
    if tile:
        ctx.tile(glow=getattr(draw, "glow", lambda t: 1.0)(t))
        c.save()
        c.clipRRect(ctx.tile_rrect(), skia.ClipOp.kIntersect, True)    # every glow stays inside its tile
    # everything drawn on the tile casts a short, crisp shadow downwards
    sp = skia.Paint()
    sp.setImageFilter(skia.ImageFilters.DropShadow(0, ctx.u(SHADOW["dy"]), ctx.u(SHADOW["sigma"]),
                                                   ctx.u(SHADOW["sigma"]), col("#000000", SHADOW["alpha"])))
    c.saveLayer(None, sp)
    draw(ctx, t)
    c.restore()
    if tile:
        c.restore()
    img = surface.makeImageSnapshot()
    return img.toarray(colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kUnpremul_AlphaType)
