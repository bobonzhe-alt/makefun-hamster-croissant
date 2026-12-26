#!/usr/bin/env python3
"""Hamster vs. Croissant: the wordless rescue.

A small, determined hamster in a red scarf hauls a bakery croissant
several times its own size across a cozy kitchen counter with a rope,
leaning back with gritted teeth, braced feet, dust puffs and a trail
of crumbs and paw prints, heading for one very optimistic little
plate. Absolutely no words anywhere: no speech, no captions, no
sound-effect lettering, no text at all.

Pure standard library. The scene is rasterised by hand (ellipses,
rotated ellipses, polygons, capsules, tapered bezier paths, alpha
blending) into three channel planes at 2x supersampling, box-downscaled
to 1024x1024, and encoded as a PNG with zlib + struct. Deterministic:
no randomness, no clock, no network.
"""

import binascii
import math
import os
import struct
import zlib

SIZE = 1024          # final image is SIZE x SIZE
SS = 2               # supersampling factor
N = SIZE * SS        # internal raster size

# ---------------------------------------------------------------- palette
OUT = (94, 52, 34)        # warm dark-brown cartoon outline
CREAM = (255, 244, 220)
WHITE = (255, 252, 244)
FUR = (240, 166, 88)      # hamster orange
FUR_D = (219, 138, 66)
PINK = (244, 158, 170)
RED = (205, 64, 56)
WOOD = (198, 142, 88)
WOOD_D = (154, 102, 60)
WOOD_XD = (114, 72, 44)
ROPE = (198, 160, 104)
GREEN = (104, 172, 96)

_tables = {}


def _blend_table(src, a):
    key = (src, a)
    t = _tables.get(key)
    if t is None:
        ia = 255 - a
        t = bytes((src * a + v * ia + 127) // 255 for v in range(256))
        _tables[key] = t
    return t


class Canvas:
    """RGB raster in three channel planes; API coords are in 1024 space."""

    def __init__(self):
        self.p = [bytearray(N * N) for _ in range(3)]

    # -- low level -----------------------------------------------------
    def hspan(self, y, x0, x1, color, a=255):
        if y < 0 or y >= N:
            return
        x0 = max(0, x0)
        x1 = min(N, x1)
        if x1 <= x0:
            return
        base = y * N
        for i in range(3):
            plane = self.p[i]
            s, e = base + x0, base + x1
            if a >= 255:
                plane[s:e] = bytes((color[i],)) * (e - s)
            elif a > 0:
                plane[s:e] = plane[s:e].translate(_blend_table(color[i], a))

    # -- shapes --------------------------------------------------------
    def rect(self, x, y, w, h, color, a=255):
        x0, x1 = round(x * SS), round((x + w) * SS)
        for yy in range(round(y * SS), round((y + h) * SS)):
            self.hspan(yy, x0, x1, color, a)

    def vgrad(self, x, y, w, h, c0, c1):
        rows = round(h * SS)
        x0, x1 = round(x * SS), round((x + w) * SS)
        y0 = round(y * SS)
        for i in range(rows):
            t = i / max(1, rows - 1)
            c = tuple(round(c0[k] + (c1[k] - c0[k]) * t) for k in range(3))
            self.hspan(y0 + i, x0, x1, c)

    def ellipse(self, cx, cy, rx, ry, color, a=255):
        cxI, cyI, rxI, ryI = cx * SS, cy * SS, rx * SS, ry * SS
        for yy in range(math.floor(cyI - ryI), math.ceil(cyI + ryI)):
            dy = (yy + 0.5 - cyI) / ryI
            if -1.0 < dy < 1.0:
                dx = rxI * math.sqrt(1.0 - dy * dy)
                self.hspan(yy, round(cxI - dx), round(cxI + dx), color, a)

    def polygon(self, pts, color, a=255):
        P = [(x * SS, y * SS) for x, y in pts]
        ys = [p[1] for p in P]
        for yy in range(math.floor(min(ys)), math.ceil(max(ys))):
            yc = yy + 0.5
            xs = []
            for i in range(len(P)):
                x0, y0 = P[i]
                x1, y1 = P[(i + 1) % len(P)]
                if (y0 <= yc < y1) or (y1 <= yc < y0):
                    xs.append(x0 + (yc - y0) * (x1 - x0) / (y1 - y0))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.hspan(yy, round(xs[i]), round(xs[i + 1]), color, a)

    def rrect(self, x, y, w, h, r, color, a=255):
        for yy in range(round(y * SS), round((y + h) * SS)):
            cy = (yy + 0.5) / SS
            inset = 0.0
            if cy < y + r:
                d = (y + r) - cy
                inset = r - math.sqrt(max(0.0, r * r - d * d))
            elif cy > y + h - r:
                d = cy - (y + h - r)
                inset = r - math.sqrt(max(0.0, r * r - d * d))
            self.hspan(yy, round((x + inset) * SS),
                       round((x + w - inset) * SS), color, a)

    def capsule(self, p, q, r, color, a=255):
        dx, dy = q[0] - p[0], q[1] - p[1]
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln * r, dx / ln * r
        self.polygon([(p[0] + nx, p[1] + ny), (q[0] + nx, q[1] + ny),
                      (q[0] - nx, q[1] - ny), (p[0] - nx, p[1] - ny)],
                     color, a)
        self.ellipse(p[0], p[1], r, r, color, a)
        self.ellipse(q[0], q[1], r, r, color, a)

    def polyline(self, pts, r, color, a=255):
        for i in range(len(pts) - 1):
            self.capsule(pts[i], pts[i + 1], r, color, a)

    def path(self, pts, r0, r1, color, a=255):
        """Tapered stroke along a polyline (rope, whiskers, streaks)."""
        segs = []
        total = 0.0
        for i in range(len(pts) - 1):
            ln = math.hypot(pts[i + 1][0] - pts[i][0],
                            pts[i + 1][1] - pts[i][1])
            segs.append(ln)
            total += ln
        steps = max(2, int(total / 3.0))
        for s in range(steps + 1):
            d = total * s / steps
            acc = 0.0
            for i, ln in enumerate(segs):
                if acc + ln >= d or i == len(segs) - 1:
                    t = 0.0 if ln == 0 else min(1.0, (d - acc) / ln)
                    x = pts[i][0] + (pts[i + 1][0] - pts[i][0]) * t
                    y = pts[i][1] + (pts[i + 1][1] - pts[i][1]) * t
                    break
                acc += ln
            r = r0 + (r1 - r0) * (s / steps)
            self.ellipse(x, y, r, r, color, a)

    def arc(self, cx, cy, rx, ry, a0, a1, r, color, a=255):
        n = max(8, int(abs(a1 - a0) * max(rx, ry) / 6.0))
        pts = [(cx + rx * math.cos(a0 + (a1 - a0) * i / n),
                cy + ry * math.sin(a0 + (a1 - a0) * i / n))
               for i in range(n + 1)]
        self.polyline(pts, r, color, a)

    def rot_pts(self, cx, cy, rx, ry, deg, a0=0.0, a1=2 * math.pi, n=56):
        th = math.radians(deg)
        ct, st = math.cos(th), math.sin(th)
        pts = []
        for i in range(n + 1):
            t = a0 + (a1 - a0) * i / n
            ex, ey = rx * math.cos(t), ry * math.sin(t)
            pts.append((cx + ex * ct - ey * st, cy + ex * st + ey * ct))
        return pts

    def rot_ellipse(self, cx, cy, rx, ry, deg, color, a=255):
        self.polygon(self.rot_pts(cx, cy, rx, ry, deg), color, a)

    def rot_arc(self, cx, cy, rx, ry, deg, a0, a1, r, color, a=255):
        self.polyline(self.rot_pts(cx, cy, rx, ry, deg, a0, a1, 36),
                      r, color, a)

    def star(self, cx, cy, r, color, a=255):
        pts = []
        for i in range(8):
            t = math.pi / 4 * i - math.pi / 2
            rad = r if i % 2 == 0 else r * 0.34
            pts.append((cx + rad * math.cos(t), cy + rad * math.sin(t)))
        self.polygon(pts, color, a)

    # -- outlined variants ---------------------------------------------
    def ell_o(self, cx, cy, rx, ry, color, ow=5.0, oc=OUT, a=255):
        self.ellipse(cx, cy, rx + ow, ry + ow, oc, a)
        self.ellipse(cx, cy, rx, ry, color, a)

    def rot_ell_o(self, cx, cy, rx, ry, deg, color, ow=5.0, oc=OUT):
        self.rot_ellipse(cx, cy, rx + ow, ry + ow, deg, oc)
        self.rot_ellipse(cx, cy, rx, ry, deg, color)

    def poly_o(self, pts, color, ow=4.0, oc=OUT, a=255):
        self.polygon(pts, color, a)
        self.polyline(pts + [pts[0]], ow, oc, a)

    def capsule_o(self, p, q, r, color, ow=4.5, oc=OUT):
        self.capsule(p, q, r + ow, oc)
        self.capsule(p, q, r, color)

    def path_o(self, pts, r0, r1, color, ow=5.0, oc=OUT):
        self.path(pts, r0 + ow, r1 + ow, oc)
        self.path(pts, r0, r1, color)

    # -- output ----------------------------------------------------------
    def downscale(self):
        mask = int.from_bytes(b"\xfe" * SIZE, "big")
        one = int.from_bytes(b"\x01" * SIZE, "big")

        def avg(a, b):
            ia = int.from_bytes(a, "big")
            ib = int.from_bytes(b, "big")
            r = ((ia & mask) >> 1) + ((ib & mask) >> 1) + ((ia & ib) & one)
            return r.to_bytes(SIZE, "big")

        out = []
        for plane in self.p:
            small = bytearray(SIZE * SIZE)
            for oy in range(SIZE):
                r0 = plane[(2 * oy) * N:(2 * oy + 1) * N]
                r1 = plane[(2 * oy + 1) * N:(2 * oy + 2) * N]
                small[oy * SIZE:(oy + 1) * SIZE] = avg(
                    avg(r0[0::2], r0[1::2]), avg(r1[0::2], r1[1::2]))
            out.append(small)
        return out

    def png_bytes(self):
        chans = self.downscale()
        raw = bytearray()
        for oy in range(SIZE):
            row = bytearray(SIZE * 3)
            s = oy * SIZE
            row[0::3] = chans[0][s:s + SIZE]
            row[1::3] = chans[1][s:s + SIZE]
            row[2::3] = chans[2][s:s + SIZE]
            raw.append(0)
            raw += row

        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data
                    + struct.pack(">I", binascii.crc32(tag + data)
                                  & 0xFFFFFFFF))

        ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
                + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
                + chunk(b"IEND", b""))


def bez(p0, p1, p2, p3, n=30):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        pts.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0]
                    + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1]
                    + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return pts


def paw_print(c, x, y, s=1.0, a=110):
    c.ellipse(x, y, 11 * s, 9 * s, WOOD_XD, a)
    for dx, dy in ((-13, -9), (0, -13), (13, -9)):
        c.ellipse(x + dx * s, y + dy * s, 5 * s, 6.5 * s, WOOD_XD, a)


def crumb(c, x, y, r, col=(206, 132, 58)):
    c.ellipse(x, y, r, r * 0.72, col)
    c.ellipse(x - r * 0.35, y - r * 0.3, r * 0.55, r * 0.42, (232, 170, 96))
    c.ellipse(x + r * 0.3, y + r * 0.15, r * 0.22, r * 0.18, (150, 84, 36))


# ------------------------------------------------------------------- scene
def draw():
    c = Canvas()

    # ---- cozy kitchen wall --------------------------------------------
    c.vgrad(0, 0, SIZE, SIZE, (253, 232, 198), (244, 202, 154))
    c.ellipse(720, 620, 470, 420, (255, 222, 164), 50)   # warm glow
    c.ellipse(300, 560, 340, 330, (255, 228, 178), 45)

    # ---- window with morning light (top left) --------------------------
    c.rrect(56, 76, 276, 316, 26, WOOD_D)
    c.vgrad(74, 94, 240, 280, (168, 218, 242), (255, 238, 192))
    c.ellipse(252, 158, 62, 62, (255, 226, 130), 120)    # sun glow
    c.ell_o(252, 158, 38, 38, (255, 214, 92), 4)
    for cx, cy in ((138, 196), (150, 292), (262, 300)):  # clouds, in-frame
        c.ellipse(cx, cy, 36, 15, WHITE, 200)
        c.ellipse(cx + 24, cy - 10, 26, 13, WHITE, 200)
    # hills clipped to the window opening (x 74..314, sill at y 374)
    for hx, hy, hrx, hry, col in ((150, 404, 128, 66, (140, 196, 120)),
                                  (292, 412, 116, 58, (112, 178, 104))):
        pts = [(74, 374)]
        for i in range(25):
            t = math.pi + math.pi * i / 24
            pts.append((min(314, max(74, hx + hrx * math.cos(t))),
                        hy + hry * math.sin(t)))
        pts.append((314, 374))
        c.polygon(pts, col)
    c.rect(188, 94, 12, 280, WOOD_D)                     # cross bars
    c.rect(74, 222, 240, 12, WOOD_D)
    c.polyline([(56, 102), (56, 366), (82, 392), (306, 392), (332, 366),
                (332, 102), (306, 76), (82, 76), (56, 102)], 7, WOOD_XD)
    c.rrect(40, 388, 308, 20, 7, WOOD_D)                 # sill
    # potted plant on the sill
    c.poly_o([(272, 388), (322, 388), (314, 344), (280, 344)],
             (196, 104, 70), 4)
    for dx, dy, deg in ((-16, -34, -32), (0, -46, 0), (18, -32, 34),
                        (-26, -16, -58), (28, -14, 58)):
        c.rot_ellipse(297 + dx, 344 + dy, 12, 26, deg, GREEN)
    # light rays slanting onto the counter
    c.polygon([(90, 392), (300, 392), (560, 700), (300, 730)],
              (255, 242, 196), 42)
    c.polygon([(330, 200), (332, 392), (700, 760), (560, 700)],
              (255, 242, 196), 30)

    # ---- bunting (plain flags, no letters) ------------------------------
    pts = bez((372, 64), (560, 138), (800, 138), (1004, 56))
    c.polyline(pts, 3, WOOD_XD, 200)
    flag_cols = [(226, 110, 96), (244, 196, 92), (132, 186, 140),
                 (120, 170, 205), (238, 160, 180)]
    for i in range(9):
        x, y = pts[3 + i * 3]
        c.poly_o([(x - 24, y + 2), (x + 24, y + 2), (x, y + 52)],
                 flag_cols[i % len(flag_cols)], 3.5)

    # ---- wall clock (dots only, no numbers) ------------------------------
    c.ell_o(520, 252, 56, 56, CREAM, 7, WOOD_D)
    for k in range(4):
        t = k * math.pi / 2
        c.ellipse(520 + 42 * math.cos(t), 252 + 42 * math.sin(t), 5, 5,
                  WOOD_XD)
    c.capsule((520, 252), (520, 218), 6, OUT)
    c.capsule((520, 252), (548, 266), 6, OUT)
    c.ellipse(520, 252, 7, 7, RED)

    # ---- shelf with jars (top right) --------------------------------------
    c.rrect(676, 306, 316, 15, 6, WOOD_D)
    for j, (w, h, col) in enumerate(((52, 78, (214, 120, 80)),
                                     (44, 62, (120, 168, 140)),
                                     (58, 88, (226, 176, 96)),
                                     (46, 66, (196, 110, 130)))):
        jx = 716 + j * 76
        c.rrect(jx - w / 2, 306 - h, w, h, 10, col)
        c.rrect(jx - w / 2 + 5, 306 - h - 13, w - 10, 15, 5, WOOD_XD)
        c.rect(jx - w / 2 + 8, 306 - h + 12, 9, h - 28, WHITE, 90)

    # ---- hanging utensils on a rail ----------------------------------------
    c.capsule((396, 392), (636, 392), 5, WOOD_XD)
    # ladle
    c.capsule_o((440, 392), (440, 470), 6, WOOD_D, 3)
    c.ell_o(440, 492, 26, 22, WOOD, 4)
    # spatula
    c.capsule_o((516, 392), (516, 462), 6, WOOD_D, 3)
    c.rrect(492, 462, 48, 58, 12, (214, 120, 80))
    c.polyline([(492, 474), (540, 474), (540, 508), (492, 508), (492, 474)],
               3.5, OUT)
    # whisk
    c.capsule_o((592, 392), (592, 440), 7, WOOD_XD, 3)
    for s in (-1, 0, 1):
        c.path(bez((592, 440), (592 + s * 30, 478), (592 + s * 30, 512),
                   (592, 532)), 3.5, 3.5, (150, 158, 166))

    # ---- counter surface -----------------------------------------------------
    c.rect(0, 636, SIZE, 16, WOOD_D)
    c.vgrad(0, 652, SIZE, SIZE - 652, (216, 162, 104), (176, 118, 70))
    for y in (736, 828, 924):
        c.rect(0, y, SIZE, 4, WOOD_D, 110)
    for x, y in ((180, 652), (520, 736), (860, 652), (330, 828),
                 (700, 924), (120, 924)):
        c.rect(x, y, 4, 84, WOOD_D, 90)
    for gx, gy, gw in ((120, 700, 150), (620, 700, 190), (240, 880, 170),
                       (820, 880, 150), (60, 980, 200), (560, 980, 180)):
        c.capsule((gx, gy), (gx + gw, gy), 3, WOOD_D, 70)   # grain

    # ---- back-of-counter props ----------------------------------------------
    # cookie jar (right, partly behind the croissant)
    c.ellipse(934, 652, 56, 12, WOOD_XD, 90)
    for cx, cy in ((908, 596), (950, 586), (926, 552), (958, 622),
                   (904, 630)):
        c.ell_o(cx, cy, 24, 24, (196, 132, 74), 3.5)
        for dx, dy in ((-8, -6), (7, 3), (-2, 10)):
            c.ellipse(cx + dx, cy + dy, 4, 4, (110, 66, 40))
    c.rrect(882, 500, 104, 150, 18, (205, 232, 240), 105)
    c.polyline([(882, 518), (882, 632), (900, 650), (968, 650), (986, 632),
                (986, 518)], 4.5, (140, 170, 182))
    c.rrect(876, 472, 116, 34, 12, RED)
    c.ell_o(934, 466, 16, 12, (176, 48, 42), 3.5)
    # little bowl of berries in the middle distance
    c.ell_o(532, 636, 46, 15, (120, 170, 205), 4)
    pts = [(532 + 46 * math.cos(math.pi * i / 16),
            636 + 30 * math.sin(math.pi * i / 16)) for i in range(17)]
    c.poly_o(pts, (96, 150, 190), 4)
    for bx, by, col in ((508, 626, (196, 64, 84)), (532, 616, (150, 70, 140)),
                        (556, 626, (196, 64, 84)), (520, 634, (226, 96, 110)),
                        (546, 634, (170, 80, 150))):
        c.ell_o(bx, by, 13, 13, col, 3)
        c.ellipse(bx - 4, by - 5, 4, 4, WHITE, 200)
    # potted herb in the middle distance
    c.poly_o([(424, 668), (478, 668), (468, 618), (434, 618)],
             (196, 104, 70), 4)
    for dx, dy, deg in ((-18, -30, -36), (0, -44, 0), (20, -28, 38),
                        (-30, -12, -64), (32, -10, 64)):
        c.rot_ellipse(451 + dx, 618 + dy, 11, 25, deg, GREEN)

    # ---- gingham cloth under the croissant ----------------------------------
    quad = [(512, 796), (986, 758), (1012, 936), (556, 972)]

    def qpt(u, v):
        top = (quad[0][0] + (quad[1][0] - quad[0][0]) * u,
               quad[0][1] + (quad[1][1] - quad[0][1]) * u)
        bot = (quad[3][0] + (quad[2][0] - quad[3][0]) * u,
               quad[3][1] + (quad[2][1] - quad[3][1]) * u)
        return (top[0] + (bot[0] - top[0]) * v,
                top[1] + (bot[1] - top[1]) * v)

    c.poly_o(quad, (255, 248, 232), 4.5)
    for i in range(0, 10, 2):
        u0, u1 = i / 10, (i + 1) / 10
        c.polygon([qpt(u0, 0), qpt(u1, 0), qpt(u1, 1), qpt(u0, 1)],
                  (222, 96, 84), 95)
    for j in range(0, 5, 2):
        v0, v1 = j / 5, (j + 1) / 5
        c.polygon([qpt(0, v0), qpt(1, v0), qpt(1, v1), qpt(0, v1)],
                  (222, 96, 84), 95)

    # ---- drag streaks, paw prints, crumb trail (under the actors) -----------
    for y, x0 in ((848, 800), (874, 840)):
        c.capsule((x0, y), (1000, y - 8), 4.5, WOOD_XD, 45)
    for x, y, s in ((238, 952, 0.9), (300, 928, 0.95), (368, 946, 0.9),
                    (452, 920, 0.85), (540, 936, 0.8), (636, 918, 0.75)):
        paw_print(c, x, y, s, 95)
    for x, y, r in ((470, 872, 10), (520, 896, 8), (586, 884, 11),
                    (660, 902, 8), (748, 890, 10), (838, 902, 8),
                    (922, 884, 10), (428, 902, 7), (700, 856, 7)):
        crumb(c, x, y, r)

    # ---- the giant croissant --------------------------------------------------
    c.ellipse(726, 850, 282, 44, WOOD_XD, 95)            # contact shadow
    # crescent of overlapping lobes: fat centre, tapered tips curling down,
    # each segment left exposed so the croissant silhouette reads clearly
    lobes = [  # cx, cy, rx, ry, tilt, base colour — tips first, centre last
        (456, 758, 32, 56, 54, (188, 104, 42)),
        (972, 752, 32, 56, -54, (188, 104, 42)),
        (528, 700, 64, 100, 34, (202, 118, 50)),
        (924, 700, 64, 100, -34, (202, 118, 50)),
        (620, 668, 86, 120, 16, (214, 132, 58)),
        (832, 668, 86, 120, -16, (214, 132, 58)),
        (726, 652, 112, 144, 0, (224, 146, 68)),
    ]
    for cx, cy, rx, ry, deg, col in lobes:
        c.rot_ell_o(cx, cy, rx, ry, deg, col, 5.5)
        # baked highlight, upper-left of each lobe
        c.rot_ellipse(cx - rx * 0.32, cy - ry * 0.42, rx * 0.42, ry * 0.30,
                      deg, (252, 200, 122), 95)
        # toasted shading along the underside
        c.rot_arc(cx, cy, rx * 0.86, ry * 0.88, deg, 0.35, math.pi - 0.35,
                  7, (166, 88, 36), 55)
        # short diagonal flake strokes
        for fx, fy in ((-0.35, -0.1), (0.05, 0.28), (-0.1, -0.45)):
            x0, y0 = cx + fx * rx, cy + fy * ry
            c.capsule((x0, y0), (x0 + rx * 0.28, y0 + ry * 0.13), 3.5,
                      (252, 210, 140), 90)

    # ---- rope: wrapped round the croissant, taut to the hamster --------------
    # two rope bands tied around the croissant's left third
    c.capsule_o((596, 548), (540, 792), 9, ROPE, 3.5)
    c.capsule_o((636, 540), (582, 800), 9, ROPE, 3.5)
    for bx, by in ((582, 610), (568, 680), (554, 746), (622, 602),
                   (608, 672), (594, 740)):
        c.capsule((bx - 7, by - 5), (bx + 7, by + 5), 2.2, (160, 122, 74))
    knot = (592, 592)
    c.ell_o(knot[0], knot[1], 24, 20, ROPE, 4.5)
    c.arc(knot[0], knot[1], 14, 11, 0.4, 5.4, 3.5, (160, 122, 74))
    for target, sag in (((410, 706), -8), ((404, 742), 14)):
        pts = bez(knot, (508, 624 + sag), (456, 674 + sag), target)
        c.path_o(pts, 8, 8, ROPE, 3.5)
        for i in range(3, len(pts) - 2, 4):              # rope twist marks
            x, y = pts[i]
            c.capsule((x - 4, y - 6), (x + 4, y + 6), 2.2, (160, 122, 74))

    # ---- the hamster ------------------------------------------------------------
    # scarf tails flying behind, tail nub
    c.poly_o([(206, 732), (100, 712), (126, 740), (104, 768), (200, 770)],
             RED, 4.5)
    c.poly_o([(200, 760), (112, 772), (134, 794), (118, 814), (204, 792)],
             (186, 52, 46), 4.5)
    c.ell_o(150, 802, 27, 27, CREAM, 4.5)
    # braced legs and feet
    c.capsule_o((232, 842), (188, 884), 26, FUR, 5)
    c.capsule_o((330, 852), (330, 896), 26, FUR, 5)
    c.rot_ell_o(172, 894, 54, 24, -16, CREAM, 4.5)
    c.rot_ell_o(336, 906, 56, 24, 6, CREAM, 4.5)
    for fx, fy in ((140, 886), (164, 880), (308, 898), (332, 894)):
        c.capsule((fx, fy), (fx + 8, fy + 9), 3, OUT, 150)    # toes
    # body leaning away from the load
    c.rot_ell_o(282, 748, 132, 148, -14, FUR, 6)
    c.rot_ellipse(238, 700, 66, 96, -14, FUR_D, 80)      # back shade
    c.rot_ellipse(304, 794, 86, 102, -14, CREAM)         # belly
    # ears
    c.ell_o(198, 548, 44, 46, FUR, 5)
    c.ellipse(198, 552, 24, 26, PINK)
    c.ell_o(374, 542, 42, 44, FUR, 5)
    c.ellipse(374, 546, 22, 24, PINK)
    # head with big cheek pouches
    c.ell_o(292, 642, 124, 106, FUR, 6)
    c.ellipse(222, 680, 54, 46, CREAM)
    c.ellipse(332, 684, 74, 54, CREAM)                   # muzzle
    c.ellipse(246, 596, 52, 34, (250, 196, 128), 120)   # forehead light
    # scarf wrap + knot, low enough to keep the teeth visible
    c.path_o(bez((196, 730), (258, 768), (330, 766), (376, 732)),
             20, 20, RED, 4.5)
    c.ell_o(206, 746, 22, 20, (186, 52, 46), 4.5)
    # straining face: squeezed eyes, angled brows, gritted teeth
    c.polyline([(230, 622), (264, 638), (232, 654)], 9, OUT)
    c.polyline([(316, 618), (348, 634), (318, 650)], 9, OUT)
    c.capsule((222, 596), (268, 614), 10, OUT)
    c.capsule((354, 594), (314, 612), 10, OUT)
    c.ell_o(388, 658, 15, 11, (226, 110, 128), 3.5)      # nose
    for dy in (-12, 0, 12):                              # whiskers
        c.capsule((386, 666 + dy // 2), (440, 658 + dy), 2.5, OUT, 150)
    c.rrect(316, 696, 46, 32, 9, OUT)                    # gritted teeth
    c.rrect(320, 700, 38, 24, 7, WHITE)
    c.capsule((339, 702), (339, 722), 3, OUT, 180)
    c.capsule((322, 712), (356, 712), 3, OUT, 180)
    c.ellipse(238, 690, 26, 16, (248, 150, 130), 140)    # blush
    # arms hauling on the rope, paws gripping
    c.capsule_o((368, 728), (408, 708), 24, FUR, 5)
    c.capsule_o((362, 774), (402, 744), 24, FUR, 5)
    c.ell_o(410, 706, 21, 21, CREAM, 4.5)
    c.ell_o(404, 742, 21, 21, CREAM, 4.5)
    for gx, gy in ((410, 706), (404, 742)):
        c.arc(gx, gy, 12, 12, -0.6, 1.8, 3, OUT, 170)    # finger curls
    # sweat drops and effort lines
    for sx, sy, s in ((124, 548, 1.0), (168, 482, 0.8)):
        c.poly_o([(sx, sy - 30 * s), (sx + 17 * s, sy + 2 * s),
                  (sx + 13 * s, sy + 24 * s), (sx, sy + 32 * s),
                  (sx - 13 * s, sy + 24 * s), (sx - 17 * s, sy + 2 * s)],
                 (140, 205, 240), 4)
        c.ellipse(sx - 6 * s, sy + 14 * s, 4.5 * s, 7 * s, WHITE, 200)
    for x0, y0, x1, y1 in ((136, 646, 104, 638), (138, 696, 106, 696),
                           (152, 748, 120, 758)):
        c.capsule((x0, y0), (x1, y1), 4, OUT, 100)       # strain lines
    # dust puffs and skid marks at the braced feet
    for dx, dy, r in ((108, 902, 30), (76, 922, 22), (252, 926, 26),
                      (286, 940, 18)):
        c.ellipse(dx, dy, r, r * 0.62, (255, 240, 214), 130)
    c.capsule((196, 918), (96, 930), 5, WOOD_XD, 90)
    c.capsule((340, 932), (252, 944), 5, WOOD_XD, 90)

    # ---- the optimistic little plate (the destination) ----------------------
    c.ellipse(140, 968, 112, 30, WOOD_XD, 90)
    c.poly_o([(36, 928), (96, 906), (110, 950), (52, 968)], RED, 4)  # napkin
    c.ell_o(146, 944, 104, 36, WHITE, 5)
    c.ellipse(146, 944, 76, 24, CREAM)
    c.ellipse(146, 944, 76, 24, (240, 220, 186), 0)
    c.arc(146, 944, 76, 24, 0, 2 * math.pi, 3, (214, 190, 156))
    # fork beside the plate
    c.capsule_o((272, 968), (238, 930), 5, (176, 188, 198), 3)
    for i in range(3):
        c.capsule((238 + i * 9 - 9, 930), (232 + i * 9 - 9, 906),
                  3.5, (176, 188, 198))

    # ---- falling crumb, shake lines, sparkles --------------------------------
    crumb(c, 452, 828, 11)
    for dy in (-34, -56):
        c.capsule((446, 828 + dy), (446, 842 + dy), 3.5, OUT, 130)
    # little shake ticks above the croissant: it is barely budging
    for x0, y0, x1, y1 in ((656, 468, 648, 444), (726, 458, 726, 432),
                           (798, 468, 806, 444)):
        c.capsule((x0, y0), (x1, y1), 4, OUT, 105)
    for sx, sy, sr in ((462, 452, 15), (956, 408, 15), (876, 462, 12),
                       (96, 452, 12)):
        c.star(sx, sy, sr, (255, 222, 140))

    return c


def main():
    img = draw().png_bytes()
    out_dir = "/output"
    try:
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, "entry.png")
        with open(path, "wb") as fh:
            fh.write(img)
    except OSError:
        path = os.path.join(os.getcwd(), "entry.png")
        with open(path, "wb") as fh:
            fh.write(img)
    print("Hamster vs. Croissant: the wordless rescue")
    print("wrote %s (%d bytes, %dx%d PNG)" % (path, len(img), SIZE, SIZE))


if __name__ == "__main__":
    main()
