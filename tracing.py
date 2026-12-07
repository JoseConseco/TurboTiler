"""Bitmap -> Bezier paths with potrace (no Python dependencies except numpy).

potrace is cross platform (Linux, Windows, macOS). The binary is searched in `<this folder>/bin/<platform>/` first (so it can be shipped with
the add-on) and then on PATH. potrace is GPL v2: when you ship it, ship its licence and a link to the source (https://potrace.sourceforge.net).

A path is a closed list of knots: [(point, handle_left, handle_right), ...] in potrace space (pixels, y UP, origin bottom-left).
Straight segments and corners get zero-length handles (= really sharp), curved segments keep potrace's cubic Bezier handles.
"""
import os
import platform
import re
import shutil
import subprocess
import tempfile

import numpy as np


def find_potrace():
    exe = "potrace.exe" if os.name == "nt" else "potrace"
    plat = {"Linux": "linux", "Windows": "windows", "Darwin": "macos"}.get(platform.system(), platform.system().lower())
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(here, "bin", plat, exe), os.path.join(here, "bin", exe)):
        if os.path.isfile(p):
            if not os.access(p, os.X_OK):                     # a zip install drops the executable bit
                try:
                    os.chmod(p, 0o755)
                except OSError:
                    continue
            return p
    return shutil.which("potrace")


def srgb_to_linear(c):
    c = np.clip(np.asarray(c, np.float32), 0, 1)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(c):
    c = np.clip(np.asarray(c, np.float32), 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def write_pbm(mask, path):
    """bool array (h,w), True = ink (black) -> binary PBM (P4)"""
    h, w = mask.shape
    with open(path, "wb") as f:
        f.write(b"P4\n%d %d\n" % (w, h))
        f.write(np.packbits(mask, axis=1).tobytes())


_TOKEN = re.compile(r"([MmLlCcZz])|([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")


def parse_path(d):
    """potrace SVG path data (M m l c z, relative after the first move) -> list of closed knot lists"""
    toks = [(m.group(1), m.group(2)) for m in _TOKEN.finditer(d)]
    i, cmd, cur, start = 0, None, (0.0, 0.0), (0.0, 0.0)
    paths, segs = [], []

    def num():
        nonlocal i
        v = float(toks[i][1]); i += 1
        return v

    def close():
        nonlocal segs
        if segs:
            paths.append(segs)
        segs = []

    while i < len(toks):
        if toks[i][0]:
            cmd = toks[i][0]; i += 1
            if cmd in "Zz":
                close(); cur = start; continue
        if cmd in "Mm":
            close()
            x, y = num(), num()
            cur = (x, y) if cmd == "M" else (cur[0] + x, cur[1] + y)
            start = cur; cmd = "L" if cmd == "M" else "l"          # further pairs after a move are line-tos
        elif cmd in "Ll":
            x, y = num(), num()
            p = (x, y) if cmd == "L" else (cur[0] + x, cur[1] + y)
            segs.append((cur, cur, p, p, p)); cur = p               # (p0, c1, c2, p1) with c1 = p0, c2 = p1 -> straight, sharp
        elif cmd in "Cc":
            v = [num() for _ in range(6)]
            if cmd == "c":
                v = [v[0] + cur[0], v[1] + cur[1], v[2] + cur[0], v[3] + cur[1], v[4] + cur[0], v[5] + cur[1]]
            p = (v[4], v[5]); segs.append((cur, (v[0], v[1]), (v[2], v[3]), p, p)); cur = p
        else:
            i += 1
    close()
    out = []
    for segs in paths:                                              # segments -> knots with left / right handles
        n = len(segs)
        knots = []
        for k in range(n):
            p0, c1, _, _, _ = segs[k]
            prev = segs[k - 1]
            knots.append([p0, prev[2], c1])                         # point, handle_left (c2 of previous seg), handle_right (c1 of this seg)
        out.append(knots)
    return out


def trace_mask(mask, turdsize=2, alphamax=1.0, opttolerance=0.2, optimize=True, timeout=60):
    """mask: bool array (h,w), True = ink. alphamax: 0 = polygon / all corners, 1.0 = default, 1.334 = no corners.
    Returns (paths, (w, h)). Raises RuntimeError when potrace is missing."""
    exe = find_potrace()
    if not exe:
        raise RuntimeError("potrace not found: install it (pacman -S potrace / brew install potrace) or put it in the add-on's bin/<platform>/ folder")
    h, w = mask.shape
    if not mask.any():
        return [], (w, h)
    with tempfile.TemporaryDirectory() as td:
        pbm, svg = os.path.join(td, "in.pbm"), os.path.join(td, "out.svg")
        write_pbm(mask, pbm)
        # relative file names + cwd: potrace is not unicode aware on Windows, the temp folder may have non-ASCII characters
        cmd = [exe, "-b", "svg", "-t", str(int(turdsize)), "-a", str(alphamax), "-O", str(opttolerance), "-o", "out.svg", "in.pbm"]
        if not optimize:
            cmd.insert(1, "-n")
        kw = {"creationflags": 0x08000000} if os.name == "nt" else {}      # no console window flashing up
        try:
            r = subprocess.run(cmd, cwd=td, capture_output=True, timeout=timeout, text=True, errors="replace", stdin=subprocess.DEVNULL, **kw)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"potrace needed more than {timeout} s: use a smaller image or a higher 'Ignore specks' value") from None
        except OSError as e:
            raise RuntimeError(f"potrace could not be started ({exe}): {e}") from None
        if r.returncode != 0:
            raise RuntimeError("potrace failed: " + r.stderr[:300])
        with open(svg, encoding="utf-8", errors="replace") as f:
            txt = f.read()
    sc = re.search(r"scale\(([-+\d.eE]+),", txt)
    s = float(sc.group(1)) if sc else 0.1
    paths = []
    for d in re.findall(r'<path d="([^"]+)"', txt):
        for knots in parse_path(d):
            paths.append([[(p[0] * s, p[1] * s), (hl[0] * s, hl[1] * s), (hr[0] * s, hr[1] * s)] for p, hl, hr in knots])
    return paths, (w, h)


def image_to_mask(rgba, mode="DARK", threshold=0.5):
    """rgba: float (h,w,4) top-down. mode DARK = dark pixels are ink, LIGHT = light pixels are ink, ALPHA = opaque pixels are ink"""
    if mode == "ALPHA":
        return rgba[..., 3] > threshold
    solid = rgba[..., 3] > 0.5                                 # transparent pixels are never ink
    lum = rgba[..., :3].mean(axis=2)
    return ((lum < threshold) if mode == "DARK" else (lum >= threshold)) & solid


def _kmeans(px, k, iters=12, seed=1):
    """px (n,3) float -> (centres (k,3), labels (n,)) numpy k-means with k-means++ start"""
    rng = np.random.default_rng(seed)
    sub = px[rng.choice(len(px), min(len(px), 30000), replace=False)]
    c = [sub[rng.integers(len(sub))]]
    for _ in range(1, k):
        d = np.min([((sub - ci) ** 2).sum(1) for ci in c], axis=0)
        c.append(sub[rng.choice(len(sub), p=d / d.sum())] if d.sum() > 0 else sub[rng.integers(len(sub))])
    c = np.array(c, np.float32)
    for _ in range(iters):
        lab = np.argmin(((sub[:, None, :] - c[None]) ** 2).sum(2), axis=1)
        for j in range(k):
            if (lab == j).any():
                c[j] = sub[lab == j].mean(0)
    labels = np.empty(len(px), np.int32)
    for a in range(0, len(px), 200000):
        labels[a:a + 200000] = np.argmin(((px[a:a + 200000, None, :] - c[None]) ** 2).sum(2), axis=1)
    return c, labels


def _erode(m):
    p = np.pad(m, 1, constant_values=False)
    return m & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]


def _dilate(m):
    p = np.pad(m, 1, constant_values=False)
    return m | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]


def _close(m, r):
    """binary closing with a diamond of radius r (numpy only): fills gaps and holes up to ~2r px wide"""
    if r <= 0:
        return m
    m = np.pad(m, r, constant_values=False)                    # room to grow, so shapes touching the image border survive
    for _ in range(r):
        m = _dilate(m)
    for _ in range(r):
        m = _erode(m)
    return m[r:-r, r:-r]


def build_layers(rgba, mode="DARK", threshold=0.5, color=(0, 0, 0), tolerance=0.15, n_colors=4, skip_bg=False, close_px=2):
    """rgba float (h,w,4) top-down, display (sRGB-like) values. Returns [(mask bool (h,w), (r,g,b) display colour)] bottom layer first.
    DARK / LIGHT / ALPHA: one layer. COLOR: one layer = pixels within `tolerance` of `color`. PALETTE: n_colors flat colours (k-means),
    stacked: layer i holds every pixel of cluster i AND all smaller clusters above it, so touching colours leave no gaps."""
    solid = rgba[..., 3] > 0.5
    if close_px > 0 and mode in ("COLOR", "PALETTE"):                 # thin transparent gaps inside the artwork (keying leftovers) would show through
        solid = _close(solid, int(close_px))
    rgb = rgba[..., :3]
    if mode in ("DARK", "LIGHT", "ALPHA"):
        m = image_to_mask(rgba, mode, threshold)
        col = rgb[m & solid].mean(0) if (m & solid).any() else np.zeros(3)
        return [(m, tuple(col))]
    if mode == "COLOR":
        d = np.sqrt(((rgb - np.asarray(color, np.float32)) ** 2).sum(2))
        return [(solid & (d < tolerance * 1.7320508), tuple(color))]       # tolerance 1 = anything (max RGB distance is sqrt 3)
    h, w = rgb.shape[:2]
    if not solid.any():
        return []
    px = rgb[solid]
    k = max(1, min(int(n_colors), 32))
    c, lab = _kmeans(px, k)
    full = np.full((h, w), -1, np.int32); full[solid] = lab
    order = np.argsort(-np.bincount(lab, minlength=k))                    # biggest area first = bottom
    rank = np.empty(k, np.int32); rank[order] = np.arange(k)
    rk = np.where(full >= 0, rank[np.clip(full, 0, k - 1)], -1)
    layers = []
    for i, j in enumerate(order):
        if skip_bg and i == 0:
            continue
        layers.append(((rk >= i), tuple(c[j])))
    return layers


def trace_layers(layers, **kw):
    """-> (paths, colours per path, (w, h)); colours are display RGB tuples"""
    allp, cols, size = [], [], None
    for m, col in layers:
        size = (m.shape[1], m.shape[0])
        if not m.any():
            continue
        p, size = trace_mask(m, **kw)
        allp += p; cols += [col] * len(p)
    return allp, cols, size


def paths_to_svg(paths, size):
    """simple SVG (y down) from knot paths, for the command line tool"""
    w, h = size
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}"><path fill-rule="evenodd" d="']
    for kn in paths:
        pts = kn + [kn[0]]
        d = f"M{pts[0][0][0]:.2f} {h - pts[0][0][1]:.2f}"
        for a, b in zip(pts[:-1], pts[1:]):
            d += " C%.2f %.2f %.2f %.2f %.2f %.2f" % (a[2][0], h - a[2][1], b[1][0], h - b[1][1], b[0][0], h - b[0][1])
        out.append(d + "Z")
    out.append('" /></svg>')
    return " ".join(out)


def make_hair_curves(name, paths, size, width=1.0, center=True, collection=None, colors=None):
    """Create ONE new-style hair Curves object (bpy.types.Curves, not a legacy Curve) with one closed Bezier curve per path.
    size = (w, h) of the bitmap in pixels; the longer side becomes `width` Blender units. Handles are FREE (exact potrace handles)."""
    import bpy
    if not paths:
        raise RuntimeError("nothing to create (no paths)")      # add_curves([]) crashes Blender
    w, h = size
    k = width / max(w, h)
    ox, oy = (-w / 2, -h / 2) if center else (0.0, 0.0)
    cd = bpy.data.hair_curves.new(name)
    cd.add_curves([len(p) for p in paths])
    n = sum(len(p) for p in paths)
    pos, hl, hr = np.zeros((n, 3), np.float32), np.zeros((n, 3), np.float32), np.zeros((n, 3), np.float32)
    i = 0
    for kn in paths:
        for pt, a, b in kn:
            for arr, v in ((pos, pt), (hl, a), (hr, b)):
                arr[i] = ((v[0] + ox) * k, (v[1] + oy) * k, 0.0)
            i += 1
    at = cd.attributes
    at["position"].data.foreach_set("vector", pos.ravel())
    cd.set_types(type='BEZIER')            # NOT the curve_type attribute: that leaves Blender's cached type counts stale and crashes on evaluation
    for nm, arr in (("handle_left", hl), ("handle_right", hr)):
        a = at[nm] if nm in at else at.new(nm, 'FLOAT_VECTOR', 'POINT')
        a.data.foreach_set("vector", arr.ravel())
    for nm in ("handle_type_left", "handle_type_right"):
        a = at[nm] if nm in at else at.new(nm, 'INT8', 'POINT')
        a.data.foreach_set("value", np.zeros(n, np.int8))             # 0 = FREE: exact potrace handles, zero-length = sharp corner
    cy = at["cyclic"] if "cyclic" in at else at.new("cyclic", 'BOOLEAN', 'CURVE')
    cy.data.foreach_set("value", np.ones(len(paths), bool))
    rs = at["resolution"] if "resolution" in at else at.new("resolution", 'INT', 'CURVE')
    rs.data.foreach_set("value", np.full(len(paths), 12, np.int32))   # evaluated points per Bezier segment
    if colors is not None:                                              # per-curve colour (linear), e.g. for SVG export or geometry nodes
        lin = srgb_to_linear(colors)
        ca = at["color"] if "color" in at else at.new("color", 'FLOAT_COLOR', 'CURVE')
        ca.data.foreach_set("color", np.hstack([lin, np.ones((len(paths), 1), np.float32)]).ravel())
    cd.update_tag()
    obj = bpy.data.objects.new(name, cd)
    (collection or bpy.context.collection).objects.link(obj)
    return obj


def object_to_knot_paths(obj):
    """Active curve object (new hair Curves or legacy Curve) -> list of (knots, cyclic) in WORLD space, knots = [(point, handle_left, handle_right)].
    Bezier curves keep their handles; other curve types are exported as polylines through their control points."""
    if obj.mode == 'EDIT':
        obj.update_from_editmode()                            # else the data is the state before the edit
    mw = obj.matrix_world
    tf = lambda v: tuple(mw @ v)
    out = []
    if obj.type == 'CURVES':
        cd = obj.data
        at = cd.attributes
        n = len(cd.points)
        pos = np.zeros(n * 3, np.float32); at["position"].data.foreach_get("vector", pos); pos = pos.reshape(n, 3)
        hl = hr = None
        if "handle_left" in at and "handle_right" in at:
            hl = np.zeros(n * 3, np.float32); at["handle_left"].data.foreach_get("vector", hl); hl = hl.reshape(n, 3)
            hr = np.zeros(n * 3, np.float32); at["handle_right"].data.foreach_get("vector", hr); hr = hr.reshape(n, 3)
        nc = len(cd.curves)
        ctype = np.zeros(nc, np.int8)
        if "curve_type" in at: at["curve_type"].data.foreach_get("value", ctype)
        cyc = np.zeros(nc, bool)
        if "cyclic" in at: at["cyclic"].data.foreach_get("value", cyc)
        cols = None
        if "color" in at and at["color"].domain == 'CURVE':
            cols = np.zeros(nc * 4, np.float32); at["color"].data.foreach_get("color", cols); cols = linear_to_srgb(cols.reshape(nc, 4)[:, :3])
        import mathutils
        for i, c in enumerate(cd.curves):
            a, b = c.first_point_index, c.first_point_index + c.points_length
            bez = ctype[i] == 2 and hl is not None
            kn = []
            for j in range(a, b):
                p = mathutils.Vector(pos[j])
                if bez:
                    kn.append((tf(p), tf(mathutils.Vector(hl[j])), tf(mathutils.Vector(hr[j]))))
                else:
                    kn.append((tf(p), tf(p), tf(p)))
            out.append((kn, bool(cyc[i]), cols[i] if cols is not None else None))
    elif obj.type == 'CURVE':
        for sp in obj.data.splines:
            kn = []
            if sp.type == 'BEZIER':
                for bp in sp.bezier_points:
                    kn.append((tf(bp.co), tf(bp.handle_left), tf(bp.handle_right)))
            else:
                for pt in sp.points:
                    p = pt.co.xyz; kn.append((tf(p), tf(p), tf(p)))
            out.append((kn, sp.use_cyclic_u, None))
    return out


def write_svg(path, curves, units_to_px=1000.0, fill=False, stroke_width=1.0, margin=10.0):
    """curves: [(knots, cyclic)] in Blender units (x right, y up) -> SVG file, fitted to its content. Returns (n_paths, (w_px, h_px))."""
    pts = [v for kn, _, _ in curves for k in kn for v in k]
    if not pts:
        raise RuntimeError("no curve points to export")
    xs, ys = [v[0] for v in pts], [v[1] for v in pts]
    x0, y1 = min(xs) * units_to_px - margin, max(ys) * units_to_px + margin
    w, h = (max(xs) - min(xs)) * units_to_px + 2 * margin, (max(ys) - min(ys)) * units_to_px + 2 * margin
    P = lambda v: "%.3f %.3f" % (v[0] * units_to_px - x0, y1 - v[1] * units_to_px)
    if not np.isfinite(np.asarray(pts, np.float64)).all():
        raise RuntimeError("the curves contain invalid (NaN / infinite) coordinates")
    groups = []                                                         # [colour, [path data]] in stacking order: a run of curves with the
    #                                                                     same colour = one even-odd path (holes of a traced layer stay open)
    for kn, cyclic, col in curves:
        if not kn:
            continue
        seq = kn + [kn[0]] if cyclic else kn
        t = "M" + P(seq[0][0])
        for a, b in zip(seq[:-1], seq[1:]):
            straight = a[2] == a[0] and b[1] == b[0]
            t += (" L" + P(b[0])) if straight else (" C%s %s %s" % (P(a[2]), P(b[1]), P(b[0])))
        key = "#%02x%02x%02x" % tuple(int(round(float(np.clip(c, 0, 1)) * 255)) for c in col) if col is not None else "#000000"
        if not groups or groups[-1][0] != key:
            groups.append([key, []])
        groups[-1][1].append(t + (" Z" if cyclic else ""))
    d = [t for _, g in groups for t in g]
    body = []
    for key, g in groups:                                               # first = bottom layer
        style = f'fill="{key}" fill-rule="evenodd" stroke="none"' if fill else f'fill="none" stroke="{key}" stroke-width="{stroke_width}"'
        body.append(f'<path {style} d="{" ".join(g)}"/>')
    with open(path, "w", encoding="utf-8") as f:
        f.write(f'<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="{w:.2f}" height="{h:.2f}" viewBox="0 0 {w:.2f} {h:.2f}">\n'
                + "\n".join(body) + "\n</svg>\n")
    return len(d), (w, h)
