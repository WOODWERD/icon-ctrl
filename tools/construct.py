"""Constructed fastener icons (spec REV M, item 9).

Straight turned fasteners are drawn from projected geometry instead of by an
image model: one straight axis, every circle on the part drawn as the ellipse
it projects to, with its short axis on the axis line and its long axis at 90
degrees to it. Prisms (hex heads, nuts, square necks) sit on the same axis.

    .venv/bin/python tools/construct.py [key ...]

Writes work/<key>/geom.png (1024 px, black on white), ready for tools/trace.py.
"""
import math, sys
import os
from PIL import Image, ImageDraw, ImageOps

SS = 4                      # supersample
N = 1024
LEAN = math.radians(30)     # axis lean from vertical, head upper left, tip lower right
ALPHA = math.radians(62)    # angle between the axis and the line of sight
SA, CA = math.sin(ALPHA), math.cos(ALPHA)
U = (math.sin(LEAN), math.cos(LEAN))    # along the axis, head -> tip (image y is down)
V = (math.cos(LEAN), -math.sin(LEAN))   # at 90 degrees to the axis
GAP = 9                     # white line width at 1024


class Icon:
    def __init__(self, origin):
        self.im = Image.new('RGB', (N * SS, N * SS), 'white')
        self.d = ImageDraw.Draw(self.im)
        self.o = origin
        self.cx = 0.0            # sideways offset of the part being drawn (for parts beside the axis)

    def pt(self, t, x=0.0, y=0.0):
        """3D point: t along the axis, (x, y) in the cross-section; y>0 faces the viewer."""
        x += self.cx
        px = self.o[0] + U[0] * (t * SA + y * CA) + V[0] * x
        py = self.o[1] + U[1] * (t * SA + y * CA) + V[1] * x
        return (px * SS, py * SS)

    def ring(self, t, r, a0, a1, n=96):
        return [self.pt(t, r * math.cos(a0 + (a1 - a0) * i / n), r * math.sin(a0 + (a1 - a0) * i / n))
                for i in range(n + 1)]

    def cyl(self, t0, t1, r, fill='black'):
        """Silhouette of a cylinder: far half-ellipse at t0, near half-ellipse at t1."""
        self.d.polygon(self.ring(t0, r, math.pi, 2 * math.pi) + self.ring(t1, r, 0, math.pi), fill=fill)

    def arc(self, t, r, w=GAP):
        """White line on the near half of the circle at t."""
        self.d.line(self.ring(t, r, 0, math.pi), fill='white', width=int(w * SS), joint='curve')

    def disc(self, t, r, fill='black'):
        self.d.polygon(self.ring(t, r, 0, 2 * math.pi), fill=fill)

    def thread(self, t0, t1, r, pitch):
        """Rings from the tip back to t0, each with a white near edge."""
        n = max(1, round((t1 - t0) / pitch))
        p = (t1 - t0) / n
        for i in reversed(range(n)):
            a, b = t0 + i * p, t0 + (i + 1) * p
            self.cyl(a, b, r)
            if i < n - 1:
                self.arc(b, r)

    def prism(self, t0, t1, R, sides, turn):
        """Regular prism on the axis. White halo, black body, white edges on the faces we see."""
        ang = [turn + 2 * math.pi * k / sides for k in range(sides)]
        top = [self.pt(t0, R * math.cos(a), R * math.sin(a)) for a in ang]
        bot = [self.pt(t1, R * math.cos(a), R * math.sin(a)) for a in ang]
        hull = convex_hull(top + bot)
        self.d.polygon(hull, fill='white')
        self.d.line(hull + hull[:1], fill='white', width=int(2 * GAP * SS), joint='curve')
        self.d.polygon(hull, fill='black')
        seen = [math.sin(ang[k] + math.pi / sides) > 0.02 for k in range(sides)]
        w = int(GAP * SS)
        for k in range(sides):
            j = (k + 1) % sides
            if seen[k]:
                self.d.line([top[k], top[j]], fill='white', width=w)
            if seen[k] and seen[k - 1]:
                self.d.line([top[k], bot[k]], fill='white', width=w)
        for k in range(sides):                      # round the line joints
            if seen[k] or seen[k - 1]:
                x, y = top[k]
                self.d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill='white')

    def halo_cyl(self, t0, t1, r):
        pts = self.ring(t0, r, math.pi, 2 * math.pi) + self.ring(t1, r, 0, math.pi)
        self.d.line(pts + pts[:1], fill='white', width=int(2 * GAP * SS), joint='curve')

    def poly_line(self, t, R, sides, turn, w=GAP):
        """White outline of a flat regular polygon lying in the cross-section at t."""
        pts = [self.pt(t, R * math.cos(turn + 2 * math.pi * k / sides), R * math.sin(turn + 2 * math.pi * k / sides))
               for k in range(sides)]
        self.d.line(pts + pts[:2], fill='white', width=int(w * SS), joint='curve')

    def cone(self, t0, t1, r):
        """Cone from radius r at t0 to a point at t1 (t1 is farther from the viewer)."""
        self.d.polygon(convex_hull(self.ring(t0, r, 0, 2 * math.pi) + [self.pt(t1)]), fill='black')

    def head(self, t0, t1, r):
        """A cylinder drawn over what is behind it, with a white halo."""
        self.halo_cyl(t0, t1, r)
        self.cyl(t0, t1, r)

    def frustum(self, t0, r0, t1, r1):
        """Cone section between two circles on the axis."""
        self.d.polygon(convex_hull(self.ring(t0, r0, 0, 2 * math.pi, 48) + self.ring(t1, r1, 0, 2 * math.pi, 48)), fill='black')

    def coarse(self, t0, t1, r, pitch, taper=0.0, tip=0.0, core=0.74):
        """Coarse pointed thread: each turn is a cone section that widens toward the tip side,
        so the outline is a saw edge. Past `taper` the turns shrink to `tip` of the radius."""
        n = max(1, round((t1 - t0) / pitch))
        p = (t1 - t0) / n
        def rad(t):
            if not taper or t <= taper:
                return r
            return r * (1 - (1 - tip) * (t - taper) / (t1 - taper))
        for i in reversed(range(n)):
            a, b = t0 + i * p, t0 + (i + 1) * p
            self.frustum(a, rad(a) * core, b - p * 0.12, rad(b))
            self.arc(b - p * 0.12, rad(b))
        return rad(t1)

    def flat(self, pts3, halo=True):
        """Black convex solid from 3D corner points (t, x, y), with a white halo."""
        hull = convex_hull([self.pt(*q) for q in pts3])
        if halo:
            self.d.line(hull + hull[:1], fill='white', width=int(2 * GAP * SS), joint='curve')
        self.d.polygon(hull, fill='black')

    def seg(self, a, b, w=GAP):
        self.d.line([self.pt(*a), self.pt(*b)], fill='white', width=int(w * SS))

    def save(self, path):
        """Centre the drawing on the canvas and report how much of the frame it fills."""
        im = self.im.resize((N, N), Image.LANCZOS)
        box = ImageOps.invert(im.convert('L')).getbbox()
        out = Image.new('RGB', (N, N), 'white')
        w, h = box[2] - box[0], box[3] - box[1]
        out.paste(im.crop(box), ((N - w) // 2, (N - h) // 2))
        out.save(path)
        return max(w, h) / N


def convex_hull(pts):
    pts = sorted(set(pts))
    def half(seq):
        h = []
        for p in seq:
            while len(h) >= 2 and ((h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0])) <= 0:
                h.pop()
            h.append(p)
        return h
    lo, hi = half(pts), half(reversed(pts))
    return lo[:-1] + hi[:-1]


def origin_for(total):
    """Put the middle of the axis at the centre of the canvas."""
    half = total * SA / 2
    return (N / 2 - U[0] * half, N / 2 - U[1] * half)



def hex_bolt(path):
    head_h, R, r = 118, 160, 97
    smooth, thr = 200, 540
    ic = Icon(origin_for(head_h + smooth + thr))
    t = head_h
    ic.thread(t + smooth, t + smooth + thr, r, 50)
    ic.cyl(t, t + smooth, r)
    ic.arc(t + smooth, r)
    ic.prism(0, head_h, R, 6, math.radians(0))
    return ic.save(path)


def carriage_bolt(path):
    dome, rim, R, r = 62, 26, 184, 97
    neck, thr = 145, 630
    ic = Icon(origin_for(dome + rim + neck + thr))
    t = dome + rim
    ic.thread(t + neck, t + neck + thr, r, 50)
    ic.prism(t, t + neck, r * 1.36, 4, math.radians(20))
    ic.head(dome, dome + rim, R)
    for i in range(49):                      # dome = spherical cap, sections shrink to the crown
        f = i / 48
        rr = R * math.sqrt(max(0.0, 1 - f * f))
        if rr > 1:
            ic.disc(dome * (1 - f), rr)
    ic.arc(dome, R)
    return ic.save(path)


def socket_screw(path):
    head_h, R, r, thr = 205, 150, 97, 660
    ic = Icon(origin_for(head_h + thr))
    ic.thread(head_h, head_h + thr, r, 50)
    ic.head(0, head_h, R)
    ic.arc(0, R)
    ic.poly_line(0, R * 0.56, 6, math.radians(0))
    return ic.save(path)


def set_screw(path):
    r, thr = 150, 740
    ic = Icon(origin_for(thr))
    ic.thread(0, thr, r, 56)
    ic.arc(0, r)
    ic.poly_line(0, r * 0.55, 6, math.radians(0))
    return ic.save(path)


def nail(path):
    head_h, R, r, shank, point = 26, 118, 36, 800, 120
    ic = Icon(origin_for(head_h + shank + point))
    t = head_h + shank
    ic.cone(t, t + point, r)
    ic.cyl(head_h, t, r)
    ic.arc(t, r)
    ic.head(0, head_h, R)
    ic.arc(0, R)
    return ic.save(path)


def machine_screw(path):
    crown, head_h, R, r, thr = 30, 92, 165, 97, 740
    ic = Icon(origin_for(head_h + thr))
    ic.thread(head_h, head_h + thr, r, 50)
    ic.head(crown, head_h, R)
    for i in range(31):                      # pan head: rounded shoulder up to a flat top
        f = i / 30
        ic.disc(crown * (1 - f), R * (1 - 0.2 * f * f))
    ic.arc(crown, R)
    return ic.save(path)


def threaded_rod(path):
    r, R, a, nut, rest = 62, 135, 150, 105, 690
    ic = Icon(origin_for(a + nut + rest))
    ic.thread(a + nut, a + nut + rest, r, 38)
    ic.prism(a, a + nut, R, 6, math.radians(0))
    ic.halo_cyl(0, a, r)
    ic.thread(0, a, r, 38)
    ic.arc(0, r)
    return ic.save(path)


def pan_head(ic, crown, head_h, R):
    ic.head(crown, head_h, R)
    for i in range(31):
        f = i / 30
        ic.disc(crown * (1 - f), R * (1 - 0.2 * f * f))
    ic.arc(crown, R)


def wood_screw(path):
    crown, head_h, R, r, thr = 30, 88, 165, 88, 860
    ic = Icon(origin_for(head_h + thr))
    end = head_h + thr
    last = ic.coarse(head_h + 70, end - 70, r, 84, taper=head_h + 430, tip=0.42)
    ic.cone(end - 80, end, last)                       # the point, behind the last turn
    ic.coarse(head_h + 70, end - 70, r, 84, taper=head_h + 430, tip=0.42)
    ic.cyl(head_h, head_h + 80, r * 0.74)              # plain neck under the head
    pan_head(ic, crown, head_h, R)
    a = R * 0.46                                       # cross recess, flat on the top face
    ic.seg((0, -a, 0), (0, a, 0), GAP * 2.2)
    ic.seg((0, 0, -a), (0, 0, a), GAP * 2.2)
    return ic.save(path)


def self_drilling(path):
    hex_h, flange, R, r, thr, drill = 105, 24, 135, 88, 520, 190
    t = hex_h + flange
    end = t + thr + drill
    ic = Icon(origin_for(end))
    ic.cone(end - 85, end, r * 0.66)                   # drill point
    ic.cyl(t + thr, end - 85, r * 0.66)                # drill flute section
    ic.arc(end - 85, r * 0.66)
    ic.seg((t + thr + 12, 0, r * 0.66), (end - 85, 0, r * 0.66))   # the flute
    ic.coarse(t + 40, t + thr, r, 80)
    ic.cyl(t, t + 50, r * 0.74)
    ic.head(hex_h, t, R * 1.32)                        # washer flange
    ic.arc(hex_h, R * 1.32)
    ic.prism(0, hex_h, R, 6, math.radians(0))
    return ic.save(path)


def eye_bolt(path):
    Rm, rt, r, thr = 150, 46, 80, 520
    tc = -(Rm + rt) + 26                               # ring centre, above the shank
    top = 2 * (Rm + rt) - 26                           # how far the ring reaches above t = 0
    ic = Icon(origin_for(60 + thr - top))
    ic.thread(60, 60 + thr, r, 50)
    ic.cyl(0, 60, r)
    ic.arc(60, r)
    def loop(rho):                                     # a circle in the plane of the axis
        return [ic.pt(tc + rho * math.cos(2 * math.pi * i / 120), rho * math.sin(2 * math.pi * i / 120)) for i in range(120)]
    ic.d.polygon(loop(Rm + rt), fill='black')
    ic.d.polygon(loop(Rm - rt), fill='white')
    return ic.save(path)


def toggle_bolt(path):
    crown, head_h, R, r, thr = 24, 70, 120, 56, 840
    piv, L, wy, th = head_h + 330, 310, 120, 44         # pivot place, wing length, half width, thickness
    ic = Icon(origin_for(head_h + thr))
    ic.thread(piv, head_h + thr, r, 40)
    for side in (-1, 1):                               # two wings, swept back toward the head
        beta = math.radians(58)
        dt, dx = -math.cos(beta), side * math.sin(beta)
        nt, nx = math.sin(beta), side * math.cos(beta) # across the wing, in the same plane
        pts = []
        for along in (0.12 * L, L):
            for across in (-th / 2, th / 2):
                for y in (-wy, wy):
                    pts.append((piv + dt * along + nt * across, dx * along + nx * across, y))
        ic.flat(pts)
    ic.flat([(piv + a, b, y) for a in (-40, 40) for b in (-66, 66) for y in (-wy, wy)])   # the trunnion block
    ic.halo_cyl(head_h, piv - 40, r)
    ic.thread(head_h, piv - 40, r, 40)
    pan_head(ic, crown, head_h, R)
    return ic.save(path)


def wedge_anchor(path):
    r, stub, nut, wash, thr, plain, clip, cone = 66, 105, 88, 18, 300, 110, 120, 90
    a = stub + nut + wash
    end = a + thr + plain + clip + cone
    ic = Icon(origin_for(end))
    t = a + thr + plain
    ic.frustum(t + clip, r * 0.82, end, r * 1.22)      # the wedge cone at the far end
    ic.cyl(t, t + clip, r * 1.22)                      # expansion clip
    ic.arc(t + clip, r * 1.22)
    ic.seg((t + 8, 0, r * 1.22), (t + clip - 4, 0, r * 1.22))      # its slit
    ic.cyl(a + thr, t, r * 0.9)
    ic.arc(t, r * 0.9)
    ic.thread(a, a + thr, r, 38)
    ic.head(stub + nut, a, r * 2.25)                   # washer
    ic.arc(stub + nut, r * 2.25)
    ic.prism(stub, stub + nut, r * 1.9, 6, math.radians(0))
    ic.halo_cyl(0, stub, r)
    ic.thread(0, stub, r, 38)
    ic.arc(0, r)
    return ic.save(path)


def u_bolt(path):
    rr, a, bend_t, leg, nut, plate = 50, 180, 230, 640, 88, 30
    tp = bend_t + 300                                   # where the plate sits on the legs
    ic = Icon(origin_for(bend_t + leg))
    for side in (-1, 1):                                # threaded leg ends and their nuts
        ic.cx = side * a
        ic.thread(tp + plate, bend_t + leg, rr, 30)
        ic.prism(tp + plate, tp + plate + nut, rr * 2.0, 6, math.radians(0))
    ic.cx = 0
    ic.flat([(t, x, y) for t in (tp, tp + plate) for x in (-a - 115, a + 115) for y in (-95, 95)])
    ic.seg((tp, -a - 115, 95), (tp, a + 115, 95))          # near top edge of the plate
    for side in (-1, 1):                                # plain legs above the plate
        ic.cx = side * a
        ic.halo_cyl(bend_t, tp, rr)
        ic.cyl(bend_t, tp, rr)
    ic.cx = 0
    def arc(rho):                                       # half circle in the plane of the legs
        return [ic.pt(bend_t - rho * math.sin(math.pi * i / 80), -rho * math.cos(math.pi * i / 80)) for i in range(81)]
    ic.d.polygon(arc(a + rr) + arc(a - rr)[::-1], fill='black')
    return ic.save(path)


def nail_strip(path):
    n, s, k = 7, 76, 40                                  # nails, spacing across, step along
    R, r, head_h, shank, point = 36, 14, 16, 560, 76
    ic = Icon(origin_for(head_h + shank + point))
    off = lambda i: ((i - (n - 1) / 2) * s, (i - (n - 1) / 2) * k)
    for i in range(n):
        ic.cx, dt = off(i)
        t = dt + head_h + shank
        ic.cone(t, t + point, r)
        ic.cyl(dt + head_h, t, r)
    ic.cx = 0
    for tb in (head_h + 150, head_h + 370):             # the two bands that hold the strip
        x0, d0 = off(0); x1, d1 = off(n - 1)
        ic.flat([(tb + d + h, x + e, y) for (x, d, e) in ((x0, d0, -r - 16), (x1, d1, r + 16)) for h in (0, 46) for y in (-r - 6, r + 6)])
    for i in range(n):
        ic.cx, dt = off(i)
        ic.head(dt, dt + head_h, R)
        ic.arc(dt, R)
    ic.cx = 0
    return ic.save(path)


def drywall_anchor(path):
    head_h, R, r, neck, thr, tip = 36, 245, 205, 60, 540, 180
    end = head_h + neck + thr + tip
    ic = Icon(origin_for(end))
    t0 = head_h + neck
    last = ic.coarse(t0, t0 + thr, r, 180, taper=t0 + 180, tip=0.62, core=0.5)
    ic.cone(t0 + thr - 30, end, last * 0.5)              # drill point
    ic.coarse(t0, t0 + thr, r, 180, taper=t0 + 180, tip=0.62, core=0.5)
    ic.cyl(head_h, t0 + 20, r * 0.5)
    ic.head(0, head_h, R)
    ic.arc(0, R)
    a = R * 0.42
    ic.seg((0, -a, 0), (0, a, 0), GAP * 2.2)
    ic.seg((0, 0, -a), (0, 0, a), GAP * 2.2)
    return ic.save(path)


ICONS = {'bolt': hex_bolt, 'bolt-carriage': carriage_bolt, 'screw-socket': socket_screw, 'screw-set': set_screw,
         'nail': nail, 'screw-machine': machine_screw, 'threaded-rod': threaded_rod,
         'screw': wood_screw, 'screw-self-drilling': self_drilling, 'bolt-eye': eye_bolt,
         'anchor-toggle': toggle_bolt, 'anchor-wedge': wedge_anchor,
         'bolt-u': u_bolt, 'nail-strip': nail_strip, 'anchor-drywall': drywall_anchor}

if __name__ == '__main__':
    for key in (sys.argv[1:] or list(ICONS)):
        os.makedirs(f'work/{key}', exist_ok=True)
        fill = ICONS[key](f'work/{key}/geom.png')
        print(key, f'fills {fill:.0%} of the frame')
