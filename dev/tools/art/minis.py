"""The small, still icons for the rows (and the top bar's chip): the same dark glass tile with a simple neon sign in the
kind's colour that reads at 15 to 36 pixels."""
import math
import skia
from style import mix, render

MINI = {}


def mini(kind):
    def deco(fn):
        MINI[kind] = fn
        return fn
    return deco


def W(c, w=0.085):
    return c.paint(shader=c.symgrad(0.2, 0.2, 0.8, 0.8), stroke=w)


def F(c):
    return c.paint(shader=c.symgrad(0.2, 0.2, 0.8, 0.8))


def _doc(c, lines=True):
    c.c.drawPath(c.path([(0.62, 0.2), (0.28, 0.2), (0.28, 0.8), (0.72, 0.8), (0.72, 0.3), (0.62, 0.2), (0.62, 0.3),
                         (0.72, 0.3)]), W(c, 0.075))
    if lines:
        for y in (0.45, 0.6):
            c.c.drawLine(c.p(0.38, y), c.p(0.62, y), W(c, 0.07))


@mini("read")
def m_read(c):
    _doc(c)


@mini("search")
def m_search(c):
    c.c.drawCircle(c.p(0.45, 0.45), c.u(0.19), W(c, 0.09))
    c.c.drawLine(c.p(0.59, 0.59), c.p(0.75, 0.75), W(c, 0.12))


@mini("edit")
def m_edit(c):
    c.c.save()
    c.c.translate(c.p(0.5, 0.5).x(), c.p(0.5, 0.5).y())
    c.c.rotate(-45)
    u = c.u
    c.c.drawRRect(skia.RRect.MakeRectXY(skia.Rect(-u(0.08), -u(0.3), u(0.08), u(0.18)), u(0.03), u(0.03)), F(c))
    tip = skia.Path()
    tip.moveTo(-u(0.08), u(0.22))
    tip.lineTo(u(0.08), u(0.22))
    tip.lineTo(0, u(0.36))
    tip.close()
    c.c.drawPath(tip, F(c))
    c.c.restore()


@mini("build")
def m_build(c):
    from icons import _gear_path
    pa = _gear_path(c, 0.5, 0.5, 0.22, 8, 0.0)
    c.c.drawPath(pa, F(c))


@mini("test")
def m_test(c):
    c.c.drawRRect(c.rrect(0.25, 0.25, 0.75, 0.75, 0.1), W(c, 0.075))
    c.c.drawPath(c.path([(0.36, 0.5), (0.46, 0.6), (0.65, 0.4)]), W(c, 0.09))


@mini("done")
def m_done(c):
    c.c.drawCircle(c.p(0.5, 0.5), c.u(0.25), W(c, 0.08))
    c.c.drawPath(c.path([(0.38, 0.5), (0.47, 0.59), (0.63, 0.41)]), W(c, 0.09))


@mini("editor")
def m_editor(c):
    top = [(0.5, 0.22), (0.76, 0.36), (0.5, 0.5), (0.24, 0.36)]
    c.c.drawPath(c.path(top, close=True), c.paint(c.pal["sym"], alpha=0.45))
    c.c.drawPath(c.path([(0.5, 0.22), (0.76, 0.36), (0.76, 0.64), (0.5, 0.78), (0.24, 0.64), (0.24, 0.36)],
                        close=True), W(c, 0.07))
    c.c.drawPath(c.path([(0.24, 0.36), (0.5, 0.5), (0.76, 0.36)]), W(c, 0.06))
    c.c.drawLine(c.p(0.5, 0.5), c.p(0.5, 0.78), W(c, 0.06))


@mini("vcs")
def m_vcs(c):
    c.c.drawLine(c.p(0.14, 0.5), c.p(0.86, 0.5), W(c, 0.06))
    for x in (0.27, 0.5):
        c.c.drawCircle(c.p(x, 0.5), c.u(0.085), c.paint(shader=c.glass()))
        c.c.drawCircle(c.p(x, 0.5), c.u(0.085), W(c, 0.06))
    c.c.drawCircle(c.p(0.73, 0.5), c.u(0.1), F(c))


@mini("shell")
def m_shell(c):
    c.c.drawPath(c.path([(0.3, 0.36), (0.44, 0.5), (0.3, 0.64)]), W(c, 0.09))
    c.c.drawLine(c.p(0.5, 0.66), c.p(0.7, 0.66), W(c, 0.09))


@mini("web")
def m_web(c):
    c.c.drawCircle(c.p(0.5, 0.5), c.u(0.26), W(c, 0.065))
    c.c.drawOval(c.r(0.4, 0.24, 0.6, 0.76), W(c, 0.055))
    c.c.drawLine(c.p(0.24, 0.5), c.p(0.76, 0.5), W(c, 0.055))


@mini("plan")
def m_plan(c):
    for i, y in enumerate((0.3, 0.5, 0.7)):
        c.c.drawCircle(c.p(0.3, y), c.u(0.05), F(c))
        c.c.drawLine(c.p(0.42, y), c.p(0.72 if i != 1 else 0.6, y), W(c, 0.07))


@mini("delegate")
def m_delegate(c):
    for x in (0.3, 0.7):
        c.c.drawCircle(c.p(x, 0.42), c.u(0.08), F(c))
        c.c.drawArc(c.r(x - 0.13, 0.54, x + 0.13, 0.8), 180, 180, True, F(c))
    pa = skia.Path()
    pa.moveTo(c.p(0.4, 0.26))
    pa.quadTo(c.p(0.5, 0.16), c.p(0.6, 0.26))
    c.c.drawPath(pa, W(c, 0.05))


@mini("wait")
def m_wait(c):
    c.c.drawCircle(c.p(0.5, 0.5), c.u(0.26), W(c, 0.07))
    f = skia.Font(skia.Typeface("Inter", skia.FontStyle.Bold()), c.u(0.34))
    w = f.measureText("?")
    c.c.drawString("?", c.p(0.5, 0.5).x() - w / 2, c.p(0.5, 0.62).y(), f, F(c))


@mini("blocked")
def m_blocked(c):
    pts = [(0.5, 0.22), (0.74, 0.32), (0.72, 0.56), (0.5, 0.78), (0.28, 0.56), (0.26, 0.32)]
    c.c.drawPath(c.path(pts, close=True), W(c, 0.07))
    c.c.drawLine(c.p(0.42, 0.42), c.p(0.58, 0.58), W(c, 0.07))
    c.c.drawLine(c.p(0.42, 0.58), c.p(0.58, 0.42), W(c, 0.07))


@mini("think")
def m_think(c):
    for x in (0.34, 0.5, 0.66):
        c.c.drawCircle(c.p(x, 0.5), c.u(0.065), F(c))


@mini("say")
def m_say(c):
    bub = skia.Path()
    bub.addRRect(c.rrect(0.22, 0.25, 0.78, 0.64, 0.12))
    bub = skia.Op(bub, c.path([(0.32, 0.6), (0.3, 0.78), (0.46, 0.6)], close=True), skia.PathOp.kUnion_PathOp)
    c.c.drawPath(bub, F(c))


@mini("idle")
def m_idle(c):
    c.c.drawCircle(c.p(0.5, 0.5), c.u(0.25), W(c, 0.07))
    c.c.drawCircle(c.p(0.5, 0.5), c.u(0.09), F(c))


@mini("quiet")
def m_quiet(c):
    c.c.drawCircle(c.p(0.5, 0.5), c.u(0.26), W(c, 0.07))
    for x in (0.44, 0.56):
        c.c.drawLine(c.p(x, 0.4), c.p(x, 0.6), W(c, 0.08))


def render_mini(kind, S):
    fn = MINI[kind]
    return render(lambda c, t: fn(c), kind, S, 0.0)
